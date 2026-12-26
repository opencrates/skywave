"""`skywave-doctor`: one command that says whether this Pi is ready, and what to type when it isn't.

    skywave-doctor            check everything
    skywave-doctor --beep     also play a short tone through the default sound output
    skywave-doctor --json     the same answers for a program
    skywave-doctor --report      everything a person helping from far away needs, with addresses and names taken out
    skywave-doctor --alarm-test  ring the real alarm in 2 minutes to hear the whole path, then put your alarms back
    skywave-doctor --fix-sound   what the desktop session runs at login: speaker as default output, 30-60% volume

Every check ends in "ok" (nothing to do), "warn" (works, but look) or "fail" (something a kid will notice).
A warn or fail always carries the command that fixes it. Nothing here prints the ZIP code, the location or the
home's internet address, so the whole report can be pasted into an issue.

The checks talk to the machine through a `Host`, so the tests run them against a pretend one.
"""
# Mutation testing leaves these alive on purpose: timeouts and read sizes of calls that need a hung server to tell
# apart, the indent of --json, and spellings that only matter on a Pi (the real wpctl, vcgencmd and /proc files are
# read by deploy/test/run.sh and by skywave-doctor on the Pi itself).
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import wave
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import config, feeds

KIOSK_FLAG = "--autoplay-policy=no-user-gesture-required"
DEMO_POINT = (39.0997, -94.5786)           # downtown Kansas City: the same public point the demo day uses
ICON = {"ok": "ok  ", "warn": "WARN", "fail": "FAIL"}


@dataclass
class Check:
    name: str
    status: str            # "ok", "warn" or "fail"
    detail: str
    fix: str = ""


class Host:
    """What the checks read from the real machine."""

    def __init__(self, port: int | None = None, data_dir: Path | None = None):
        self.port = port or int(os.environ.get("SKYWAVE_PORT", "8080"))
        self.data_dir = Path(data_dir) if data_dir else config.DATA_DIR

    def run(self, cmd: list[str], timeout: float = 10) -> tuple[int, str]:
        env = dict(os.environ)
        env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")      # so wpctl finds the user's sound server
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
        except (OSError, subprocess.TimeoutExpired) as e:
            return 127, str(e)
        return p.returncode, (p.stdout + p.stderr).strip()

    def read(self, path: str) -> str | None:
        try:
            return Path(path).read_text()
        except OSError:
            return None

    def glob(self, pattern: str) -> list[str]:
        root, rel = Path("/"), pattern.lstrip("/")
        return sorted(str(p) for p in root.glob(rel))

    def get(self, url: str, timeout: float = 8) -> bytes | None:
        try:
            with urllib.request.urlopen(url, timeout=timeout) as r:
                return r.read(200_000)
        except (OSError, ValueError):
            return None

    def post(self, url: str, data, timeout: float = 8) -> bytes | None:
        try:
            req = urllib.request.Request(url, data=json.dumps(data).encode(), headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read(200_000)
        except (OSError, ValueError):
            return None

    def reachable(self, url: str, timeout: float = 8) -> bool:
        """True when the site answers at all. A "slow down" or "not found" still means the internet works, and a
        feed that limits how often it is asked (the launch list does) must not be asked for its whole answer."""
        try:
            with urllib.request.urlopen(url, timeout=timeout) as r:
                r.read(1)
            return True
        except urllib.error.HTTPError as e:
            return e.code < 500
        except (OSError, ValueError):
            return False

    def disk_free(self, path: Path) -> int:
        probe = path
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        return shutil.disk_usage(probe).free


# ---------- the checks ----------

def check_server(h: Host) -> tuple[Check, dict | None]:
    raw = h.get(f"http://127.0.0.1:{h.port}/api/status", timeout=3)
    try:
        status = json.loads(raw) if raw else None
    except ValueError:
        status = None
    if not isinstance(status, dict) or not status.get("ok"):
        return Check("server", "fail", "Command Center is not answering",
                     "sudo systemctl restart skywave; journalctl -u skywave -n 40"), None
    return Check("server", "ok", f"Command Center is running; missions {status.get('missions')}"), status


def check_setup(status: dict | None) -> Check:
    if status is None:
        return Check("setup", "warn", "unknown until the server runs")
    if status.get("configured"):
        return Check("setup", "ok", "a grown-up finished setup")           # not the time zone: it comes from the ZIP code
    return Check("setup", "warn", "setup is not finished: the screen is asking for a ZIP code",
                 "type the ZIP code on the touchscreen")


def check_kiosk(h: Host) -> Check:
    rc, out = h.run(["pgrep", "-af", "chromium"])
    lines = [l for l in out.splitlines() if "--kiosk" in l and "--type=" not in l] if rc == 0 else []
    if not lines:
        return Check("screen", "warn", "the kiosk browser is not running (normal over SSH before the first reboot)",
                     "sudo reboot")
    if not all(KIOSK_FLAG in l for l in lines):
        return Check("screen", "fail", "the kiosk browser is running without the sound flag, so the alarm would be silent",
                     "sudo reboot")
    return Check("screen", "ok", "the kiosk browser is running and can ring the alarm")


def check_display(h: Host) -> Check:
    found = []
    for status_file in h.glob("/sys/class/drm/card*-DSI-*/status"):
        if (h.read(status_file) or "").strip() == "connected":
            modes = (h.read(str(Path(status_file).with_name("modes"))) or "").split()
            found.append((Path(status_file).parent.name, modes[0] if modes else "?"))
    if not found:
        return Check("display", "warn", "no touchscreen on the display connector",
                     "power off and check the display ribbon and its latches (guide step 4)")
    name, mode = found[0]
    return Check("display", "ok", f"touchscreen connected ({name.split('-', 1)[1]}, {mode})")


def check_touch(h: Host) -> Check:
    text = h.read("/proc/bus/input/devices") or ""
    names = [m.group(1) for m in re.finditer(r'^N: Name="([^"]*)"', text, re.M)]
    touch = [n for n in names if re.search(r"touch|ft5|goodix", n, re.I)]
    if touch:
        return Check("touch", "ok", f"touch input found: {touch[0]}")
    return Check("touch", "warn", "no touch input device found",
                 "power off and check the display ribbon; touch uses the same cable")


def _sinks(text: str) -> list[tuple[bool, str, str]]:
    """(is default, id, name) for each line under Audio > Sinks in `wpctl status`."""
    sinks, inside, audio = [], False, False
    for line in text.splitlines():
        if re.match(r"^\S", line):                          # "Audio", "Video", "Settings": a top-level part
            audio, inside = line.strip() == "Audio", False
            continue
        if re.match(r"^\s*[├└]─ (Sinks|Sources|Filters|Streams|Devices|Clients):", line):
            inside = audio and "Sinks:" in line
            continue
        m = re.search(r"(\*)?\s*(\d+)\.\s+(.+?)(?:\s+\[vol:.*)?$", line)
        if inside and m:
            sinks.append((bool(m.group(1)), m.group(2), m.group(3).strip()))
    return sinks


def find_speaker(h: Host, sinks: list, mac: str | None = None) -> tuple | None:
    """The speaker among the sound outputs: a USB one or a Bluetooth one. Many show only the product's name
    ("Pebbles Analog Stereo", "Kids Speaker"), so an output that is not the built-in HDMI is asked what it is: a USB
    one is named alsa_output.usb-... underneath and a Bluetooth one bluez_output.... A speaker with "usb" in its name
    is taken at its word. When a Bluetooth speaker was paired (`mac`), its output is the one that counts: a USB headset
    plugged in beside it must not take the alarm."""
    if mac:
        for sink in sinks:
            if not re.search(r"hdmi|built-in", sink[2], re.I):
                rc, out = h.run(["wpctl", "inspect", sink[1]])
                if rc == 0 and f"BLUEZ_OUTPUT.{mac.upper().replace(':', '_')}" in out.upper():
                    return sink
    for sink in sinks:
        if re.search(r"usb", sink[2], re.I):
            return sink
    for sink in sinks:
        if re.search(r"hdmi|built-in", sink[2], re.I):
            continue
        rc, out = h.run(["wpctl", "inspect", sink[1]])
        if rc == 0 and re.search(r'alsa_output\.usb-|device\.bus = "usb"|bluez_output\.|device\.api = "bluez5"', out):
            return sink
    return None


def saved_speaker(data_dir: Path) -> dict | None:
    """The Bluetooth speaker paired with `skywave-speaker pair`, if any (see speaker.py)."""
    try:
        got = json.loads((Path(data_dir) / "speaker.json").read_text())
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) and isinstance(got.get("mac"), str) and isinstance(got.get("name"), str) else None


def check_bluetooth(h: Host, saved: dict) -> Check:
    rc, out = h.run(["bluetoothctl", "info", saved["mac"]])
    if rc == 0 and re.search(r"^\s*Connected:\s*yes", out, re.M | re.I):
        return Check("bluetooth", "ok", f"{saved['name']} is connected")
    return Check("bluetooth", "warn", f"{saved['name']} is not connected: is it switched on and close by?", "skywave-speaker connect")


def check_sound(h: Host) -> Check:
    rc, out = h.run(["wpctl", "status"])
    if rc != 0:
        return Check("sound", "warn", "the sound server did not answer (normal over SSH before the first reboot)",
                     "sudo reboot")
    sinks = _sinks(out)
    if not sinks:
        return Check("sound", "warn", "could not read the list of sound outputs", "wpctl status")
    paired = saved_speaker(h.data_dir)
    usb = find_speaker(h, sinks, paired["mac"] if paired else None)
    default = next((s for s in sinks if s[0]), None)
    if usb is None:
        return Check("sound", "warn", "no speaker seen: the alarm would play from the wrong place or not at all",
                     "plug in the USB speaker, or pair a Bluetooth one with skywave-speaker pair, then run skywave-doctor again")
    if default is None or default[1] != usb[1]:
        return Check("sound", "warn", f"the default sound output is not the speaker ({default[2] if default else 'none'})",
                     f"wpctl set-default {usb[1]}")
    rc, vol = h.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
    m = re.search(r"Volume:\s*([\d.]+)", vol)
    level = float(m.group(1)) if rc == 0 and m else None
    if "MUTED" in vol:
        return Check("sound", "fail", "the speaker is muted", "wpctl set-mute @DEFAULT_AUDIO_SINK@ 0")
    if level is not None and level < 0.2:
        return Check("sound", "warn", f"the speaker volume is very low ({round(level * 100)}%)",
                     "wpctl set-volume @DEFAULT_AUDIO_SINK@ 0.6")
    shown = f", volume {round(level * 100)}%" if level is not None else ""
    return Check("sound", "ok", f"the speaker is the default output{shown}")


def check_clock(h: Host) -> Check:
    rc, out = h.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"])
    if rc == 0 and out.strip() == "yes":
        return Check("clock", "ok", "the clock is set from the internet")
    return Check("clock", "warn", "the clock is not synchronised yet: the alarm would ring at the wrong time",
                 "check the Wi-Fi, then: sudo timedatectl set-ntp true")


def check_feeds(h: Host) -> Check:
    bad = []
    for name, (url, _) in feeds.SOURCES.items():
        if name == "nws_point":
            url = url.format(lat=DEMO_POINT[0], lon=DEMO_POINT[1])
        if not h.reachable(url):
            bad.append(name)
    if not bad:
        return Check("internet", "ok", f"all {len(feeds.SOURCES)} sky and weather feeds answer")
    return Check("internet", "warn", "these feeds did not answer: " + ", ".join(bad),
                 "check the Wi-Fi; the screen still works from what it saved")


def check_wifi(h: Host) -> Check:
    """Can a grown-up change the Wi-Fi from the touchscreen (grown-ups screen, "Wi-Fi")? Not needed at home."""
    from . import wifi              # wifi.py uses this module's Host, so it is imported only when asked
    can = wifi.allowed(h)
    if can is None:
        return Check("wifi setup", "warn", "couldn't ask NetworkManager about changing Wi-Fi (an older Raspberry Pi OS has none; or it was busy)",
                     "run skywave-doctor again; if it stays, Wi-Fi can only be changed over SSH on this Pi")
    if not can:
        return Check("wifi setup", "warn", "this login isn't allowed to change Wi-Fi, so the touchscreen's Wi-Fi setup won't work away from home",
                     "run the installer again (sudo bash install.sh from the release bundle; skywave-update does it for a newer build): "
                     "it adds the polkit rule in /etc/polkit-1/rules.d")
    return Check("wifi setup", "ok", "the touchscreen can join another Wi-Fi network (grown-ups, Wi-Fi)")


def check_power(h: Host) -> Check:
    rc, out = h.run(["vcgencmd", "get_throttled"])
    m = re.search(r"0x([0-9a-fA-F]+)", out)
    if rc != 0 or not m:
        return Check("power", "warn", "could not read the power status (not a Raspberry Pi?)")
    bits = int(m.group(1), 16)
    if bits & 0x1:
        return Check("power", "fail", "the power supply is too weak right now", "use the official 27 W supply")
    if bits & 0x10000:
        return Check("power", "warn", "the power supply dipped since boot", "use the official 27 W supply")
    return Check("power", "ok", "power is steady")


def check_heat(h: Host) -> Check:
    rc, out = h.run(["vcgencmd", "measure_temp"])
    m = re.search(r"temp=([\d.]+)", out)
    if rc != 0 or not m:
        return Check("heat", "warn", "could not read the temperature")
    t = float(m.group(1))
    if t >= 80:
        return Check("heat", "fail", f"{t:.0f} C: too hot", "check the cooler's fan cable and pins (guide step 2)")
    return Check("heat", "ok", f"{t:.0f} C")


def check_room(h: Host) -> Check:
    free = h.disk_free(h.data_dir) / 2**30
    mem = re.search(r"MemAvailable:\s+(\d+) kB", h.read("/proc/meminfo") or "")
    mem_mb = int(mem.group(1)) // 1024 if mem else None
    if free < 1:
        return Check("room", "fail", f"only {free:.1f} GB free on the memory card", "sudo apt clean")
    if mem_mb is not None and mem_mb < 300:
        return Check("room", "warn", f"only {mem_mb} MB of memory free")
    shown = f", {mem_mb} MB memory free" if mem_mb is not None else ""
    return Check("room", "ok", f"{free:.0f} GB free on the memory card{shown}")


def run_all(h: Host | None = None) -> list[Check]:
    h = h or Host()
    server, status = check_server(h)
    saved = saved_speaker(h.data_dir)
    return [server, check_setup(status), check_kiosk(h), check_display(h), check_touch(h), check_sound(h),
            *([check_bluetooth(h, saved)] if saved else []),
            check_clock(h), check_feeds(h), check_wifi(h), check_power(h), check_heat(h), check_room(h)]


# ---------- a tone, to hear the speaker ----------

def tone(path: Path, hz: int = 660, seconds: float = 0.6, rate: int = 22050) -> None:
    """A soft two-note chime as a mono 16-bit WAV."""
    frames = bytearray()
    for i in range(int(rate * seconds)):
        t = i / rate
        env = math.exp(-4 * t)
        v = env * (math.sin(2 * math.pi * hz * t) + .5 * math.sin(2 * math.pi * hz * 1.5 * t)) / 1.5
        frames += struct.pack("<h", int(v * 0.5 * 32767))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))


def beep(h: Host) -> Check:
    sound = check_sound(h)                  # PipeWire plays into a "Dummy Output" happily: don't ask if it was heard
    with tempfile.TemporaryDirectory() as d:
        wav = Path(d) / "chime.wav"
        tone(wav)
        rc, out = h.run(["pw-play", str(wav)])
    if rc == 0 and sound.status != "ok":
        return Check("beep", "warn", "played a chime, but " + sound.detail, sound.fix)
    if rc == 0:
        return Check("beep", "ok", "played a chime: did you hear it?")
    return Check("beep", "fail", "could not play a sound: " + out[:120], "run skywave-doctor and read the sound line")


# ---------- a report to paste when something is wrong ----------

REPORT_COMMANDS = [          # (title, command): what a person helping from far away needs to know about this Pi
    ("Pi", ["cat", "/proc/device-tree/model"]), ("Kernel", ["uname", "-r"]),
    ("OS", ["sh", "-c", ". /etc/os-release && echo $PRETTY_NAME"]),
    # wpctl has no --version: WirePlumber, PipeWire and the window manager say their own
    ("Versions", ["sh", "-c", "chromium --version; wireplumber --version | tail -1; pipewire --version | tail -1; "
                              "labwc --version; bluetoothctl --version; python3 --version; cat /opt/skywave/current/VERSION"]),
    ("Sound outputs", ["wpctl", "status"]), ("Radios", ["rfkill", "list"]),
    ("Bluetooth controller", ["bluetoothctl", "show"]),
    ("Clock", ["timedatectl", "show", "-p", "NTPSynchronized", "-p", "NTPService", "-p", "TimeUSec"]),
    ("Power flags", ["vcgencmd", "get_throttled"]), ("Temperature", ["vcgencmd", "measure_temp"]),
    ("Memory", ["free", "-m"]), ("Disk", ["df", "-h", "/"]),
    ("Services", ["sh", "-c", "systemctl is-active skywave bluetooth; systemctl --user is-active wireplumber pipewire"]),
    ("Auto-login", ["sh", "-c", "grep -h -E '^(autologin|user-session)' /etc/lightdm/lightdm.conf /etc/lightdm/lightdm.conf.d/*.conf"]),
    ("Server log", ["journalctl", "-u", "skywave", "-n", "25", "--no-pager"]),
]


def redact(text: str, home: str | None = None) -> str:
    """Take out what must not be pasted into a message: addresses of the network and of Bluetooth devices, and the
    login's name. (The report never asks for the Wi-Fi's name or password, the ZIP code or the place.)"""
    text = re.sub(r"\b(?:[0-9A-Fa-f]{2}[:_]){5}[0-9A-Fa-f]{2}\b", "XX:XX:XX:XX:XX:XX", text)
    text = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "N.N.N.N", text)
    text = re.sub(r"\b(?:[0-9a-fA-F]{1,4}:){2,7}[0-9a-fA-F]{1,4}\b", "XXXX::XXXX", text)
    text = re.sub(r"/home/[^/\s]+", "/home/USER", text)
    text = re.sub(r"(autologin-user=)\S+", r"\1USER", text)
    if home:
        text = text.replace(home, "/home/USER")
    return text


def support_report(h: Host) -> str:
    parts = ["Skywave support report (no ZIP code, place, Wi-Fi name or password, or network address in it)", "",
             "== skywave-doctor ==", report(run_all(h))]
    for title, cmd in REPORT_COMMANDS:
        rc, out = h.run(cmd, timeout=20)
        parts += ["", f"== {title} ==", out[-2500:] if out else f"(no answer: {cmd[0]} exit {rc})"]
    log = h.read(str(h.data_dir / "session.log")) or ""
    parts += ["", "== Session log (last lines) ==", "\n".join(log.splitlines()[-30:]) or "(empty)"]
    return redact("\n".join(parts), str(Path.home()))


# ---------- the real alarm, through the real browser and speaker ----------

def alarm_test(h: Host, say, minutes: int = 2, sleep=None) -> int:
    """Set the alarm to ring in about two minutes, so the whole path (the page's own sound, Chromium, PipeWire, the
    speaker) can be heard, then put the family's alarms back exactly as they were. Needs setup to be finished."""
    sleep = sleep or time.sleep
    base = f"http://127.0.0.1:{h.port}"
    try:
        status = json.loads(h.get(base + "/api/status") or "")
        original = json.loads(h.get(base + "/api/settings") or "")["alarms"]
    except (ValueError, KeyError, TypeError):
        say("Command Center is not answering: run skywave-doctor.")
        return 1
    if not status.get("configured"):
        say("Finish setup on the touchscreen first (the ZIP code and PIN).")
        return 1
    now = datetime.fromisoformat(status["now"]).astimezone(ZoneInfo(status["timezone"]))
    ring = (now + timedelta(minutes=minutes)).replace(second=0, microsecond=0)
    test = [{"id": 1, "enabled": True, "time": ring.strftime("%H:%M"), "glow_minutes": 0, "sound": "chimes",
             "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]}]
    try:
        if h.post(base + "/api/alarm/settings", {"alarms": test, "test": True}) is None:    # never counts as the kid's
            say("Could not set the test alarm.")
            return 1
        say(f"The alarm will ring at {ring.strftime('%H:%M')}, in about {max(1, round((ring - now).total_seconds() / 60))} minutes, "
            "from the speaker. Listen, then tap Silence on the screen. Your own alarms are put back afterwards "
            "(press Ctrl+C to put them back at once).")
        for _ in range(int((ring - now).total_seconds() // 15) + 8):                   # until a little after it has rung
            sleep(15)
    except KeyboardInterrupt:
        say("Stopped.")
    finally:
        back = h.post(base + "/api/alarm/settings", {"alarms": original, "test": False})
        say("Your alarms are back as they were." if back is not None else
            "COULD NOT PUT YOUR ALARMS BACK: set them again on the alarm screen.")
    return 0


# ---------- the one thing that is fixed for you, at every start ----------

NO_SPEAKER, WONT_TAKE = "no speaker found", "the sound server would not take the speaker settings"
SAFE_VOLUME = (0.3, 0.6)       # the kit's note: one Pi rebooted when the speaker was loud, so never past 60%


def fix_sound(h: Host, tries: int = 30, sleep=time.sleep) -> list[str]:
    """Make the speaker (USB or Bluetooth) the default output, unmuted, at a volume between 30% and 60%.

    The desktop session runs this at login. The sound server starts a moment after the desktop, so it waits, and it
    tries the whole thing again if the sound server refuses a change. Returns what it did, for the log (empty when
    everything was already right)."""
    found = False
    for attempt in range(max(tries, 1)):
        rc, out = h.run(["wpctl", "status"])
        sinks = _sinks(out) if rc == 0 else []
        paired = saved_speaker(h.data_dir)
        usb = find_speaker(h, sinks, paired["mac"] if paired else None)
        if usb:
            found = True
            default = next((s for s in sinks if s[0]), None)
            done, ok = [], True
            if default is None or default[1] != usb[1]:
                ok = h.run(["wpctl", "set-default", usb[1]])[0] == 0 and ok
                done.append(f"made {usb[2]} the default output")
            rc, vol = h.run(["wpctl", "get-volume", usb[1]])
            m = re.search(r"Volume:\s*([\d.]+)", vol)
            if "MUTED" in vol:
                ok = h.run(["wpctl", "set-mute", usb[1], "0"])[0] == 0 and ok
                done.append("unmuted the speaker")
            level = float(m.group(1)) if rc == 0 and m else None
            want = 0.5 if level is None else min(max(level, SAFE_VOLUME[0]), SAFE_VOLUME[1])
            if want != level:
                ok = h.run(["wpctl", "set-volume", usb[1], f"{want:.2f}"])[0] == 0 and ok
                done.append(f"set the volume to {round(want * 100)}%")
            if ok:                                              # read it back: a login policy can put HDMI back
                rc, out = h.run(["wpctl", "status"])
                now = next((s for s in (_sinks(out) if rc == 0 else []) if s[0]), None)
                if now is not None and now[1] == usb[1]:
                    return done
        if attempt + 1 < tries:
            sleep(2)
    return [NO_SPEAKER if not found else WONT_TAKE]


def report(checks: list[Check]) -> str:
    lines = []
    for c in checks:
        lines.append(f"{ICON[c.status]}  {c.name:9} {c.detail}")
        if c.fix and c.status != "ok":
            lines.append(f"            fix: {c.fix}")
    bad = sum(c.status == "fail" for c in checks)
    warn = sum(c.status == "warn" for c in checks)
    lines.append("")
    lines.append("All good." if not bad and not warn else f"{bad} to fix, {warn} to look at.")
    return "\n".join(lines)


def main(argv: list[str], host: Host | None = None, out=sys.stdout) -> int:
    host = host or Host()
    if "--report" in argv:
        print(support_report(host), file=out)
        return 0
    if "--alarm-test" in argv:
        return alarm_test(host, lambda line: print(line, file=out))
    if "--fix-sound" in argv:
        said = fix_sound(host)
        for line in said:
            print("sound:", line, file=out)
        return 1 if said and said[0] in (NO_SPEAKER, WONT_TAKE) else 0
    checks = run_all(host)
    if "--beep" in argv:
        checks.append(beep(host))
    if "--json" in argv:
        print(json.dumps([asdict(c) for c in checks], indent=2), file=out)
    else:
        print(report(checks), file=out)
    return 1 if any(c.status == "fail" for c in checks) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
