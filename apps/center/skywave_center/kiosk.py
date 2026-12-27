"""Tidy Chromium's profile before the kiosk starts it.

A Pi gets unplugged without warning. Chromium then comes back asking to "restore pages" and, if the old process
number happens to belong to something else now, refuses to start because the profile looks busy. Neither is
acceptable on a screen with an alarm. `prep` is run by `bin/skywave-kiosk` just before Chromium starts:

    python -m skywave_center.kiosk prep <profile folder>
    python -m skywave_center.kiosk wait <url> <seconds>      (exit 0 once the server answers)
    python -m skywave_center.kiosk watch <profile folder> <url>   (runs for good; see `watch`)

`prep` marks the last session as ended cleanly, deletes the stale "this profile is in use" markers and clears the
browser's saved copies of the screen. Chromium is
never running at that moment: the kiosk script is the only thing that starts it.
"""
# Mutation testing leaves these alive on purpose: the case of "Default" and "Preferences" (a Mac's disk ignores case, so
# only Linux can tell; deploy/test/run.sh reads the real file there) and the words of the error raised and caught
# inside `prep`, which nobody sees.
import json
import os
import re
import shutil
import signal
import sys
import time
import urllib.request
from pathlib import Path

LOCKS = ("SingletonLock", "SingletonSocket", "SingletonCookie")
# Chromium's saved copies of pages and code. The server says "check again" on every file, but a browser that kept a
# copy while the app was being updated must not keep showing yesterday's screen, so they go at every start.
CACHES = ("Default/Cache", "Default/Code Cache", "GrShaderCache", "ShaderCache")


def prep(profile: Path) -> list[str]:
    """Make `profile` safe to open. Returns what it did, for the log. Never raises for a damaged profile."""
    profile = Path(profile)
    done = []
    (profile / "Default").mkdir(parents=True, exist_ok=True)
    for name in CACHES:
        if (profile / name).exists():
            shutil.rmtree(profile / name, ignore_errors=True)
            done.append(f"cleared {name}")
    for name in LOCKS:
        lock = profile / name
        if lock.is_symlink() or lock.exists():            # a dangling symlink is how Chromium writes the lock
            lock.unlink()
            done.append(f"removed {name}")
    prefs = profile / "Default" / "Preferences"
    try:
        data = json.loads(prefs.read_text())
        if not isinstance(data, dict):
            raise ValueError("preferences are not an object")
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError):
        done.append("started a fresh Preferences file; the old one was damaged")
        data = {}
    prof = data.get("profile") if isinstance(data.get("profile"), dict) else {}
    if prof.get("exit_type") != "Normal" or prof.get("exited_cleanly") is not True:
        prof["exit_type"], prof["exited_cleanly"] = "Normal", True
        data["profile"] = prof
        tmp = prefs.with_name(f".Preferences.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data))
        os.replace(tmp, prefs)
        done.append("marked the last session as ended cleanly")
    return done


def answers(url: str, timeout: float = 2) -> bool:
    """True when Command Center's server says it is up."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.status == 200 and bool(json.load(r).get("ok"))
    except (OSError, ValueError, AttributeError):
        return False


def wait(url: str, seconds: float, ask=answers, sleep=time.sleep, clock=time.monotonic) -> bool:
    """Wait until `url` answers, for at most `seconds`. The screen should never open on a refused connection."""
    end = clock() + seconds
    while True:
        if ask(url):
            return True
        if clock() >= end:
            return False
        sleep(1)


# The watchdog. A page can fail in ways nothing inside the page can fix: it opened while the server was down or
# mid-update and shows nothing, or its renderer hung. The screen says "alive" to the server every 30 seconds
# (`/api/alive`); `/api/watch` says how long ago that was. A browser that has been open for SILENT seconds, on a server
# that has been up that long, with no word from any screen for that long, is stopped. `bin/skywave-session` starts
# it again within a few seconds, on a fresh page.
SILENT = 150                # five missed check-ins
POLL = 20


def kiosk_pids(profile: Path, proc: Path = Path("/proc")) -> list[int]:
    """The kiosk browser's main process: Chromium started with this profile folder and --kiosk (its helpers carry --type=).

    Chromium rewrites its own command line when it starts, so on the Pi /proc/<pid>/cmdline is ONE string with spaces
    between the words (one NUL at the end), not one NUL-separated word each. Both shapes are read the same way here."""
    found = []
    mine = re.compile(r"(?:^| )--user-data-dir=" + re.escape(str(profile)) + r"(?: |$)")
    for d in proc.iterdir():
        if not d.name.isdigit():
            continue
        try:
            raw = (d / "cmdline").read_bytes()
        except OSError:
            continue
        text = raw.replace(b"\0", b" ").decode("utf-8", "replace").strip()
        exe = os.path.basename(text.split(" ", 1)[0])
        if "chrom" in exe and mine.search(text) and re.search(r"(?:^| )--kiosk(?: |$)", text) and not re.search(r"(?:^| )--type=", text):
            found.append(int(d.name))
    return sorted(found)


def asked(url: str, timeout: float = 3) -> dict | None:
    """The server's answer to /api/watch, or None when it does not answer."""
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/watch", timeout=timeout) as r:
            d = json.load(r)
        ago = d.get("seen_ago")
        if isinstance(d.get("up"), int) and (ago is None or isinstance(ago, int)):
            return d
    except (OSError, ValueError, AttributeError):
        pass
    return None


def stuck(seen: dict | None, open_for: float, silent: float = SILENT) -> bool:
    """True when the browser has been open `open_for` seconds and the server `seen` has heard no screen for as long."""
    if seen is None or open_for < silent or seen["up"] < silent:
        return False
    return seen["seen_ago"] is None or seen["seen_ago"] >= silent


def stop(pid: int, kill=os.kill, sleep=time.sleep, alive=lambda p: Path(f"/proc/{p}").exists()) -> None:
    """Ask the browser to quit; if it has not in 10 seconds, make it."""
    try:
        kill(pid, signal.SIGTERM)
        for _ in range(10):
            sleep(1)
            if not alive(pid):
                return
        kill(pid, signal.SIGKILL)
    except OSError:
        pass                                              # already gone


def watch(profile: Path, url: str, ask=asked, pids=kiosk_pids, stop=stop, sleep=time.sleep, clock=time.monotonic,
          log=print, rounds: int | None = None) -> None:
    """Look every POLL seconds; stop a browser that has shown no sign of life. `rounds` is for tests."""
    first = {}                                            # pid -> when this watchdog first saw it
    n = 0
    while rounds is None or n < rounds:
        n += 1
        now = clock()
        try:
            running = pids(Path(profile))
            first = {p: first.get(p, now) for p in running}
            seen = ask(url)
            for pid, since in list(first.items()):
                if stuck(seen, now - since):
                    log(f"kiosk: no sign of life from the screen for {SILENT} seconds; restarting the browser (pid {pid})", flush=True)
                    stop(pid)
                    first.pop(pid, None)
        except Exception as e:                            # nothing here may stop the watch
            log(f"kiosk: watch error: {e!r}", flush=True)
        sleep(POLL)


def main(argv: list[str]) -> int:
    if len(argv) == 4 and argv[1] == "wait":
        return 0 if wait(argv[2], float(argv[3])) else 1
    if len(argv) == 3 and argv[1] == "prep":
        for line in prep(Path(argv[2])):
            print("kiosk:", line)
        return 0
    if len(argv) == 4 and argv[1] == "watch":
        watch(Path(argv[2]), argv[3])
        return 0
    print("usage: python -m skywave_center.kiosk prep <profile folder> | wait <url> <seconds> | watch <profile folder> <url>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
