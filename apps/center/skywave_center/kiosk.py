"""Tidy Chromium's profile before the kiosk starts it.

A Pi gets unplugged without warning. Chromium then comes back asking to "restore pages" and, if the old process
number happens to belong to something else now, refuses to start because the profile looks busy. Neither is
acceptable on a screen with an alarm. `prep` is run by `bin/skywave-kiosk` just before Chromium starts:

    python -m skywave_center.kiosk prep <profile folder>
    python -m skywave_center.kiosk wait <url> <seconds>      (exit 0 once the server answers)

`prep` marks the last session as ended cleanly, deletes the stale "this profile is in use" markers and clears the
browser's saved copies of the screen. Chromium is
never running at that moment: the kiosk script is the only thing that starts it.
"""
# Mutation testing leaves these alive on purpose: the case of "Default" and "Preferences" (a Mac's disk ignores case, so
# only Linux can tell; deploy/test/run.sh reads the real file there) and the words of the error raised and caught
# inside `prep`, which nobody sees.
import json
import os
import shutil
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


def main(argv: list[str]) -> int:
    if len(argv) == 4 and argv[1] == "wait":
        return 0 if wait(argv[2], float(argv[3])) else 1
    if len(argv) == 3 and argv[1] == "prep":
        for line in prep(Path(argv[2])):
            print("kiosk:", line)
        return 0
    print("usage: python -m skywave_center.kiosk prep <profile folder> | wait <url> <seconds>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
