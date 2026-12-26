"""Looking for a Skywave update from the grown-ups screen (behind the PIN): what is installed, what the last look said,
and a button that asks for a look now.

The asking is what `skywave-update --request` does: a file called update-now appears in the data folder, and the Pi's
update service (skywave-update.path, which runs as root) looks right away, installs a newer release signed with
Skywave's release key if there is one, and writes what it found. Command Center only drops the file and reads that
note; it never installs anything itself, and it can't make the updater do more than the timer already does each
afternoon. Demo mode answers from a pretend Pi and never touches a file.
"""
from __future__ import annotations

import subprocess

from . import clock, config, feeds, update

DOES = ("update", "update-check")
_demo = {"checked": None, "result": None}


def flag():
    return config.DATA_DIR / "update-now"


def looking() -> bool:
    """Is the update service looking or installing right now? systemd tells any login. The file asking for a look is
    taken away as the service starts, so the file alone would say "done" while the look has only begun."""
    try:
        said = subprocess.run(["systemctl", "is-active", "skywave-update.service"], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return False                                     # no systemd (a bench machine): only the file counts
    return said in ("activating", "active", "reloading")


def state(h: update.Host | None = None) -> dict:
    """What the grown-up sees: the build here, the channel, when it last looked and what it found, and whether a look
    is asked for or under way (from the tap until the service has written its note)."""
    if feeds.demo():
        return {"build": 56, "channel": "stable", "checked": _demo["checked"], "result": _demo["result"], "asking": False}
    h = h or update.Host()
    last = update.load_state(h)
    checked, result = last.get("checked"), last.get("result")
    return {"build": update.installed_build(h), "channel": update.channel(h),
            "checked": checked if isinstance(checked, str) else None, "result": result if isinstance(result, str) else None,
            "asking": flag().exists() or looking()}


def check() -> dict:
    """Ask for a look now. Asking twice is the same as asking once."""
    if feeds.demo():
        _demo.update(checked=clock.now().isoformat(timespec="seconds"), result="up to date (build 56)")
    else:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        flag().touch()
        return state() | {"asking": True}                # the service may already have taken the file away: it has still only begun
    return state()


def grownup(body: dict) -> tuple[int, dict]:
    """The grown-ups screen's update line (the PIN has been checked)."""
    if body.get("do") == "update-check":
        try:
            return 200, {"ok": True, "update": check()}
        except OSError:
            return 500, {"error": "Command Center couldn't ask for a look. Try again."}
    return 200, {"ok": True, "update": state()}


def demo_reset() -> None:
    _demo.update(checked=None, result=None)
