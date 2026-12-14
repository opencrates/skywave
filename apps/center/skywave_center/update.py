"""Keep Skywave up to date from its signed releases on GitHub.

    sudo skywave-update            look now, and install a newer release if there is one
    sudo skywave-update --force    look now even with an alarm close, or after a release failed three times
    skywave-update --request       ask the Pi's update service to look now (no password; the same rules apply)
    skywave-update --status        what happened last time

skywave-update.timer runs it each afternoon. A release carries skywave-bundle.zip, update.json (its build number and
SHA-256) and update.json.sig, an SSH signature made with Skywave's release key. Only the public half is on the Pi
(deploy/release-signers). Nothing is installed unless the signature is good, the build is newer than the one here and
the download matches. Installing is the bundle's own install.sh, which starts the new release, checks that it answers
and goes back to the old one if it doesn't. It sends nothing about the family: it asks GitHub for the list of releases
and downloads files.

The channel in /etc/skywave/channel says which releases count: "stable" (what families get) or "test" (pre-releases
too, for trying a change on a bench Pi first).
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config

REPO = "opencrates/skywave"
RELEASES = f"https://api.github.com/repos/{REPO}/releases?per_page=30"     # the test channel: newest first
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"             # stable: the one promoted, however old
DOWNLOADS = f"https://github.com/{REPO}/releases/download/"
BUNDLE, MANIFEST, SIGNATURE = "skywave-bundle.zip", "update.json", "update.json.sig"
TAG = re.compile(r"build-([1-9][0-9]{0,8})")
SIGNER, NAMESPACE = "skywave-release", "skywave-update"
QUIET_BEFORE_ALARM = timedelta(hours=2)
MAX_BUNDLE = 600_000_000             # a whole bundle is about 45 MB
TRIES = 3                            # a release that won't install is left alone after this many goes
SIGNERS = Path(__file__).resolve().parents[3] / "deploy" / "release-signers"


class Refused(Exception):
    """Something about a release is not as it should be; nothing was installed."""


class Host:
    """What the updater reads and runs on the real Pi."""

    def __init__(self, root: Path | None = None, state: Path | None = None, etc: Path | None = None,
                 unit: Path | None = None, signers: Path = SIGNERS, port: int | None = None, wait: float = 90):
        self.wait = wait             # how long to give Command Center to start answering, after a boot
        self.root = Path(root or os.environ.get("SKYWAVE_ROOT", "/opt/skywave"))
        self.state = Path(state or "/var/lib/skywave")
        self.etc = Path(etc or "/etc/skywave")
        self.unit = Path(unit or "/etc/systemd/system/skywave.service")
        self.signers = Path(signers)
        self.port = port or int(os.environ.get("SKYWAVE_PORT", "8080"))

    def fetch(self, url: str, limit: int) -> bytes:
        req = urllib.request.Request(url, headers={"User-Agent": "skywave-update", "Accept": "*/*"})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read(limit + 1)
        if len(data) > limit:
            raise Refused(f"{url} is bigger than expected")
        return data

    def download(self, url: str, dest: Path, limit: int) -> None:
        req = urllib.request.Request(url, headers={"User-Agent": "skywave-update"})
        got = 0
        with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as out:
            for block in iter(lambda: r.read(1 << 20), b""):
                got += len(block)
                if got > limit:
                    raise Refused("the download is bigger than its signed size")
                out.write(block)

    def install(self, script: Path, login: str) -> int:
        """Run the new release's installer; what it says goes to the journal."""
        # --no-kiosk: an update leaves the desktop as the family has it
        return subprocess.run(["bash", str(script), "--no-reboot", "--no-kiosk", "--user", login], cwd="/").returncode

    def alarm(self) -> dict | None:
        """What Command Center says about the alarms. None if it isn't set up, or still doesn't answer after `wait`:
        an update is what might mend that."""
        end = time.monotonic() + self.wait
        while True:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/alarm", timeout=8) as r:
                    return json.load(r)
            except urllib.error.HTTPError:
                return None
            except (OSError, ValueError):
                if time.monotonic() >= end:
                    return None
            time.sleep(2)

    def now(self) -> datetime:
        return datetime.now(timezone.utc)


def channel(h: Host) -> str:
    try:
        return "test" if (h.etc / "channel").read_text().strip() == "test" else "stable"
    except OSError:
        return "stable"


def installed_build(h: Host) -> int:
    """The build running now. 0 if it is unknown or never proved healthy, so that a newer one is always taken."""
    current = h.root / "current"
    try:
        if not (current / ".healthy").exists():
            return 0
        return int((current / "BUILD").read_text().strip())
    except (OSError, ValueError):
        return 0


def busy(alarm: dict | None, now: datetime) -> str | None:
    """Why this is a bad moment, or None. An update restarts Command Center, so never near an alarm."""
    if not alarm:
        return None
    if alarm.get("mode") in ("glow", "ring"):
        return "an alarm is going off"
    try:                                   # "wakes": when the next glow, or ring with no glow, starts, of any alarm
        if datetime.fromisoformat(alarm["wakes"]) - now < QUIET_BEFORE_ALARM:
            return "an alarm is due within two hours"
    except (KeyError, TypeError, ValueError):
        pass
    return None


def candidates(releases: list, which: str, above: int) -> list[tuple[int, dict]]:
    """Releases newer than build `above` that carry all three files, newest first: (build, {name: url})."""
    found = []
    for r in releases if isinstance(releases, list) else []:
        if not isinstance(r, dict) or r.get("draft") or (r.get("prerelease") and which != "test"):
            continue
        tag = TAG.fullmatch(str(r.get("tag_name", "")))
        if not tag or int(tag[1]) <= above:
            continue
        urls = {a.get("name"): str(a.get("browser_download_url", "")) for a in r.get("assets") or [] if isinstance(a, dict)}
        if all(urls.get(n, "").startswith(DOWNLOADS) for n in (BUNDLE, MANIFEST, SIGNATURE)):
            found.append((int(tag[1]), urls))
    return sorted(found, key=lambda c: c[0], reverse=True)


def signed_by_us(h: Host, data: bytes, signature: bytes) -> bool:
    with tempfile.TemporaryDirectory() as d:
        sig = Path(d) / "sig"
        sig.write_bytes(signature)
        p = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(h.signers), "-I", SIGNER, "-n", NAMESPACE, "-s", str(sig)],
                           input=data, capture_output=True, timeout=30)
    return p.returncode == 0


def read_manifest(data: bytes, build: int) -> dict:
    """The signed facts about a release. The signed build must be the one the release's tag claims, so an old signed
    release put back under a new tag is refused."""
    try:
        m = json.loads(data)
        ok = (type(m["build"]) is int and type(m["size"]) is int and 0 < m["size"] <= MAX_BUNDLE
              and re.fullmatch(r"[0-9a-f]{64}", m["sha256"]))
    except (ValueError, KeyError, TypeError):
        ok = False
    if not ok:
        raise Refused(f"build {build}: update.json is not what it should be")
    if m["build"] != build:
        raise Refused(f"build {build}: its signed update.json is for build {m['build']}")
    return m


def unpack(archive: Path, dest: Path) -> Path:
    """Unzip the bundle; refuse anything that would land outside `dest`/skywave-bundle."""
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            parts = Path(info.filename).parts
            if (not parts or parts[0] != "skywave-bundle" or ".." in parts
                    or (info.external_attr >> 16) & 0o170000 == 0o120000):
                raise Refused(f"the download holds a file that doesn't belong: {info.filename[:80]}")
        if sum(i.file_size for i in z.infolist()) > MAX_BUNDLE:
            raise Refused("the download unpacks to more than a bundle should")
        z.extractall(dest)
    return dest / "skywave-bundle"


def login(h: Host) -> str:
    """The account the kiosk belongs to, from the service the installer wrote."""
    m = re.search(r"^User=(\S+)$", h.unit.read_text(), re.M)
    if not m:
        raise Refused(f"{h.unit} does not say which login Command Center runs as")
    return m[1]


def load_state(h: Host) -> dict:
    try:
        data = json.loads((h.state / "update.json").read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(h: Host, data: dict) -> None:
    h.state.mkdir(parents=True, exist_ok=True)
    tmp = h.state / ".update.json.tmp"
    tmp.write_text(json.dumps(data, indent=1) + "\n")
    tmp.chmod(0o644)
    os.replace(tmp, h.state / "update.json")


def highest_build(h: Host) -> int:
    """The newest build that has ever worked on this Pi (the installer keeps it)."""
    try:
        return int((h.state / "highest").read_text().strip())
    except (OSError, ValueError):
        return 0


def releases(h: Host) -> list:
    if channel(h) == "test":
        return json.loads(h.fetch(RELEASES, 3_000_000))
    try:
        return [json.loads(h.fetch(LATEST, 1_000_000))]
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return []                       # nothing has been given to families yet
        raise


def fetch_release(h: Host, build: int, urls: dict, work: Path, failed: dict) -> Path:
    """Download one release and check it is ours and whole. Returns the unpacked bundle."""
    data = h.fetch(urls[MANIFEST], 100_000)
    if not signed_by_us(h, data, h.fetch(urls[SIGNATURE], 10_000)):
        raise Refused(f"build {build} is not signed with Skywave's release key")
    manifest = read_manifest(data, build)
    archive = work / BUNDLE
    h.download(urls[BUNDLE], archive, manifest["size"])
    if archive.stat().st_size < manifest["size"]:
        raise OSError("the download was cut off")           # the line's fault, not the release's: try again later
    with open(archive, "rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    try:
        if digest != manifest["sha256"]:
            raise Refused(f"build {build}: the download does not match its signed checksum")
        folder = unpack(archive, work)
        if not any(folder.glob("wheels/*.whl")):             # without them the installer would fetch unsigned code
            raise Refused(f"build {build}: its Python packages are missing")
    except (Refused, zipfile.BadZipFile) as e:
        failed[str(build)] = failed.get(str(build), 0) + 1
        raise Refused(str(e) if isinstance(e, Refused) else f"build {build}: the download is damaged") from e
    return folder


def look(h: Host, force: bool, failed: dict) -> str:
    """One look. Returns what happened; raises Refused or OSError when it couldn't be done."""
    have = installed_build(h)
    if not force and (why := busy(h.alarm(), h.now())):
        return f"not now: {why}; it will look again later"
    # never older than what has worked here, even if the running release never proved it works
    newer = candidates(releases(h), channel(h), max(have, highest_build(h) - 1))
    if not newer:
        return f"up to date (build {have})"
    problem = None
    for build, urls in newer:
        if failed.get(str(build), 0) >= TRIES and not force:
            problem = problem or f"build {build} would not install, so it is left alone"
            continue
        work = h.state / "download"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True, mode=0o700)
        try:
            folder = fetch_release(h, build, urls, work, failed)
            if not force and (why := busy(h.alarm(), h.now())):              # the download took a while
                return f"not now: {why}; it will look again later"
            code = h.install(folder / "install.sh", login(h))
        except Refused as e:
            problem = problem or str(e)
            continue
        finally:
            shutil.rmtree(work, ignore_errors=True)
        if code != 0:
            failed[str(build)] = failed.get(str(build), 0) + 1
            raise Refused(f"build {build} did not install; build {installed_build(h)} is still here")
        failed.pop(str(build), None)
        return f"installed build {build} (was {have})"
    raise Refused(problem)


def update(h: Host, force: bool = False) -> tuple[int, str]:
    """Look, keep a note of what happened, and say it. One at a time."""
    h.state.mkdir(parents=True, exist_ok=True)
    with open(h.state / "lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 0, "an update is already under way"
        failed = dict(load_state(h).get("failed") or {})
        try:
            code, said = 0, look(h, force, failed)
        except Refused as e:
            code, said = 1, str(e)
        except (OSError, ValueError, zipfile.BadZipFile, subprocess.TimeoutExpired) as e:
            code, said = 1, f"could not check: {e}"
        save_state(h, {"checked": h.now().isoformat(timespec="seconds"), "result": said, "build": installed_build(h),
                       "channel": channel(h), "failed": failed})
    return code, said


def is_key(text: str) -> bool:
    with tempfile.TemporaryDirectory() as d:
        pub = Path(d) / "key.pub"
        pub.write_text(text + "\n")
        return subprocess.run(["ssh-keygen", "-l", "-f", str(pub)], capture_output=True, timeout=30).returncode == 0


def selftest(h: Host) -> str | None:
    """What would stop this release from updating itself later, or None. The installer asks before it keeps a release."""
    if not shutil.which("ssh-keygen"):
        return "ssh-keygen is missing, so signatures cannot be checked"
    try:
        lines = h.signers.read_text().split("\n")
    except OSError:
        return f"{h.signers} is missing"
    for line in lines:
        key = re.search(r" (ssh-ed25519 \S+)", line) if line.startswith(SIGNER + " ") else None
        if key and is_key(key[1]):
            return None
    return f"{h.signers} holds no release key"


def main(argv: list[str], h: Host | None = None, out=sys.stdout, root_user=lambda: os.geteuid() == 0,
         data_dir: Path | None = None) -> int:
    h = h or Host()
    if "--selftest" in argv:
        problem = selftest(h)
        print(problem or "the updater is ready", file=out)
        return 1 if problem else 0
    if "--status" in argv:
        state = load_state(h)
        if not state:
            print(f"build {installed_build(h)}; it has not looked for an update yet", file=out)
        else:
            print(f"build {state.get('build')} ({state.get('channel')} channel); looked {state.get('checked')}: "
                  f"{state.get('result')}", file=out)
        return 0
    if "--request" in argv:
        flag = Path(data_dir or config.DATA_DIR) / "update-now"
        flag.touch()
        print("Asked. In a minute or two:  skywave-update --status", file=out)
        return 0
    if unknown := [a for a in argv if a != "--force"]:
        print(f"unknown option {unknown[0]} (--force, --request, --status)", file=out)
        return 2
    if not root_user():
        print("installing needs sudo:  sudo skywave-update   (or ask the service:  skywave-update --request)", file=out)
        return 2
    code, said = update(h, "--force" in argv)
    print("skywave-update:", said, file=out)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
