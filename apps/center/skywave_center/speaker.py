"""The speaker: pair a Bluetooth one once (over SSH), and keep it connected and the default sound output.

    skywave-speaker pair [--name WORDS | --mac AA:BB:..]   turn on pairing mode on the speaker first, then run this
    skywave-speaker status                                  what is remembered and whether it is connected
    skywave-speaker connect                                 connect the remembered speaker now
    skywave-speaker forget                                  remove the remembered speaker
    skywave-speaker watch                                   what the desktop session runs: reconnect for ever

A USB speaker needs none of this: it is found by `skywave-doctor` and made the default output at every login.
A Bluetooth speaker has to be paired once; this remembers it (in ~/.skywave/speaker.json, readable by the login only)
and then, for as long as the session runs, connects it whenever it is switched on or drops, and makes it the default
output. BlueZ and WirePlumber are asked, never replaced: pairing is `bluetoothctl`, sound outputs are `wpctl`.

Everything talks to the machine through a `Host` (see doctor.py) and, for pairing, a `spawn` function, so the tests
run against pretend ones. Nothing about how a given speaker behaves is assumed beyond Bluetooth audio (A2DP) itself.
"""
import fcntl
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import config, doctor

MAC = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$", re.I)
PAIRED = ("Pairing successful", "AlreadyExists")              # bluetoothctl's own words; already paired is fine
FAILED = ("Failed", "not available", "Authentication", "Error")                # any refusal bluetoothctl words
KEEP_AWAKE = """\
# Written by skywave-speaker: keep the Bluetooth speaker's sound output awake, so the alarm's first notes are not lost.
# Remove this file (or run: skywave-speaker keep-awake off) to go back to WirePlumber's defaults.
monitor.bluez.rules = [
  {
    matches = [
      { node.name = "~bluez_output.*" }
    ]
    actions = {
      update-props = {
        session.suspend-timeout-seconds = 0
        node.pause-on-idle = false
      }
    }
  }
]
"""


def path(data_dir: Path | None = None) -> Path:
    return (data_dir or config.DATA_DIR) / "speaker.json"


def load(data_dir: Path | None = None) -> dict | None:
    """The remembered speaker as {"mac", "name"}, or None. A damaged file is no speaker, never an error."""
    try:
        got = json.loads(path(data_dir).read_text())
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) and MAC.match(str(got.get("mac", ""))) else None


def save(mac: str, name: str, data_dir: Path | None = None) -> None:
    p = path(data_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"mac": mac.upper(), "name": name}, f)
    os.replace(tmp, p)


ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\r")
NEW_OR_LISTED = re.compile(r"^(?:\[NEW\]\s+)?Device ((?:[0-9A-F]{2}:){5}[0-9A-F]{2}) (.+)$", re.I)
NAME_CHANGED = re.compile(r"^\[CHG\]\s+Device ((?:[0-9A-F]{2}:){5}[0-9A-F]{2}) (?:Name|Alias): (.+)$", re.I)


def parse_devices(text: str) -> dict[str, str]:
    """{mac: name} from bluetoothctl's lines: "[NEW] Device AA:BB:.. Name", the plain "Device AA:BB:.. Name" of
    `devices`, and "[CHG] Device AA:BB:.. Name: Name" when a name arrives late. Other changes (signal strength and
    so on) are not names. Colour codes are stripped. A device that has no name yet shows its address with dashes: it is
    left out, since nobody could pick it."""
    found = {}
    for raw in text.splitlines():
        line = ANSI.sub("", raw).strip()
        m = NEW_OR_LISTED.match(line) or NAME_CHANGED.match(line)
        if m:
            mac, name = m.group(1).upper(), m.group(2).strip()
            if name.replace("-", ":").upper() != mac:
                found[mac] = name
    return found


def scan(h: doctor.Host, seconds: int = 12) -> dict[str, str]:
    h.run(["rfkill", "unblock", "bluetooth"])
    h.run(["bluetoothctl", "power", "on"])
    rc, out = h.run(["bluetoothctl", "--timeout", str(seconds), "scan", "on"], timeout=seconds + 15)
    rc2, known = h.run(["bluetoothctl", "devices"])
    return parse_devices(out) | (parse_devices(known) if rc2 == 0 else {})


def choose(devices: dict[str, str], name: str | None = None, mac: str | None = None) -> tuple[str, str] | str:
    """The speaker to pair: by address, or by words in its name that match exactly one device. Returns (mac, name),
    or a sentence saying what to do when there is no single answer."""
    if mac:
        mac = mac.upper()
        return (mac, devices.get(mac, mac)) if MAC.match(mac) else f"{mac} is not a Bluetooth address (like AA:BB:CC:DD:EE:FF)."
    if not devices:
        return "No Bluetooth devices were found. Put the speaker in pairing mode (see its instructions) and run this again."
    if name:
        hits = {m: n for m, n in devices.items() if name.lower() in n.lower()}
        if len(hits) == 1:
            return next(iter(hits.items()))
        return (f"No device has {name!r} in its name." if not hits else
                f"More than one device has {name!r} in its name: " + ", ".join(f"{n} ({m})" for m, n in hits.items()) + ". Use --mac.")
    return "Say which one: " + ", ".join(f"{n} ({m})" for m, n in devices.items()) + ". Run again with --name WORDS or --mac ADDRESS."


def spawn_bluetoothctl():
    return subprocess.Popen(["bluetoothctl", "--agent", "NoInputNoOutput"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, bufsize=1)


def queue_reader(p):
    """A function `read(timeout)` for a process's output: a line, "" when nothing came in time, None at the end. A
    thread does the blocking reads, so a bluetoothctl that goes quiet can never hang the pairing."""
    lines: queue.Queue = queue.Queue()

    def pump():
        for line in iter(p.stdout.readline, ""):
            lines.put(line)
        lines.put(None)

    threading.Thread(target=pump, daemon=True).start()

    def read(timeout: float):
        try:
            return lines.get(timeout=timeout)
        except queue.Empty:
            return ""
    return read


def pair(mac: str, spawn=spawn_bluetoothctl, patience: float = 30, clock=time.monotonic, reader=queue_reader) -> tuple[bool, str]:
    """Pair, trust and connect through one bluetoothctl that stays open (the pairing agent only lives as long as it
    does). Returns (worked, what bluetoothctl last said). Every wait has an end: a bluetoothctl that says nothing, or
    that words a refusal in a way we do not know, ends in "no answer" after `patience` seconds, never a hang."""
    p = spawn()
    read = reader(p)
    log: list[str] = []
    try:
        for cmd, ok_words in (("default-agent", ("Default agent request successful",)), (f"pair {mac}", PAIRED),
                              (f"trust {mac}", ("trust succeeded",)), (f"connect {mac}", ("Connection successful",))):
            p.stdin.write(cmd + "\n")
            p.stdin.flush()
            end = clock() + (3 if cmd == "default-agent" else patience)     # the agent line is only a courtesy to wait for
            while True:
                line = read(0.2)
                if line is None:
                    return False, "bluetoothctl ended: " + (log[-1] if log else "no answer")
                if line:
                    line = ANSI.sub("", line)
                    log.append(line.strip())
                    if any(w in line for w in ok_words):
                        break
                    if any(w in line for w in FAILED) and cmd != "default-agent":
                        return False, line.strip()
                if clock() > end:                       # checked after every line too: chatter must not hold it open
                    if cmd == "default-agent":
                        break
                    return False, f"no answer to '{cmd.split()[0]}' within {patience:.0f} seconds"
        return True, log[-1] if log else ""
    finally:
        try:
            p.stdin.write("quit\n")
            p.stdin.flush()
        except (OSError, ValueError):
            pass
        try:
            p.wait(timeout=5)
        except Exception:
            p.kill()


def is_connected(h: doctor.Host, mac: str) -> bool:
    rc, out = h.run(["bluetoothctl", "info", mac])
    return rc == 0 and bool(re.search(r"^\s*Connected:\s*yes", out, re.M | re.I))


def connect(h: doctor.Host, mac: str, force: bool = False) -> bool:
    """Connected, or connect it. `force` asks even when it says it is connected: a speaker can be connected with its
    audio part down, and asking again is how BlueZ brings the missing part up."""
    h.run(["rfkill", "unblock", "bluetooth"])
    if is_connected(h, mac) and not force:
        return True
    h.run(["bluetoothctl", "power", "on"])                 # the desktop can switch the controller off; it is cheap to ask
    h.run(["bluetoothctl", "connect", mac], timeout=25)
    return is_connected(h, mac)


def wireplumber_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "wireplumber" / "wireplumber.conf.d"


def keep_awake(h: doctor.Host, on: bool, conf_dir: Path | None = None) -> str:
    """Write (or remove) the WirePlumber rule that stops the speaker's output from being put to sleep."""
    f = (conf_dir or wireplumber_dir()) / "51-skywave-bluetooth.conf"
    if on:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(KEEP_AWAKE)
    else:
        f.unlink(missing_ok=True)
    rc, out = h.run(["systemctl", "--user", "restart", "wireplumber"])
    said = f"keep-awake {'on' if on else 'off'} ({f})"
    return said if rc == 0 else said + f"; WirePlumber would not restart ({out[:80] or 'no answer'}): it applies at the next start"


def watch_step(h: doctor.Host, state: dict, now: float, sleep=time.sleep) -> float:
    """One look: connect the remembered speaker if it is not connected, and make it the default output when it
    comes up. Returns how many seconds to wait before the next look (longer after failures).

    Three things can be half-done, and each is tried again at the next look: the link is up but the speaker's sound
    output has not appeared (BlueZ reports the link before WirePlumber shows the output) or never does (the audio
    part of the connection is down: asking BlueZ to connect again brings it up, and after four looks it is
    disconnected and connected afresh)."""
    saved = load(h.data_dir)
    if not saved:
        return 60
    if not connect(h, saved["mac"], force=state.get("nosink", 0) > 0):
        state["up"], state["fails"], state["nosink"] = False, min(state.get("fails", 0) + 1, 4), 0
        return 15 * 2 ** (state["fails"] - 1)           # 15, 30, 60, 120 seconds: a speaker that is off costs little
    state["fails"] = 0
    if state.get("up") and now - state.get("checked", 0) <= 60:
        return 15
    said = doctor.fix_sound(h, tries=6, sleep=sleep)
    if said and said[0] in (doctor.NO_SPEAKER, doctor.WONT_TAKE):
        state["up"], state["nosink"] = False, state.get("nosink", 0) + 1
        if state["nosink"] >= 4:
            h.run(["bluetoothctl", "disconnect", saved["mac"]])
            state["nosink"] = 1
        return 15
    state["up"], state["nosink"], state["checked"] = True, 0, now
    return 15


def single_instance(data_dir: Path):
    """The open lock file if this is the only watcher for this login, else None (keep the file open to keep the lock)."""
    lock = (data_dir / "speaker.lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    f = open(lock, "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def watch(h: doctor.Host, sleep=time.sleep, clock=time.monotonic, rounds: int | None = None) -> None:
    state: dict = {}
    n = 0
    while rounds is None or n < rounds:
        sleep(watch_step(h, state, clock(), sleep))
        n += 1


def status(h: doctor.Host) -> list[str]:
    saved = load(h.data_dir)
    if not saved:
        return ["No Bluetooth speaker is remembered. (A USB speaker needs nothing: run skywave-doctor.)"]
    on = is_connected(h, saved["mac"])
    return [f"{saved['name']} ({saved['mac']}): {'connected' if on else 'not connected'}"]


def main(argv: list[str], host: doctor.Host | None = None, out=sys.stdout, spawn=spawn_bluetoothctl) -> int:
    h = host or doctor.Host()
    say = lambda *a: print(*a, file=out)
    cmd, rest = (argv[0], argv[1:]) if argv else ("", [])
    if cmd == "pair":
        name = rest[rest.index("--name") + 1] if "--name" in rest and rest.index("--name") + 1 < len(rest) else None
        mac = rest[rest.index("--mac") + 1] if "--mac" in rest and rest.index("--mac") + 1 < len(rest) else None
        say("Looking for Bluetooth devices for 12 seconds (the speaker must be in pairing mode)...")
        picked = choose(scan(h), name, mac)                 # even with an address: BlueZ pairs only what it has seen
        if isinstance(picked, str):
            say(picked)
            return 1
        mac, dev_name = picked
        say(f"Pairing with {dev_name} ({mac})...")
        worked, last = pair(mac, spawn)
        if not worked:
            say(f"Could not pair: {last}")
            say("Put the speaker back in pairing mode and try again; if it keeps failing, remove it from the speaker's memory too.")
            return 1
        save(mac, dev_name, h.data_dir)
        say(keep_awake(h, True))
        said = doctor.fix_sound(h, tries=10, sleep=time.sleep)
        for line in said:
            say("sound:", line)
        say("Done. Next: skywave-doctor, then skywave-doctor --beep.")
        return 0 if not said or said[0] not in (doctor.NO_SPEAKER, doctor.WONT_TAKE) else 1
    if cmd == "connect":
        saved = load(h.data_dir)
        if not saved:
            say("No Bluetooth speaker is remembered: run skywave-speaker pair first.")
            return 1
        if not connect(h, saved["mac"]):
            say(f"Could not connect {saved['name']}: is it switched on, and in range?")
            return 1
        said = doctor.fix_sound(h, tries=10, sleep=time.sleep)
        for line in said:
            say("sound:", line)
        if said and said[0] in (doctor.NO_SPEAKER, doctor.WONT_TAKE):
            say(f"{saved['name']} is connected, but its sound output is not there. Try: skywave-speaker connect again, or switch it off and on.")
            return 1
        say(f"{saved['name']} is connected.")
        return 0
    if cmd == "status":
        for line in status(h):
            say(line)
        return 0
    if cmd == "forget":
        saved = load(h.data_dir)
        if saved:
            rc, said = h.run(["bluetoothctl", "remove", saved["mac"]])
            if rc != 0 and "not available" not in said:
                say(f"Could not remove {saved['name']} from Bluetooth ({said[:80]}): it is still remembered. Try again.")
                return 1
            path(h.data_dir).unlink(missing_ok=True)
            say(f"Forgot {saved['name']}.")
        return 0
    if cmd == "keep-awake" and rest[:1] in (["on"], ["off"]):
        say(keep_awake(h, rest[0] == "on"))
        return 0
    if cmd == "watch":
        lock = single_instance(h.data_dir)
        if lock is None:
            say("Another skywave-speaker watch is already running for this login.")
            return 0
        watch(h)
        return 0
    say("\n".join(line.strip() for line in __doc__.splitlines() if line.strip().startswith("skywave-speaker")))
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
