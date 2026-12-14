"""The updater: it installs a newer release that Skywave signed, at a quiet moment, and nothing else."""
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.error
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from skywave_center import server, update

ROOT = Path(os.environ.get("SKYWAVE_REPO") or Path(__file__).resolve().parents[1])   # mutation testing runs a staged copy
spec = importlib.util.spec_from_file_location("publish_release", ROOT / "tools" / "publish_release.py")
pub = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pub)

NOW = datetime(2026, 12, 14, 14, 10, tzinfo=timezone.utc)


def keypair(folder: Path, name: str) -> Path:
    key = folder / name
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", str(key)], check=True)
    return key


@pytest.fixture(scope="module")
def keys(tmp_path_factory):
    d = tmp_path_factory.mktemp("keys")
    ours, theirs = keypair(d, "ours"), keypair(d, "theirs")
    signers = d / "release-signers"
    signers.write_text(f'skywave-release namespaces="skywave-update" {" ".join((d / "ours.pub").read_text().split()[:2])}\n')
    return ours, theirs, signers


def make_bundle_folder(folder: Path, build: int) -> Path:
    folder.mkdir(parents=True)
    (folder / "install.sh").write_text(f"#!/bin/sh\n# build {build}\n")
    (folder / "release").mkdir()
    (folder / "release" / "app.tar.gz").write_bytes(b"app %d" % build)
    (folder / "wheels").mkdir()
    (folder / "wheels" / "pyyaml.whl").write_bytes(b"wheel")
    return folder


class Pi(update.Host):
    """A pretend Pi with a pretend GitHub: `releases` is what the list holds; `files` is what each address serves."""

    def __init__(self, tmp: Path, signers: Path, have: int | None = 10, alarm: dict | None = None, code: int = 0):
        super().__init__(root=tmp / "opt", state=tmp / "var", etc=tmp / "etc", unit=tmp / "skywave.service", signers=signers, wait=0)
        self.tmp, self.releases, self.files, self.installs = tmp, [], {}, []
        self.ringing, self.code = alarm, code
        self.unit.write_text("[Service]\nUser=kid-pc\nExecStart=/x\n")
        if have is not None:
            (self.root / "current").mkdir(parents=True)
            (self.root / "current" / "BUILD").write_text(f"{have}\n")
            (self.root / "current" / ".healthy").write_text("1\n")

    def publish(self, build: int, key: Path, signers: Path, *, prerelease=False, draft=False, tag: str | None = None):
        out = self.tmp / "github" / f"b{build}-{len(self.releases)}"
        bundle = make_bundle_folder(out / "src", build)
        files = pub.package(bundle, out, build, "0.1.0-test", key, signers=signers if key.name == "ours" else key_signers(key))
        tag = tag or f"build-{build}"
        assets = []
        for f in files:
            url = f"{update.DOWNLOADS}{tag}/{f.name}"
            self.files[url] = f.read_bytes()
            assets.append({"name": f.name, "browser_download_url": url})
        self.releases.append({"tag_name": tag, "prerelease": prerelease, "draft": draft, "assets": assets})
        return tag

    def url(self, tag: str, name: str) -> str:
        return f"{update.DOWNLOADS}{tag}/{name}"

    def fetch(self, url, limit):
        if url == update.RELEASES:
            return json.dumps(self.releases[::-1][:30]).encode()           # newest first, one page
        if url == update.LATEST:                                           # GitHub's: the newest that is neither
            full = [r for r in self.releases if not r["draft"] and not r["prerelease"]]
            if not full:
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            return json.dumps(full[-1]).encode()
        data = self.files[url]
        if len(data) > limit:
            raise update.Refused("bigger than expected")
        return data

    def download(self, url, dest, limit):
        data = self.files[url]
        if len(data) > limit:
            raise update.Refused("the download is bigger than its signed size")
        dest.write_bytes(data)

    def install(self, script, login):
        self.installs.append((script.read_text(), login, sorted(p.name for p in script.parent.iterdir())))
        if self.code == 0:
            build = script.read_text().split("build ")[1].strip()
            (self.root / "current").mkdir(parents=True, exist_ok=True)
            (self.root / "current" / "BUILD").write_text(build + "\n")
            (self.root / "current" / ".healthy").write_text("1\n")
        return self.code

    def alarm(self):
        return self.ringing

    def now(self):
        return NOW


def key_signers(key: Path) -> Path:
    """A signers file for another key, so that a stranger can package a release with it."""
    path = key.with_suffix(".signers")
    path.write_text(f'skywave-release namespaces="skywave-update" {" ".join(Path(str(key) + ".pub").read_text().split()[:2])}\n')
    return path


@pytest.fixture
def pi(tmp_path, keys):
    ours, _, signers = keys
    p = Pi(tmp_path, signers)
    p.key = lambda build, **kw: p.publish(build, ours, signers, **kw)
    return p


def test_a_newer_signed_release_is_installed_by_its_own_installer(pi):
    pi.key(11)
    code, said = update.update(pi)
    assert (code, said) == (0, "installed build 11 (was 10)")
    assert pi.installs == [("#!/bin/sh\n# build 11\n", "kid-pc", ["install.sh", "release", "wheels"])]
    assert not (pi.state / "download").exists()                             # nothing left to fill the card
    note = json.loads((pi.state / "update.json").read_text())
    assert note["build"] == 11 and note["result"] == said and note["channel"] == "stable" and note["failed"] == {}
    assert note["checked"] == "2026-12-14T14:10:00+00:00"


def test_only_newer_releases_that_this_channel_takes_are_installed(pi):
    assert update.update(pi) == (0, "up to date (build 10)")                 # nothing promoted yet: GitHub says 404
    pi.key(9)
    pi.key(10)
    pi.key(12, draft=True)
    pi.key(13, prerelease=True)
    assert update.update(pi) == (0, "up to date (build 10)")
    assert pi.installs == []
    pi.etc.mkdir()
    (pi.etc / "channel").write_text("test\n")
    assert update.update(pi) == (0, "installed build 13 (was 10)")           # a bench Pi takes pre-releases, never drafts
    (pi.etc / "channel").write_text("nonsense\n")
    assert update.channel(pi) == "stable"


def test_a_promoted_release_is_found_however_many_test_builds_followed(pi):
    pi.key(11)
    for build in range(12, 45):
        pi.releases.append({"tag_name": f"build-{build}", "prerelease": True, "draft": False, "assets": []})
    assert update.update(pi) == (0, "installed build 11 (was 10)")


def test_the_newest_of_several_is_taken(pi):
    pi.etc.mkdir()
    (pi.etc / "channel").write_text("test\n")
    pi.key(11)
    pi.key(15)
    pi.key(12)
    assert update.update(pi)[1] == "installed build 15 (was 10)"


@pytest.mark.parametrize("spoil", ["another key", "changed manifest", "changed bundle", "longer bundle", "old release re-tagged"])
def test_nothing_is_installed_that_skywave_did_not_sign(pi, keys, spoil):
    _, theirs, signers = keys
    if spoil == "another key":
        pi.publish(11, theirs, signers)
    else:
        tag = pi.key(11)
        if spoil == "changed manifest":
            url = pi.url(tag, "update.json")
            pi.files[url] = pi.files[url].replace(b'"version": "0.1.0-test"', b'"version": "0.1.0-evil"')
        if spoil == "changed bundle":
            url = pi.url(tag, "skywave-bundle.zip")
            pi.files[url] = pi.files[url][:-1] + bytes([pi.files[url][-1] ^ 1])
        if spoil == "longer bundle":
            pi.files[pi.url(tag, "skywave-bundle.zip")] += b"x"
        if spoil == "old release re-tagged":                                  # a genuine old release, offered as a newer one
            pi.releases[0]["tag_name"] = "build-99"
    code, said = update.update(pi)
    assert code == 1 and pi.installs == [] and "build" in said or "bigger" in said
    assert update.installed_build(pi) == 10


def test_a_bad_newest_release_does_not_hide_a_good_one(pi, keys):
    _, theirs, signers = keys
    pi.etc.mkdir()
    (pi.etc / "channel").write_text("test\n")
    pi.key(11)
    pi.publish(12, theirs, signers)
    assert update.update(pi) == (0, "installed build 11 (was 10)")


def test_files_must_come_from_skywaves_own_releases(pi):
    pi.key(11)
    pi.releases[0]["assets"][0]["browser_download_url"] = "https://example.com/skywave-bundle.zip"
    assert update.update(pi) == (0, "up to date (build 10)")
    assert update.candidates({"message": "rate limited"}, "stable", 0) == []
    assert update.candidates([None, {"tag_name": "v0.1.0-pre.1", "assets": []}], "test", 0) == []


@pytest.mark.parametrize("alarm, why", [
    ({"mode": "ring", "wakes": None}, "an alarm is going off"),
    ({"mode": "glow", "wakes": None}, "an alarm is going off"),
    ({"mode": "night", "wakes": (NOW + timedelta(minutes=119)).isoformat()}, "an alarm is due within two hours"),
    ({"mode": "night", "wakes": (NOW + timedelta(minutes=121)).isoformat()}, None),
    ({"mode": "night", "wakes": None}, None),
    ({"error": "setup needed"}, None),
    (None, None),
])
def test_it_waits_for_a_moment_away_from_any_alarm(alarm, why):
    assert update.busy(alarm, NOW) == why


def test_near_an_alarm_it_leaves_things_alone_unless_told(pi):
    pi.key(11)
    pi.ringing = {"mode": "ring", "wakes": None}
    assert update.update(pi) == (0, "not now: an alarm is going off; it will look again later")
    assert pi.installs == []
    assert update.update(pi, force=True)[1] == "installed build 11 (was 10)"


def test_a_release_that_will_not_install_is_tried_three_times_then_left(pi):
    pi.key(11)
    pi.code = 1
    for _ in range(3):
        assert update.update(pi) == (1, "build 11 did not install; build 10 is still here")
    assert update.update(pi) == (1, "build 11 would not install, so it is left alone")
    assert len(pi.installs) == 3
    pi.code = 0
    assert update.update(pi, force=True) == (0, "installed build 11 (was 10)")
    assert json.loads((pi.state / "update.json").read_text())["failed"] == {}


def test_an_install_that_never_proved_healthy_is_replaced(pi):
    (pi.root / "current" / ".healthy").unlink()
    pi.key(10)
    assert update.update(pi) == (0, "installed build 10 (was 0)")


@pytest.mark.parametrize("name", ["../outside", "skywave-bundle/../../outside", "other/file", "/etc/passwd"])
def test_a_zip_cannot_write_outside_the_bundle(tmp_path, name):
    with zipfile.ZipFile(tmp_path / "bad.zip", "w") as z:
        z.writestr(name, "x")
    with pytest.raises(update.Refused, match="doesn't belong"):
        update.unpack(tmp_path / "bad.zip", tmp_path / "work")
    assert not (tmp_path / "outside").exists() and not (tmp_path / "work").exists()


def test_a_zip_may_not_hold_links_or_too_much(tmp_path, monkeypatch):
    link = zipfile.ZipInfo("skywave-bundle/install.sh")
    link.external_attr = 0o120777 << 16
    with zipfile.ZipFile(tmp_path / "link.zip", "w") as z:
        z.writestr(link, "/etc/passwd")
    with pytest.raises(update.Refused, match="doesn't belong"):
        update.unpack(tmp_path / "link.zip", tmp_path / "work")
    with zipfile.ZipFile(tmp_path / "big.zip", "w") as z:
        z.writestr("skywave-bundle/a", "12345")
    monkeypatch.setattr(update, "MAX_BUNDLE", 4)
    with pytest.raises(update.Refused, match="more than a bundle"):
        update.unpack(tmp_path / "big.zip", tmp_path / "work")


@pytest.mark.parametrize("bad", [b"not json", b'{"build": "11", "size": 1, "sha256": "' + b"a" * 64 + b'"}',
                                 b'{"build": 11, "size": 0, "sha256": "' + b"a" * 64 + b'"}',
                                 b'{"build": 11, "size": 1, "sha256": "short"}', b'{"build": 11}'])
def test_a_manifest_must_be_whole(bad):
    with pytest.raises(update.Refused, match="not what it should be"):
        update.read_manifest(bad, 11)


def test_no_internet_is_a_note_not_a_crash(pi):
    def down(url, limit):
        raise OSError("no route")
    pi.fetch = down
    code, said = update.update(pi)
    assert code == 1 and said == "could not check: no route"
    assert json.loads((pi.state / "update.json").read_text())["build"] == 10


def test_one_update_at_a_time(pi):
    import fcntl
    pi.state.mkdir()
    with open(pi.state / "lock", "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert update.update(pi) == (0, "an update is already under way")


def test_the_login_comes_from_the_installed_service(pi):
    assert update.login(pi) == "kid-pc"
    pi.unit.write_text("[Service]\n")
    with pytest.raises(update.Refused, match="which login"):
        update.login(pi)


def test_the_guard_reads_what_command_center_really_says(tmp_path):
    """Two alarms: the second one's sunrise glow starts before the first one rings."""
    from skywave_center import alarm
    days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    from skywave_center.config import Alarm
    slots = [Alarm(id=1, enabled=True, time="07:05", days=days, glow_minutes=0, sound="chimes"),
             Alarm(id=2, enabled=True, time="07:10", days=days, glow_minutes=30, sound="chimes")]
    at_five = datetime(2026, 12, 14, 5, 0, tzinfo=timezone.utc)
    said = json.loads(json.dumps(alarm.combined(slots, at_five, "UTC"), default=str))
    assert update.busy(said, at_five) == "an alarm is due within two hours"          # glow at 6:40


def test_a_download_that_is_cut_off_is_tried_again_and_a_damaged_one_is_given_up(pi, keys):
    pi.etc.mkdir()
    (pi.etc / "channel").write_text("test\n")
    pi.key(11)
    tag = pi.key(12)
    url = pi.url(tag, "skywave-bundle.zip")
    whole = pi.files[url]
    pi.files[url] = whole[:-10]
    for _ in range(5):
        assert update.update(pi) == (1, "could not check: the download was cut off")
    assert pi.installs == []
    pi.files[url] = whole[:-1] + bytes([whole[-1] ^ 1])                   # the right length, the wrong bytes
    assert update.update(pi) == (0, "installed build 11 (was 10)")        # the good one behind it is still taken
    assert json.loads((pi.state / "update.json").read_text())["failed"] == {"12": 1}


def test_a_bundle_without_its_python_packages_is_refused(pi, keys, tmp_path):
    ours, _, signers = keys
    with pytest.raises(SystemExit, match="no Python packages"):
        folder = make_bundle_folder(tmp_path / "src", 1)
        (folder / "wheels" / "pyyaml.whl").unlink()
        pub.package(folder, tmp_path / "out", 1, "x", ours, signers=signers)
    tag = pi.key(11)
    out = tmp_path / "github" / "b11-0"
    with zipfile.ZipFile(out / "again.zip", "w") as z:
        z.writestr("skywave-bundle/install.sh", "# build 11\n")
    manifest = out / "update.json"
    manifest.write_text(json.dumps({"build": 11, "size": (out / "again.zip").stat().st_size,
                                    "sha256": pub.make_bundle.sha256(out / "again.zip")}))
    pi.files[pi.url(tag, "skywave-bundle.zip")] = (out / "again.zip").read_bytes()
    pi.files[pi.url(tag, "update.json")] = manifest.read_bytes()
    pi.files[pi.url(tag, "update.json.sig")] = pub.sign(manifest, ours).read_bytes()
    assert update.update(pi) == (1, "build 11: its Python packages are missing")
    assert pi.installs == []


def test_it_never_goes_back_below_what_has_worked_here(pi):
    pi.etc.mkdir()
    (pi.etc / "channel").write_text("test\n")
    pi.state.mkdir()
    (pi.state / "highest").write_text("12\n")
    (pi.root / "current" / ".healthy").unlink()                            # the running one never proved it works
    pi.key(11)
    assert update.update(pi) == (0, "up to date (build 0)")
    pi.key(12)
    assert update.update(pi) == (0, "installed build 12 (was 0)")


def test_an_alarm_that_starts_during_the_download_stops_the_install(pi):
    pi.key(11)
    answers = iter([None, {"mode": "ring"}])
    pi.alarm = lambda: next(answers)
    assert update.update(pi) == (0, "not now: an alarm is going off; it will look again later")
    assert pi.installs == []


def run(pi, *argv, root=True, data_dir=None):
    out = io.StringIO()
    code = update.main(list(argv), pi, out, root_user=lambda: root, data_dir=data_dir)
    return code, out.getvalue()


def test_the_command(pi, tmp_path):
    pi.key(11)
    assert run(pi, "--status") == (0, "build 10; it has not looked for an update yet\n")
    assert run(pi, root=False)[0] == 2 and "sudo skywave-update" in run(pi, root=False)[1]
    assert run(pi, "--frce") == (2, "unknown option --frce (--force, --request, --status)\n")
    assert pi.installs == []
    (tmp_path / "data").mkdir()
    assert run(pi, "--request", root=False, data_dir=tmp_path / "data")[0] == 0
    assert (tmp_path / "data" / "update-now").exists()
    assert run(pi) == (0, "skywave-update: installed build 11 (was 10)\n")
    code, said = run(pi, "--status")
    assert said == "build 11 (stable channel); looked 2026-12-14T14:10:00+00:00: installed build 11 (was 10)\n"


def test_a_release_must_be_able_to_update_itself(pi, tmp_path):
    assert update.selftest(pi) is None and run(pi, "--selftest") == (0, "the updater is ready\n")
    pi.signers = tmp_path / "none"
    assert "is missing" in update.selftest(pi)
    for useless in ("# nothing\n", 'skywave-release namespaces="skywave-update" ssh-ed25519 AAAAnot-a-key\n'):
        pi.signers.write_text(useless)
        assert "holds no release key" in update.selftest(pi)
    assert run(pi, "--selftest")[0] == 1


def test_the_repos_own_key_file_is_usable():
    assert update.SIGNERS.parts[-2:] == ("deploy", "release-signers")          # beside the app, in every release
    assert update.selftest(update.Host(signers=ROOT / "deploy" / "release-signers")) is None
    line = (ROOT / "deploy" / "release-signers").read_text()
    assert line.startswith('skywave-release namespaces="skywave-update" ssh-ed25519 ') and len(line.split()) == 4


def test_the_real_host_limits_what_it_takes(tmp_path):
    (tmp_path / "f").write_bytes(b"x" * 10)
    h = update.Host()
    url = (tmp_path / "f").as_uri()
    assert h.fetch(url, 10) == b"x" * 10
    with pytest.raises(update.Refused):
        h.fetch(url, 9)
    h.download(url, tmp_path / "got", 10)
    assert (tmp_path / "got").read_bytes() == b"x" * 10
    with pytest.raises(update.Refused):
        h.download(url, tmp_path / "got", 9)


def test_the_publisher_refuses_the_wrong_key(tmp_path, keys):
    _, theirs, signers = keys
    with pytest.raises(SystemExit, match="no Pi would accept"):
        pub.package(make_bundle_folder(tmp_path / "src", 1), tmp_path / "out", 1, "x", theirs, signers=signers)


def test_only_a_commit_that_ci_passed_is_released():
    pub.check_tested("abc", run_gh=lambda *a: '[{"conclusion": "failure"}, {"conclusion": "success"}]')
    for said in ('[]', '[{"conclusion": "failure"}]', '[{"conclusion": ""}]'):
        with pytest.raises(SystemExit, match="CI has not passed"):
            pub.check_tested("abc", run_gh=lambda *a: said)


def test_the_command_never_imports_from_the_folder_it_is_started_in(tmp_path):
    (tmp_path / "json.py").write_text("open('planted-ran', 'w')\n")
    env = {"PATH": "/usr/bin:/bin", "SKYWAVE_PYTHON": sys.executable, "SKYWAVE_ROOT": str(tmp_path / "opt")}
    p = subprocess.run(["sh", str(ROOT / "apps" / "center" / "bin" / "skywave-update"), "--status"], cwd=tmp_path, env=env,
                       capture_output=True, text=True)
    assert "has not looked" in p.stdout, p.stderr
    assert not (tmp_path / "planted-ran").exists()


def release_tree(root, healthy: dict):
    for name, when in healthy.items():
        rel = root / "releases" / name
        (rel / "deploy" / "systemd").mkdir(parents=True)
        (rel / "deploy" / "systemd" / "skywave.service").write_text(f"User=@USER@\nExecStart=@ROOT@/{name} @DATA@\n")
        (rel / "deploy" / "systemd" / "skywave-update.service").write_text(f"ExecStart=@ROOT@/{name}-updater\n")
        if when:
            (rel / ".healthy").write_text("1\n")
            os.utime(rel / ".healthy", (when, when))


def recover(root, etc, unit, tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    (bin_dir / "systemctl").write_text("#!/bin/sh\n")
    (bin_dir / "systemctl").chmod(0o755)
    return subprocess.run(["sh", str(ROOT / "deploy" / "recover.sh"), str(root), str(etc), str(unit)], capture_output=True,
                          text=True, env={"PATH": f"{bin_dir}:/usr/bin:/bin"}, check=True).stdout


def test_at_boot_a_release_that_never_worked_gives_way_to_the_last_that_did(tmp_path):
    root, etc, unit = tmp_path / "opt", tmp_path / "etc", tmp_path / "skywave.service"
    release_tree(root, {"old": 1_000_000, "good": 2_000_000, "cut-off": 0})
    etc.mkdir()
    (etc / "install.env").write_text('USER_NAME="kid-pc"\nDATA_DIR="/home/kid-pc/.skywave"\n')
    (root / "current").symlink_to(root / "releases" / "cut-off")
    assert "back to" in recover(root, etc, unit, tmp_path)
    assert (root / "current").resolve() == (root / "releases" / "good").resolve()
    assert unit.read_text() == f"User=kid-pc\nExecStart={root}/good /home/kid-pc/.skywave\n"
    assert (tmp_path / "skywave-update.service").read_text() == f"ExecStart={root}/good-updater\n"   # its updater too
    unit.write_text("untouched")
    assert recover(root, etc, unit, tmp_path) == "" and unit.read_text() == "untouched"      # a healthy one is left alone


def test_at_boot_with_nothing_that_ever_worked_it_changes_nothing(tmp_path):
    root = tmp_path / "opt"
    release_tree(root, {"first": 0})
    (root / "current").symlink_to(root / "releases" / "first")
    assert recover(root, tmp_path / "etc", tmp_path / "unit", tmp_path) == ""
    assert (root / "current").resolve().name == "first"


def test_publishing_needs_a_committed_and_pushed_tree(tmp_path):
    git = lambda *a, cwd: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *a],
                                         cwd=cwd, check=True, capture_output=True, text=True)
    git("init", "-q", "--bare", "-b", "main", str(tmp_path / "origin.git"), cwd=tmp_path)
    git("clone", "-q", str(tmp_path / "origin.git"), "work", cwd=tmp_path)
    work = tmp_path / "work"
    (work / "a").write_text("1")
    git("add", "a", cwd=work)
    git("commit", "-qm", "one", cwd=work)
    git("push", "-q", "origin", "HEAD:main", cwd=work)
    assert pub.check_ready(work) == git("rev-parse", "HEAD", cwd=work).stdout.strip()
    (work / "a").write_text("2")
    with pytest.raises(SystemExit, match="uncommitted"):
        pub.check_ready(work)
    git("commit", "-qam", "two", cwd=work)
    with pytest.raises(SystemExit, match="push it first"):
        pub.check_ready(work)


def test_a_new_release_is_for_testing_until_it_is_promoted(monkeypatch):
    said = []
    pub.promote(57, run_gh=lambda *a: said.append(a))
    assert said[0][:5] == ("release", "edit", "build-57", "--prerelease=false", "--latest")


def test_the_screen_is_told_which_build_is_serving(tmp_path, monkeypatch):
    assert server.release() == "dev"                                        # a checkout has no VERSION or BUILD
    (tmp_path / "VERSION").write_text("0.1.0-abc\n")
    (tmp_path / "BUILD").write_text("57\n")
    monkeypatch.setattr(server, "__file__", str(tmp_path / "apps" / "center" / "skywave_center" / "server.py"))
    assert server.release() == "0.1.0-abc 57"


def test_the_publishers_build_number_counts_commits_and_goes_in_the_tarball(tmp_path):
    n = int(subprocess.run(["git", "rev-list", "--count", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout)
    assert pub.make_bundle.build_number() == n
    pub.make_bundle.make_tar(tmp_path / "a.tar.gz", ["deploy/release-signers"], "v", build=57)
    with tarfile.open(tmp_path / "a.tar.gz") as t:
        assert t.extractfile("BUILD").read() == b"57\n"
        assert t.getnames() == ["VERSION", "BUILD", "deploy/release-signers"]


@pytest.mark.skipif(not shutil.which("sh"), reason="needs a shell")
def test_the_update_units_run_the_updater_and_nothing_else():
    d = ROOT / "deploy" / "systemd"
    service = (d / "skywave-update.service").read_text()
    assert " -P -m skywave_center.update\n" in service
    assert "Before=skywave.service" in (d / "skywave-recover.service").read_text() and "runuser -u @USER@ -- /bin/rm -rf -- @DATA@/update-now" in service
    assert "PathExists=@DATA@/update-now" in (d / "skywave-update.path").read_text()
    assert "OnCalendar=*-*-* 13,16:10" in (d / "skywave-update.timer").read_text()


def test_the_real_host_runs_the_new_installer_without_a_reboot(tmp_path):
    script = tmp_path / "install.sh"
    script.write_text(f'echo "$@" > {tmp_path}/args\nexit 3\n')
    assert update.Host().install(script, "kid-pc") == 3
    assert (tmp_path / "args").read_text() == "--no-reboot --no-kiosk --user kid-pc\n"


def test_the_real_host_asks_command_center_about_alarms():
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.path == "/api/alarm" else 409)
            self.end_headers()
            self.wfile.write(b'{"mode": "ring"}')

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        host = update.Host(port=srv.server_address[1], wait=0)
        assert host.alarm() == {"mode": "ring"} and host.now().tzinfo is not None
    finally:
        srv.shutdown()
        srv.server_close()
    assert update.Host(port=srv.server_address[1], wait=0).alarm() is None  # nothing answering: go ahead and mend it


def test_on_a_pi_it_looks_where_the_installer_puts_things(monkeypatch):
    for name in ("SKYWAVE_ROOT", "SKYWAVE_PORT"):
        monkeypatch.delenv(name, raising=False)
    h = update.Host()
    assert (str(h.root), str(h.state), str(h.etc), str(h.unit), h.port) == (
        "/opt/skywave", "/var/lib/skywave", "/etc/skywave", "/etc/systemd/system/skywave.service", 8080)
    monkeypatch.setenv("SKYWAVE_ROOT", "/elsewhere")
    monkeypatch.setenv("SKYWAVE_PORT", "9000")
    assert (str(update.Host().root), update.Host().port) == ("/elsewhere", 9000)


def test_drafts_and_odd_entries_never_get_in_the_way(pi):
    pi.etc.mkdir()
    (pi.etc / "channel").write_text("test\n")
    pi.key(11)
    pi.key(20, draft=True)
    pi.releases += [{"tag_name": "nonsense", "assets": []}, None, {"tag_name": "build-3", "assets": []}]     # listed first
    assert update.update(pi) == (0, "installed build 11 (was 10)")


def test_a_release_it_has_given_up_on_does_not_hide_the_one_behind_it(pi):
    pi.etc.mkdir()
    (pi.etc / "channel").write_text("test\n")
    pi.key(11)
    tag = pi.key(12)
    url = pi.url(tag, "skywave-bundle.zip")
    pi.files[url] = pi.files[url][:-1] + bytes([pi.files[url][-1] ^ 1])
    pi.code = 1                                                   # 11 will not install, so 12 keeps being looked at
    for _ in range(3):
        update.update(pi)
    assert json.loads((pi.state / "update.json").read_text())["failed"] == {"11": 3, "12": 3}
    pi.code = 0
    del pi.files[url]                                             # given up on: not even downloaded again
    pi.key(13)
    pi.releases.insert(0, pi.releases.pop(1))
    assert update.update(pi) == (0, "installed build 13 (was 10)")


def test_what_it_leaves_behind_can_be_read_but_downloads_stay_private(pi):
    pi.key(11)
    seen = []
    inner = pi.install
    pi.install = lambda script, login: (seen.append((pi.state / "download").stat().st_mode & 0o777), inner(script, login))[1]
    update.update(pi)
    assert seen == [0o700]
    assert (pi.state / "update.json").stat().st_mode & 0o777 == 0o644


def test_a_spoiled_note_or_a_refusing_github_is_survived(pi):
    pi.state.mkdir()
    (pi.state / "update.json").write_text("[1]")
    pi.key(11)

    def limited(url, limit):
        raise urllib.error.HTTPError(url, 403, "rate limit exceeded", {}, None)
    pi.fetch = limited
    code, said = update.update(pi)
    assert code == 1 and said.startswith("could not check: HTTP Error 403")


def test_force_on_the_command_line_means_even_near_an_alarm(pi):
    pi.key(11)
    pi.ringing = {"mode": "ring"}
    assert run(pi) == (0, "skywave-update: not now: an alarm is going off; it will look again later\n")
    assert run(pi, "--force") == (0, "skywave-update: installed build 11 (was 10)\n")


def test_another_signers_line_is_not_our_key(pi, keys):
    _, _, signers = keys
    pi.signers = pi.tmp / "signers"
    pi.signers.write_text(signers.read_text().replace("skywave-release ", "someone-else ", 1))
    assert "holds no release key" in update.selftest(pi)


def test_after_a_boot_it_waits_for_command_center_to_answer(monkeypatch):
    import urllib.request
    answers = [OSError("refused"), OSError("refused"), io.BytesIO(b'{"mode": "glow"}')]

    def urlopen(url, timeout):
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(update.time, "sleep", lambda s: None)
    assert update.Host(wait=60).alarm() == {"mode": "glow"}


def test_the_installer_is_run_from_the_root_folder(tmp_path):
    script = tmp_path / "install.sh"
    script.write_text(f"pwd > {tmp_path}/where\n")
    update.Host().install(script, "kid-pc")
    assert (tmp_path / "where").read_text() == "/\n"
