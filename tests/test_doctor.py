"""skywave-doctor: each check, with a pretend Pi that is healthy or broken in exactly one way."""
import io
import json
import re
import wave
from pathlib import Path

import pytest

from skywave_center import doctor, feeds

WPCTL_USB_DEFAULT = """PipeWire 'pipewire-0' [1.4.2, pi@skywave, cookie:12345]
 └─ Clients:
        33. WirePlumber                         [1.4.2, pi@skywave, pid:812]

Audio
 ├─ Devices:
 │      47. Built-in Audio                      [alsa]
 │      52. USB PnP Sound Device                [alsa]
 │
 ├─ Sinks:
 │      48. Built-in Audio Digital Stereo (HDMI) [vol: 0.40]
 │  *   53. USB PnP Sound Device Analog Stereo   [vol: 0.60]
 │
 ├─ Sources:
 │  *   54. USB PnP Sound Device Mono            [vol: 1.00]
 │
 ├─ Filters:
 │
 └─ Streams:

Video
 ├─ Devices:
"""
WPCTL_HDMI_DEFAULT = WPCTL_USB_DEFAULT.replace("│  *   53.", "│      53.").replace("│      48.", "│  *   48.")
WPCTL_NO_USB = """Audio
 ├─ Sinks:
 │  *   48. Built-in Audio Digital Stereo (HDMI) [vol: 0.40]
 │
 ├─ Sources:
"""
GOOD_PS = "812 /usr/lib/chromium/chromium --kiosk --autoplay-policy=no-user-gesture-required http://localhost:8080/\n" \
          "830 /usr/lib/chromium/chromium --type=renderer --lang=en-US"
INPUT = 'I: Bus=0003\nN: Name="10-0038 generic ft5x06 (79)"\nH: Handlers=mouse2 event4\n\nN: Name="Logitech Mouse"\n'
PERMISSIONS = "\n".join(f"org.freedesktop.NetworkManager.{p}:yes" for p in ("network-control", "settings.modify.system", "wifi.scan")) + "\n"
STATUS = {"ok": True, "missions": [1], "configured": True, "timezone": "America/Chicago"}


class Pi(doctor.Host):
    """A pretend Pi. `broken` names what to break."""

    def __init__(self, **broken):
        self.port, self.data_dir = 8080, Path("/nonexistent-skywave-data")
        self.b, self.cmds = broken, []

    def run(self, cmd, timeout=10):
        self.cmds.append(cmd)
        name = cmd[0]
        assert cmd in ([ "pgrep", "-af", "chromium"], ["wpctl", "status"], ["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"],
                       ["timedatectl", "show", "-p", "NTPSynchronized", "--value"], ["vcgencmd", "get_throttled"],
                       ["vcgencmd", "measure_temp"], ["nmcli", "-t", "general", "permissions"]) or name == "pw-play", cmd
        if name == "pgrep":
            return self.b.get("pgrep", (0, GOOD_PS))
        if name == "wpctl" and cmd[1] == "status":
            return self.b.get("wpctl", (0, WPCTL_USB_DEFAULT))
        if name == "wpctl" and cmd[1] == "get-volume":
            return self.b.get("volume", (0, "Volume: 0.60"))
        if name == "timedatectl":
            return self.b.get("clock", (0, "yes"))
        if name == "vcgencmd" and cmd[1] == "get_throttled":
            return self.b.get("throttled", (0, "throttled=0x0"))
        if name == "vcgencmd":
            return self.b.get("temp", (0, "temp=52.1'C"))
        if name == "pw-play":
            return self.b.get("pw-play", (0, ""))
        if name == "nmcli":
            return self.b.get("nmcli", (0, PERMISSIONS))
        raise AssertionError(cmd)

    def read(self, path):
        if path == "/proc/bus/input/devices":
            return self.b.get("input", INPUT)
        if path == "/proc/meminfo":
            return self.b.get("meminfo", "MemTotal: 3900000 kB\nMemAvailable: 2500000 kB\n")
        if path.endswith("/status"):
            return "connected\n"
        if path.endswith("/modes"):
            return "720x1280\n"
        return None

    def glob(self, pattern):
        return [] if self.b.get("no_display") else ["/sys/class/drm/card1-DSI-2/status"]

    def get(self, url, timeout=8):
        return self.b.get("status", json.dumps(STATUS).encode()) if url.endswith("/api/status") else None

    def reachable(self, url, timeout=8):
        return not any(d in url for d in self.b.get("down", ()))

    def disk_free(self, path):
        return self.b.get("disk", 20 * 2**30)


def by_name(h):
    return {c.name: c for c in doctor.run_all(h)}


def test_a_healthy_pi_is_all_ok():
    got = by_name(Pi())
    assert {c.status for c in got.values()} == {"ok"}
    assert list(got) == ["server", "setup", "screen", "display", "touch", "sound", "clock", "internet", "wifi setup", "power", "heat", "room"]
    assert "connected (DSI-2, 720x1280)" in got["display"].detail and "volume 60%" in got["sound"].detail
    assert "ft5x06" in got["touch"].detail


def test_server_down_fails_with_the_command_to_look_at_it():
    for bad in (None, b"not json", b'{"ok": false}', b"[1]"):
        got = by_name(Pi(status=bad))
        assert got["server"].status == "fail" and "journalctl -u skywave" in got["server"].fix
        assert got["setup"].status == "warn"


def test_setup_not_finished_is_a_warning():
    got = by_name(Pi(status=json.dumps({**STATUS, "configured": False}).encode()))
    assert got["setup"].status == "warn" and "ZIP" in got["setup"].detail


def test_kiosk_without_the_sound_flag_fails():
    ps = "812 /usr/lib/chromium/chromium --kiosk http://localhost:8080/"
    assert by_name(Pi(pgrep=(0, ps)))["screen"].status == "fail"


def test_kiosk_not_running_is_a_warning_and_helpers_are_not_the_browser():
    helpers_only = "830 /usr/lib/chromium/chromium --type=renderer --lang=en-US"
    assert by_name(Pi(pgrep=(1, "")))["screen"].status == "warn"
    assert by_name(Pi(pgrep=(0, helpers_only)))["screen"].status == "warn"


def test_no_touchscreen_on_the_connector_is_a_warning():
    got = by_name(Pi(no_display=True))["display"]
    assert got.status == "warn" and "ribbon" in got.fix


def test_no_touch_device_is_a_warning():
    assert by_name(Pi(input='N: Name="Logitech Mouse"\n'))["touch"].status == "warn"
    assert by_name(Pi(input=None))["touch"].status == "warn"


def test_default_sound_output_on_hdmi_tells_you_which_command_picks_the_speaker():
    got = by_name(Pi(wpctl=(0, WPCTL_HDMI_DEFAULT)))["sound"]
    assert got.status == "warn" and got.fix == "wpctl set-default 53" and "HDMI" in got.detail


def test_no_usb_speaker_is_a_warning():
    assert by_name(Pi(wpctl=(0, WPCTL_NO_USB)))["sound"].status == "warn"


def test_sound_server_missing_or_unreadable_is_a_warning():
    assert by_name(Pi(wpctl=(127, "no such file")))["sound"].status == "warn"
    assert by_name(Pi(wpctl=(0, "something new")))["sound"].status == "warn"


def test_muted_speaker_fails_and_a_whisper_warns():
    assert by_name(Pi(volume=(0, "Volume: 0.60 [MUTED]")))["sound"].status == "fail"
    quiet = by_name(Pi(volume=(0, "Volume: 0.10")))["sound"]
    assert quiet.status == "warn" and "set-volume" in quiet.fix
    assert by_name(Pi(volume=(0, "Volume: 0.20")))["sound"].status == "ok"


def test_clock_not_synced_is_a_warning():
    assert by_name(Pi(clock=(0, "no")))["clock"].status == "warn"
    assert by_name(Pi(clock=(127, "")))["clock"].status == "warn"


def test_each_down_feed_is_named():
    got = by_name(Pi(down=("celestrak", "weather.gov")))["internet"]
    assert got.status == "warn" and "iss_tle" in got.detail and "nws_point" in got.detail and "apod" not in got.detail


def test_feed_check_asks_for_a_public_demo_point_not_the_familys_location():
    asked = []
    h = Pi()
    h.reachable = lambda url, timeout=8: asked.append(url) or True
    doctor.check_feeds(h)
    assert "https://api.weather.gov/points/39.10,-94.58" in asked and len(asked) == len(feeds.SOURCES)


def test_power_dips_and_undervoltage():
    assert by_name(Pi(throttled=(0, "throttled=0x1")))["power"].status == "fail"
    assert by_name(Pi(throttled=(0, "throttled=0x50005")))["power"].status == "fail"
    assert by_name(Pi(throttled=(0, "throttled=0x50000")))["power"].status == "warn"
    assert by_name(Pi(throttled=(0, "throttled=0x20000")))["power"].status == "ok"      # throttling bits we don't judge
    assert by_name(Pi(throttled=(127, "")))["power"].status == "warn"


def test_heat():
    assert by_name(Pi(temp=(0, "temp=80.0'C")))["heat"].status == "fail"
    assert by_name(Pi(temp=(0, "temp=79.9'C")))["heat"].status == "ok"
    assert by_name(Pi(temp=(1, "")))["heat"].status == "warn"


def test_room_on_the_card_and_in_memory():
    assert by_name(Pi(disk=2**29))["room"].status == "fail"
    assert by_name(Pi(meminfo="MemAvailable: 200000 kB\n"))["room"].status == "warn"
    ok = by_name(Pi(meminfo="nothing useful\n"))["room"]
    assert ok.status == "ok" and "memory free" not in ok.detail


def test_report_lists_fixes_only_for_problems_and_counts_them():
    text = doctor.report(doctor.run_all(Pi(clock=(0, "no"), temp=(0, "temp=90.0'C"))))
    assert "WARN  clock" in text and "FAIL  heat" in text and "fix: check the Wi-Fi, then: sudo timedatectl set-ntp true" in text
    assert text.count("fix:") == 2 and text.endswith("1 to fix, 1 to look at.")
    assert doctor.report(doctor.run_all(Pi())).endswith("All good.") and "fix:" not in doctor.report(doctor.run_all(Pi()))


def test_the_reports_version_line_only_asks_programs_that_can_answer():
    versions = next(cmd for name, cmd in doctor.REPORT_COMMANDS if name == "Versions")[-1]
    assert "wpctl --version" not in versions                      # a real Pi: "Error: Unknown option --version"
    assert "wireplumber --version" in versions and "pipewire --version" in versions


def test_the_report_never_names_a_zip_a_place_or_an_address():
    text = doctor.report(doctor.run_all(Pi()))
    assert not any(ch.isdigit() for ch in "".join(w for w in text.split() if w.startswith("zip")))
    assert "zip" not in text.lower().replace("zip code", "")


def test_main_exit_codes_and_json():
    out = io.StringIO()
    assert doctor.main([], Pi(), out) == 0
    assert doctor.main([], Pi(temp=(0, "temp=95'C")), io.StringIO()) == 1
    out = io.StringIO()
    doctor.main(["--json"], Pi(), out)
    assert json.loads(out.getvalue())[0]["name"] == "server"


def test_beep_plays_a_wav_and_reports_failure():
    h = Pi()
    out = io.StringIO()
    doctor.main(["--beep"], h, out)
    played = [c for c in h.cmds if c[0] == "pw-play"]
    assert len(played) == 1 and played[0][1].endswith("chime.wav") and "did you hear it" in out.getvalue()
    assert doctor.main(["--beep"], Pi(**{"pw-play": (1, "no sink")}), io.StringIO()) == 1


def test_the_tone_is_a_short_quiet_mono_wav(tmp_path):
    f = tmp_path / "t.wav"
    doctor.tone(f)
    with wave.open(str(f)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 22050)
        assert 0.5 < w.getnframes() / w.getframerate() < 0.7
        samples = memoryview(w.readframes(w.getnframes())).cast("h")
    assert 0 < max(abs(s) for s in samples) <= 0.5 * 32767 + 1


def test_the_real_host_runs_commands_and_survives_missing_ones(tmp_path):
    h = doctor.Host(port=1, data_dir=tmp_path / "not" / "there")
    assert h.run(["echo", "hi"]) == (0, "hi")
    assert h.run(["no-such-command-xyz"])[0] == 127
    assert h.read("/no/such/file") is None and h.read(__file__)
    (tmp_path / "a1").write_text("")
    (tmp_path / "a2").write_text("")
    assert h.glob(str(tmp_path / "a*")) == [str(tmp_path / "a1"), str(tmp_path / "a2")] and h.glob(str(tmp_path / "z*")) == []
    assert h.get("http://127.0.0.1:1/") is None and h.get("not a url") is None
    assert h.reachable("http://127.0.0.1:1/") is False and h.reachable("not a url") is False
    assert h.disk_free(tmp_path / "not" / "there") > 0


# ---- the login-time fix for the speaker ----

class Sound(Pi):
    """A pretend sound server that remembers what it was told, and only has a speaker after `appears_after` looks."""

    def __init__(self, status=WPCTL_USB_DEFAULT, volume="Volume: 0.60", appears_after=0, sticks=True):
        super().__init__()
        self.status, self.volume, self.looks, self.after, self.sticks = status, volume, 0, appears_after, sticks

    def _redo_default(self, sink_id):
        lines = []
        for line in self.status.splitlines():
            line = line.replace("│  *   ", "│      ")
            if re.search(rf"│\s+{sink_id}\. ", line):
                line = line.replace("│      ", "│  *   ", 1)
            lines.append(line)
        self.status = "\n".join(lines) + "\n"

    def run(self, cmd, timeout=10):
        self.cmds.append(cmd)
        if cmd[:2] == ["wpctl", "status"]:
            self.looks += 1
            return (0, self.status) if self.looks > self.after else (0, WPCTL_NO_USB)
        if cmd[:2] == ["wpctl", "get-volume"]:
            return 0, self.volume
        if cmd[:2] == ["wpctl", "set-default"] and self.sticks:
            self._redo_default(cmd[2])
        return 0, ""

    def told(self):
        return [c[1:] for c in self.cmds if c[1] in ("set-default", "set-mute", "set-volume")]


def test_fix_sound_changes_nothing_when_all_is_right():
    h = Sound()
    assert doctor.fix_sound(h, sleep=lambda s: None) == [] and h.told() == []


def test_fix_sound_makes_the_speaker_the_default_unmutes_and_sets_a_volume():
    h = Sound(status=WPCTL_HDMI_DEFAULT, volume="Volume: 0.10 [MUTED]")
    done = doctor.fix_sound(h, sleep=lambda s: None)
    assert h.told() == [["set-default", "53"], ["set-mute", "53", "0"], ["set-volume", "53", "0.30"]]
    assert done[0].startswith("made USB PnP Sound Device") and done[1:] == ["unmuted the speaker", "set the volume to 30%"]


@pytest.mark.parametrize("level,want", [("0.29", "0.30"), ("0.30", None), ("0.60", None), ("0.61", "0.60"), ("1.00", "0.60")])
def test_fix_sound_keeps_the_volume_between_30_and_60_percent(level, want):
    h = Sound(volume=f"Volume: {level}")
    doctor.fix_sound(h, sleep=lambda s: None)
    assert h.told() == ([["set-volume", "53", want]] if want else [])


def test_fix_sound_guesses_a_moderate_volume_when_it_cannot_read_one():
    h = Sound(volume="???")
    doctor.fix_sound(h, sleep=lambda s: None)
    assert h.told() == [["set-volume", "53", "0.50"]]


def test_fix_sound_waits_for_the_sound_server_then_gives_up():
    naps = []
    h = Sound(appears_after=3)
    assert doctor.fix_sound(h, tries=10, sleep=naps.append) == [] and naps == [2, 2, 2] and h.looks == 5     # 4 to find it, 1 to read back
    h = Sound(appears_after=99)
    assert doctor.fix_sound(h, tries=3, sleep=naps.append) == ["no speaker found"] and h.looks == 3
    assert h.told() == []


def test_the_fix_sound_flag_runs_only_the_fix(monkeypatch):
    h, out = Sound(status=WPCTL_HDMI_DEFAULT), io.StringIO()
    monkeypatch.setattr(doctor.time, "sleep", lambda s: None)
    assert doctor.main(["--fix-sound"], h, out) == 0
    assert "sound: made USB PnP Sound Device" in out.getvalue() and "ok  " not in out.getvalue()


def test_reachable_counts_any_answer_below_500_as_the_internet_working():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Answers(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(int(self.path[1:]))
            self.end_headers()
            self.wfile.write(b"x")
        def log_message(self, *a):
            pass

    s = HTTPServer(("127.0.0.1", 0), Answers)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        h = doctor.Host(port=1)
        base = f"http://127.0.0.1:{s.server_address[1]}"
        assert [h.reachable(f"{base}/{code}") for code in (200, 404, 429, 500, 503)] == [True, True, True, False, False]
    finally:
        s.shutdown()
        s.server_close()


# ---- the words a grown-up reads: each state of each check says exactly this ----

def check(h, name):
    c = by_name(h)[name]
    return c.status, c.detail, c.fix


WORDS = [   # (what is broken, which check, status, what it says, the fix it offers)
    ({}, "server", "ok", "Command Center is running; missions [1]", ""),
    ({"status": None}, "server", "fail", "Command Center is not answering", "sudo systemctl restart skywave; journalctl -u skywave -n 40"),
    ({}, "setup", "ok", "a grown-up finished setup", ""),
    ({"status": json.dumps({**STATUS, "configured": False}).encode()}, "setup", "warn",
     "setup is not finished: the screen is asking for a ZIP code", "type the ZIP code on the touchscreen"),
    ({"status": None}, "setup", "warn", "unknown until the server runs", ""),
    ({}, "screen", "ok", "the kiosk browser is running and can ring the alarm", ""),
    ({"pgrep": (1, "")}, "screen", "warn", "the kiosk browser is not running (normal over SSH before the first reboot)", "sudo reboot"),
    ({"pgrep": (0, "812 chromium --kiosk http://x/")}, "screen", "fail",
     "the kiosk browser is running without the sound flag, so the alarm would be silent", "sudo reboot"),
    ({}, "display", "ok", "touchscreen connected (DSI-2, 720x1280)", ""),
    ({"no_display": True}, "display", "warn", "no touchscreen on the display connector",
     "power off and check the display ribbon and its latches (guide step 4)"),
    ({}, "touch", "ok", "touch input found: 10-0038 generic ft5x06 (79)", ""),
    ({"input": ""}, "touch", "warn", "no touch input device found", "power off and check the display ribbon; touch uses the same cable"),
    ({}, "sound", "ok", "the speaker is the default output, volume 60%", ""),
    ({"wpctl": (127, "x")}, "sound", "warn", "the sound server did not answer (normal over SSH before the first reboot)", "sudo reboot"),
    ({"wpctl": (0, "x")}, "sound", "warn", "could not read the list of sound outputs", "wpctl status"),
    ({"wpctl": (0, WPCTL_NO_USB)}, "sound", "warn", "no speaker seen: the alarm would play from the wrong place or not at all",
     "plug in the USB speaker, or pair a Bluetooth one with skywave-speaker pair, then run skywave-doctor again"),
    ({"wpctl": (0, WPCTL_HDMI_DEFAULT)}, "sound", "warn",
     "the default sound output is not the speaker (Built-in Audio Digital Stereo (HDMI))", "wpctl set-default 53"),
    ({"volume": (0, "Volume: 0.50 [MUTED]")}, "sound", "fail", "the speaker is muted", "wpctl set-mute @DEFAULT_AUDIO_SINK@ 0"),
    ({"volume": (0, "Volume: 0.15")}, "sound", "warn", "the speaker volume is very low (15%)", "wpctl set-volume @DEFAULT_AUDIO_SINK@ 0.6"),
    ({"volume": (1, "")}, "sound", "ok", "the speaker is the default output", ""),
    ({}, "clock", "ok", "the clock is set from the internet", ""),
    ({"clock": (0, "no")}, "clock", "warn", "the clock is not synchronised yet: the alarm would ring at the wrong time",
     "check the Wi-Fi, then: sudo timedatectl set-ntp true"),
    ({}, "internet", "ok", "all 5 sky and weather feeds answer", ""),
    ({"down": ("celestrak",)}, "internet", "warn", "these feeds did not answer: iss_tle", "check the Wi-Fi; the screen still works from what it saved"),
    ({}, "power", "ok", "power is steady", ""),
    ({"throttled": (0, "throttled=0x5")}, "power", "fail", "the power supply is too weak right now", "use the official 27 W supply"),
    ({"throttled": (0, "throttled=0x50000")}, "power", "warn", "the power supply dipped since boot", "use the official 27 W supply"),
    ({"throttled": (1, "")}, "power", "warn", "could not read the power status (not a Raspberry Pi?)", ""),
    ({}, "heat", "ok", "52 C", ""),
    ({"temp": (0, "temp=81.5'C")}, "heat", "fail", "82 C: too hot", "check the cooler's fan cable and pins (guide step 2)"),
    ({"temp": (1, "")}, "heat", "warn", "could not read the temperature", ""),
    ({}, "room", "ok", "20 GB free on the memory card, 2441 MB memory free", ""),
    ({"disk": 2**29}, "room", "fail", "only 0.5 GB free on the memory card", "sudo apt clean"),
    ({"meminfo": "MemAvailable: 204800 kB\n"}, "room", "warn", "only 200 MB of memory free", ""),
]


@pytest.mark.parametrize("broken,name,status,detail,fix", WORDS, ids=[f"{w[1]}-{w[2]}-{i}" for i, w in enumerate(WORDS)])
def test_each_check_says_exactly_what_a_grown_up_should_read(broken, name, status, detail, fix):
    assert check(Pi(**broken), name) == (status, detail, fix)


def test_the_feed_count_in_the_words_is_the_real_number_of_feeds():
    assert len(feeds.SOURCES) == 5


def test_the_chime_is_two_notes_that_fade():
    import array
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "c.wav"
        doctor.tone(f, hz=440, seconds=1.0, rate=8000)
        with wave.open(str(f)) as w:
            s = array.array("h", w.readframes(w.getnframes()))
    assert len(s) == 8000 and max(map(abs, s[:400])) > 4 * max(map(abs, s[-400:]))       # loud at first, quiet at the end
    assert max(map(abs, s[:400])) > 0.2 * 32767


# ---- the corners the first tests step past ----

def test_only_the_kiosk_browser_counts_not_other_chromium_windows_or_helpers():
    plain = "700 /usr/lib/chromium/chromium http://example.com/"                  # someone's ordinary browser window
    kiosk_ok = "812 /usr/lib/chromium/chromium --kiosk --autoplay-policy=no-user-gesture-required http://localhost:8080/"
    helper = "830 /usr/lib/chromium/chromium --type=gpu-process --kiosk"
    assert check(Pi(pgrep=(0, plain)), "screen")[0] == "warn"
    assert check(Pi(pgrep=(0, plain + "\n" + kiosk_ok)), "screen")[0] == "ok"
    assert check(Pi(pgrep=(0, helper)), "screen")[0] == "warn"
    assert check(Pi(pgrep=(0, kiosk_ok + "\n" + "812 /usr/lib/chromium/chromium --kiosk http://x/")), "screen")[0] == "fail"
    assert check(Pi(pgrep=(1, kiosk_ok)), "screen")[0] == "warn"                     # pgrep found nothing: believe the exit code


def test_display_without_a_mode_list_still_reports_connected():
    h = Pi()
    h.read = lambda path: "connected\n" if path.endswith("/status") else None
    assert check(h, "display") == ("ok", "touchscreen connected (DSI-2, ?)", "")
    h.read = lambda path: "disconnected\n" if path.endswith("/status") else None
    assert check(h, "display")[0] == "warn"
    h.read = lambda path: None
    assert check(h, "display")[0] == "warn"


def test_touch_matches_the_known_touch_chips_in_any_case():
    for name in ("generic FT5x06", "Goodix Capacitive TouchScreen", "Some TOUCH panel"):
        assert check(Pi(input=f'N: Name="{name}"\n'), "touch")[0] == "ok", name
    assert check(Pi(input='N: Name="Logitech Mouse"\nH: Handlers=touch\n'), "touch")[0] == "warn"


def test_a_speaker_called_usb_in_any_case_is_found_and_a_missing_volume_reading_is_not_a_failure():
    status = WPCTL_USB_DEFAULT.replace("USB PnP Sound Device Analog Stereo", "usb audio")
    assert check(Pi(wpctl=(0, status)), "sound")[0] == "ok"
    assert check(Pi(volume=(0, "no number here")), "sound") == ("ok", "the speaker is the default output", "")
    assert check(Pi(volume=(1, "Volume: 0.05")), "sound")[0] == "ok"          # a failed reading is not trusted either


def test_the_sound_list_ends_where_the_sources_begin():
    names = [name for _, _, name in doctor._sinks(WPCTL_USB_DEFAULT)]
    assert names == ["Built-in Audio Digital Stereo (HDMI)", "USB PnP Sound Device Analog Stereo"]
    assert [s[1] for s in doctor._sinks("Audio\n ├─ Sinks:\n │  *   9. Lone [vol: 1.00]\n\nVideo\n ├─ Sinks:\n │      10. Not audio\n")] == ["9"]
    assert doctor._sinks("Audio\n ├─ Sources:\n │      10. A microphone\n ├─ Sinks:\n") == []
    assert doctor._sinks(" │  *   9. Outside any list [vol: 1.00]\n") == []


@pytest.mark.parametrize("throttled,status", [("0x4", "ok"), ("0x8", "ok"), ("0xA0000", "ok"), ("0x10000", "warn"), ("0x10001", "fail"),
                                              ("0x1", "fail"), ("0xFFF0", "ok"), ("0x80000", "ok"), ("0x50005", "fail")])
def test_power_bits_judged_are_only_undervoltage_now_and_since_boot(throttled, status):
    assert check(Pi(throttled=(0, f"throttled={throttled}")), "power")[0] == status


def test_power_unreadable_needs_both_a_good_exit_and_a_number():
    assert check(Pi(throttled=(0, "no number")), "power")[0] == "warn"
    assert check(Pi(throttled=(1, "throttled=0x0")), "power")[0] == "warn"
    assert check(Pi(throttled=(0, "throttled=0xabcdef0")), "power")[0] == "ok"        # lower-case hex too


def test_heat_unreadable_needs_both_a_good_exit_and_a_number():
    assert check(Pi(temp=(0, "no number")), "heat")[0] == "warn"
    assert check(Pi(temp=(1, "temp=40.0'C")), "heat")[0] == "warn"


@pytest.mark.parametrize("free_gb,status", [(0.99, "fail"), (1.0, "ok"), (1.01, "ok")])
def test_one_gigabyte_free_is_the_line(free_gb, status):
    assert check(Pi(disk=int(free_gb * 2**30)), "room")[0] == status


@pytest.mark.parametrize("kb,status", [(299 * 1024, "warn"), (300 * 1024, "ok"), (301 * 1024, "ok")])
def test_three_hundred_megabytes_of_memory_is_the_line(kb, status):
    assert check(Pi(meminfo=f"MemAvailable: {kb} kB\n"), "room")[0] == status


def test_room_reads_the_data_folders_disk_and_names_the_memory_in_megabytes():
    h = Pi()
    asked = []
    h.disk_free = lambda path: asked.append(path) or 5 * 2**30
    assert doctor.check_room(h).detail == "5 GB free on the memory card, 2441 MB memory free" and asked == [h.data_dir]
    assert check(Pi(meminfo="MemAvailable:  512000 kB\n"), "room")[1].endswith("500 MB memory free")


def test_several_down_feeds_are_listed_with_commas():
    got = check(Pi(down=("celestrak", "weather.gov", "nasa.gov")), "internet")
    assert got[1] == "these feeds did not answer: iss_tle, apod, nws_point"


def test_low_volume_is_reported_as_the_percentage_it_is():
    assert check(Pi(volume=(0, "Volume: 0.19")), "sound")[1] == "the speaker volume is very low (19%)"


def test_the_beep_never_asks_if_you_heard_it_when_there_is_no_speaker():
    out = io.StringIO()                                    # a real Pi with no speaker: the chime goes to "Dummy Output"
    doctor.main(["--beep"], Pi(wpctl=(0, WPCTL_NO_USB)), out)
    text = out.getvalue()
    assert "WARN  beep      played a chime, but no speaker seen" in text and "did you hear it" not in text


def test_the_beep_says_what_it_did(tmp_path):
    h = Pi()
    out = io.StringIO()
    doctor.main(["--beep"], h, out)
    assert "ok    beep      played a chime: did you hear it?" in out.getvalue()
    bad = io.StringIO()
    doctor.main(["--beep"], Pi(**{"pw-play": (1, "x" * 300)}), bad)
    text = bad.getvalue()
    assert f"FAIL  beep      could not play a sound: {'x' * 120}\n" in text and "fix: run skywave-doctor and read the sound line" in text
    assert "x" * 121 not in text


def test_the_chime_is_the_notes_it_claims_to_be(tmp_path):
    f = tmp_path / "t.wav"
    doctor.tone(f, hz=500, seconds=1.0, rate=8000)
    import array
    with wave.open(str(f)) as w:
        s = array.array("h", w.readframes(w.getnframes()))
    import math
    # the signal is e^(-4t) * (sin(2 pi 500 t) + .5 sin(2 pi 750 t)) / 1.5 at half of full scale: check three instants against that
    for i in (3, 10, 41):
        t = i / 8000
        want = math.exp(-4 * t) * (math.sin(2 * math.pi * 500 * t) + .5 * math.sin(2 * math.pi * 750 * t)) / 1.5 * 0.5 * 32767
        assert abs(s[i] - want) <= 1, (i, s[i], want)


def test_the_real_host_commands_time_out_and_report_it(tmp_path):
    h = doctor.Host(port=1, data_dir=tmp_path)
    rc, out = h.run(["sleep", "5"], timeout=0.2)
    assert rc == 127 and "timed out" in out
    rc, out = h.run(["env"])
    assert "XDG_RUNTIME_DIR=" in out                                      # so wpctl finds the user's sound server


def test_the_host_reads_its_port_from_the_environment(monkeypatch):
    monkeypatch.setenv("SKYWAVE_PORT", "9123")
    assert doctor.Host().port == 9123 and doctor.Host(port=7).port == 7
    monkeypatch.delenv("SKYWAVE_PORT")
    assert doctor.Host().port == 8080 and doctor.Host().data_dir == doctor.config.DATA_DIR
    assert doctor.Host(data_dir="/x/y").data_dir == Path("/x/y")


def test_disk_free_walks_up_to_a_folder_that_exists(tmp_path):
    h = doctor.Host(port=1)
    assert h.disk_free(tmp_path / "a" / "b") == h.disk_free(tmp_path) > 0


def test_get_and_reachable_ask_for_what_they_should(monkeypatch):
    seen = []
    class R:
        def __init__(self): self.sizes = []
        def read(self, n): seen.append(n); return b"x"
        def __enter__(self): return self
        def __exit__(self, *a): return False
    def fake(url, timeout=None):
        seen.append((url, timeout))
        return R()
    monkeypatch.setattr(doctor.urllib.request, "urlopen", fake)
    h = doctor.Host(port=1)
    assert h.get("http://u/") == b"x" and seen == [("http://u/", 8), 200_000]
    seen.clear()
    assert h.reachable("http://u/", 3) is True and seen == [("http://u/", 3), 1]


def test_fix_sound_runs_exactly_these_wpctl_commands_by_sink_id():
    h = Sound(status=WPCTL_HDMI_DEFAULT, volume="Volume: 0.90 [MUTED]")
    done = doctor.fix_sound(h, sleep=lambda s: None)
    assert h.cmds == [["wpctl", "status"], ["wpctl", "set-default", "53"], ["wpctl", "get-volume", "53"],
                      ["wpctl", "set-mute", "53", "0"], ["wpctl", "set-volume", "53", "0.60"], ["wpctl", "status"]]
    assert done == ["made USB PnP Sound Device Analog Stereo the default output", "unmuted the speaker", "set the volume to 60%"]


def test_fix_sound_makes_one_attempt_at_a_time_and_stops_when_tries_run_out():
    for tries, looks, naps in [(1, 1, 0), (2, 2, 1), (5, 5, 4)]:
        h, napped = Sound(appears_after=99), []
        assert doctor.fix_sound(h, tries=tries, sleep=napped.append) == ["no speaker found"]
        assert (h.looks, len(napped)) == (looks, naps), tries
    h = Sound(appears_after=99)
    doctor.fix_sound(h, tries=0, sleep=lambda s: None)          # nonsense counts still look once
    assert h.looks == 1


def test_fix_sound_ignores_a_sound_server_that_failed_even_if_it_printed_a_speaker():
    class Failing(Sound):
        def run(self, cmd, timeout=10):
            if cmd[:2] == ["wpctl", "status"]:
                self.cmds.append(cmd)
                return 1, WPCTL_USB_DEFAULT
            return super().run(cmd, timeout)
    assert doctor.fix_sound(Failing(), tries=1, sleep=lambda s: None) == ["no speaker found"]


def test_sound_with_no_default_at_all_says_none():
    no_default = WPCTL_USB_DEFAULT.replace("│  *   53.", "│      53.")
    assert check(Pi(wpctl=(0, no_default)), "sound") == ("warn", "the default sound output is not the speaker (none)", "wpctl set-default 53")


def test_the_report_has_a_blank_line_before_its_verdict_and_fixes_only_under_problems():
    ok = doctor.Check("a", "ok", "fine", "never shown")
    warn = doctor.Check("b", "warn", "hm", "do this")
    assert doctor.report([ok, warn]).split("\n") == ["ok    a         fine", "WARN  b         hm", "            fix: do this", "", "0 to fix, 1 to look at."]
    assert doctor.report([ok]).split("\n") == ["ok    a         fine", "", "All good."]
    assert doctor.report([doctor.Check("c", "fail", "bad")]).endswith("1 to fix, 0 to look at.")         # a fail alone is not "all good"
    assert doctor.report([doctor.Check("c", "warn", "hm")]).endswith("0 to fix, 1 to look at.")


def test_the_display_check_looks_where_the_kernel_lists_connectors_and_a_chip_name_in_any_case():
    asked = []
    h = Pi()
    real = h.glob
    h.glob = lambda pattern: asked.append(pattern) or real(pattern)
    doctor.check_display(h)
    assert asked == ["/sys/class/drm/card*-DSI-*/status"]
    assert check(Pi(input='N: Name="gOoDiX Touch"\n'), "touch")[0] == "ok"
    assert check(Pi(input='N: Name="FT5406"\n'), "touch")[0] == "ok"


# ---- a speaker whose name has no "usb" in it; a sound server that refuses; privacy ----

PEBBLES = """Audio
 ├─ Sinks:
 │  *   48. Built-in Audio Digital Stereo (HDMI) [vol: 0.40]
 │      61. Pebbles Analog Stereo               [vol: 0.55]
 │
 ├─ Sources:
"""


class Inspecting(Sound):
    """A sound server that can say what each output is."""

    def __init__(self, inspect_says, **kw):
        super().__init__(**kw)
        self.inspect_says = inspect_says

    def run(self, cmd, timeout=10):
        if cmd[:2] == ["wpctl", "inspect"]:
            self.cmds.append(cmd)
            return 0, self.inspect_says.get(cmd[2], "id 0, type PipeWire:Interface:Node")
        return super().run(cmd, timeout)


def test_a_usb_speaker_known_only_by_its_product_name_is_found_by_asking_what_it_is():
    usb_node = 'id 61\n  node.name = "alsa_output.usb-Pebbles_Audio-00.analog-stereo"\n'
    h = Inspecting({"61": usb_node}, status=PEBBLES)
    assert doctor.find_speaker(h, doctor._sinks(PEBBLES)) == (False, "61", "Pebbles Analog Stereo")
    assert ["wpctl", "inspect", "48"] not in h.cmds                  # the built-in HDMI output is never asked about
    assert doctor.find_speaker(Inspecting({"61": 'device.bus = "usb"'}, status=PEBBLES), doctor._sinks(PEBBLES))[1] == "61"
    assert doctor.find_speaker(Inspecting({}, status=PEBBLES), doctor._sinks(PEBBLES)) is None       # not USB: not the speaker


def test_that_speaker_becomes_the_default_and_the_doctor_agrees():
    usb_node = 'node.name = "alsa_output.usb-Pebbles_Audio-00.analog-stereo"'
    h = Inspecting({"61": usb_node}, status=PEBBLES)
    assert doctor.fix_sound(h, sleep=lambda s: None) == ["made Pebbles Analog Stereo the default output"]
    assert ["wpctl", "set-default", "61"] in h.cmds
    pi = Pi(wpctl=(0, PEBBLES))
    pi_run = pi.run
    pi.run = lambda cmd, timeout=10: (0, usb_node) if cmd[:2] == ["wpctl", "inspect"] else pi_run(cmd, timeout)
    assert check(pi, "sound") == ("warn", "the default sound output is not the speaker (Built-in Audio Digital Stereo (HDMI))",
                                  "wpctl set-default 61")


class Refusing(Sound):
    """A sound server that lists a speaker but fails the first `n` changes."""

    def __init__(self, n, **kw):
        super().__init__(**kw)
        self.n = n

    def run(self, cmd, timeout=10):
        if cmd[1] in ("set-default", "set-mute", "set-volume") and self.n > 0:
            self.n -= 1
            self.cmds.append(cmd)
            return 1, "busy"
        return super().run(cmd, timeout)


def test_fix_sound_tries_again_when_the_sound_server_refuses_a_change():
    naps = []
    h = Refusing(1, status=WPCTL_HDMI_DEFAULT)
    assert doctor.fix_sound(h, tries=5, sleep=naps.append)[0].startswith("made USB PnP Sound Device") and naps == [2]
    h = Refusing(99, status=WPCTL_HDMI_DEFAULT)
    assert doctor.fix_sound(h, tries=3, sleep=naps.append) == ["the sound server would not take the speaker settings"]


def test_the_doctors_whole_report_has_no_time_zone_zip_or_place():
    h = Pi()
    everything = doctor.report(doctor.run_all(h)) + json.dumps([vars(c) for c in doctor.run_all(h)])
    assert "America/" not in everything and "Chicago" not in everything


def test_fix_sound_reads_back_the_default_and_tries_again_when_a_login_policy_puts_hdmi_back():
    h, naps = Sound(status=WPCTL_HDMI_DEFAULT, sticks=False), []
    assert doctor.fix_sound(h, tries=3, sleep=naps.append) == [doctor.WONT_TAKE] and naps == [2, 2]
    assert len([c for c in h.cmds if c[1] == "set-default"]) == 3             # every try asked again


def test_the_fix_sound_flag_exits_nonzero_when_it_could_not_do_it(monkeypatch):
    monkeypatch.setattr(doctor.time, "sleep", lambda s: None)
    out = io.StringIO()
    assert doctor.main(["--fix-sound"], Sound(appears_after=999), out) == 1 and "no speaker found" in out.getvalue()
    assert doctor.main(["--fix-sound"], Sound(status=WPCTL_HDMI_DEFAULT, sticks=False), io.StringIO()) == 1
    assert doctor.main(["--fix-sound"], Sound(), io.StringIO()) == 0
    assert doctor.main(["--fix-sound"], Sound(status=WPCTL_HDMI_DEFAULT), io.StringIO()) == 0


VIDEO_TOO = WPCTL_HDMI_DEFAULT.replace("Video\n ├─ Devices:\n", """Video
 ├─ Devices:
 │      70. USB Video Camera                    [v4l2]
 │
 ├─ Sinks:
 │      71. USB Video Output                    [vol: 1.00]
 │
 ├─ Sources:
 │      72. USB Video Camera                    [v4l2]
""")


def test_only_audio_outputs_count_as_sound_outputs():
    assert "Video" in VIDEO_TOO and "USB Video Output" in VIDEO_TOO
    assert [n for _, _, n in doctor._sinks(VIDEO_TOO)] == ["Built-in Audio Digital Stereo (HDMI)", "USB PnP Sound Device Analog Stereo"]
    assert doctor.find_speaker(Pi(), doctor._sinks(VIDEO_TOO))[1] == "53"


# ---- the real alarm, heard through the whole path ----

class AlarmHost(Pi):
    """A Command Center to talk to: it keeps the alarm list it is given and answers status and settings."""

    def __init__(self, configured=True, answers=True, post_ok=True):
        super().__init__()
        self.alarms = [{"id": 1, "enabled": True, "time": "06:45", "days": ["mon", "tue"], "glow_minutes": 10, "sound": "birds"},
                       {"id": 2, "enabled": False, "time": "09:00", "days": ["sat"], "glow_minutes": 0, "sound": "beeper"}]
        self.configured, self.answers, self.post_ok, self.posted = configured, answers, post_ok, []

    def get(self, url, timeout=8):
        if not self.answers:
            return None
        if url.endswith("/api/status"):
            return json.dumps({"ok": True, "configured": self.configured, "timezone": "America/Chicago",
                               "now": "2026-12-25T14:07:30+00:00"}).encode()
        if url.endswith("/api/settings"):
            return json.dumps({"alarms": self.alarms}).encode()
        raise AssertionError(url)

    def post(self, url, data, timeout=8):
        assert url.endswith("/api/alarm/settings")
        self.posted.append(data)
        return b"{}" if self.post_ok else None


def run_alarm_test(h):
    lines, naps = [], []
    code = doctor.alarm_test(h, lines.append, sleep=naps.append)
    return code, lines, naps


def test_the_alarm_test_rings_in_two_minutes_in_the_familys_time_zone_then_puts_their_alarms_back():
    h = AlarmHost()
    code, lines, naps = run_alarm_test(h)
    assert code == 0
    test, back = h.posted
    # 14:07:30 UTC is 08:07:30 in Chicago in December; +2 minutes, to the minute: 08:09
    assert test == {"alarms": [{"id": 1, "enabled": True, "time": "08:09", "glow_minutes": 0, "sound": "chimes",
                                "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]}], "test": True}   # not the kid's
    assert back == {"alarms": h.alarms, "test": False}                            # exactly what the family had, both alarms
    assert "08:09" in lines[0] and "tap Silence" in lines[0] and lines[-1] == "Your alarms are back as they were."
    assert len(naps) == 6 + 8 and set(naps) == {15}                               # 1.5 minutes to the ring, then 2 more minutes of margin


def test_the_alarm_test_puts_alarms_back_even_when_stopped_with_ctrl_c():
    h = AlarmHost()
    def stop(seconds):
        raise KeyboardInterrupt
    lines = []
    assert doctor.alarm_test(h, lines.append, sleep=stop) == 0
    assert len(h.posted) == 2 and h.posted[1] == {"alarms": h.alarms, "test": False} and "Stopped." in lines and lines[-1].startswith("Your alarms are back")


def test_the_alarm_test_needs_setup_and_a_running_server_and_never_changes_anything_then():
    h = AlarmHost(configured=False)
    code, lines, _ = run_alarm_test(h)
    assert code == 1 and "Finish setup" in lines[0] and h.posted == []
    h = AlarmHost(answers=False)
    code, lines, _ = run_alarm_test(h)
    assert code == 1 and "not answering" in lines[0] and h.posted == []


def test_the_alarm_test_says_loudly_when_it_could_not_put_the_alarms_back():
    h = AlarmHost(post_ok=False)
    code, lines, _ = run_alarm_test(h)
    assert code == 1 and lines[0] == "Could not set the test alarm." and lines[-1].startswith("COULD NOT PUT YOUR ALARMS BACK")


def test_the_alarm_test_flag_runs_only_the_test(monkeypatch):
    monkeypatch.setattr(doctor.time, "sleep", lambda s: None)
    h, out = AlarmHost(), io.StringIO()
    assert doctor.main(["--alarm-test"], h, out) == 0 and "Your alarms are back" in out.getvalue() and len(h.posted) == 2


def test_host_post_sends_json_and_survives_a_dead_server(monkeypatch):
    seen = {}
    class R:
        def read(self, n): return b"{}"
        def __enter__(self): return self
        def __exit__(self, *a): return False
    def fake(req, timeout=None):
        seen.update(url=req.full_url, body=req.data, type=req.headers["Content-type"], timeout=timeout)
        return R()
    monkeypatch.setattr(doctor.urllib.request, "urlopen", fake)
    assert doctor.Host(port=1).post("http://u/x", {"a": 1}, 3) == b"{}"
    assert seen == {"url": "http://u/x", "body": b'{"a": 1}', "type": "application/json", "timeout": 3}
    monkeypatch.undo()
    assert doctor.Host(port=1).post("http://127.0.0.1:1/", {}) is None and doctor.Host(port=1).post("not a url", {}) is None


# ---- the report to paste ----

class Reporting(Pi):
    """A Pi that answers the report's commands, including text that must be taken out."""

    def run(self, cmd, timeout=10):
        if cmd in (["pgrep", "-af", "chromium"], ["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], ["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                   ["vcgencmd", "get_throttled"], ["vcgencmd", "measure_temp"]):
            return super().run(cmd, timeout)
        if cmd[0] == "bluetoothctl":
            return 0, "Controller DC:A6:32:12:34:56 (public)\n\tPowered: yes\n"
        if cmd[:2] == ["wpctl", "status"]:
            return 0, WPCTL_USB_DEFAULT
        if cmd[0] == "journalctl":
            return 0, "Dec 25 08:00:01 skywave python[1]: listening on 192.168.1.23 for fe80::a1b2:c3d4:e5f6:1234 in /home/riley/.skywave"
        if cmd[0] == "sh" and "lightdm" in cmd[-1]:
            return 0, "autologin-user=riley\nuser-session=rpd-labwc"
        return 0, f"({cmd[0]} ok)"

    def read(self, path):
        return "line one\nline two" if path.endswith("session.log") else super().read(path)



def test_the_report_has_every_section_and_nothing_private():
    text = doctor.support_report(Reporting())
    for title in ("skywave-doctor", "Pi", "Kernel", "OS", "Versions", "Sound outputs", "Radios", "Bluetooth controller", "Clock",
                  "Power flags", "Temperature", "Memory", "Disk", "Services", "Auto-login", "Server log", "Session log (last lines)"):
        assert f"== {title} ==" in text, title
    assert "line one\nline two" in text and "ok    server" in text
    for private in ("DC:A6:32:12:34:56", "192.168.1.23", "a1b2:c3d4", "riley"):
        assert private not in text, private
    assert "XX:XX:XX:XX:XX:XX" in text and "N.N.N.N" in text and "/home/USER" in text and "autologin-user=USER" in text


def test_redact_handles_each_kind_of_address_and_the_home_folder():
    assert doctor.redact("a AA:BB:CC:DD:EE:01 b aa_bb_cc_dd_ee_01 c 10.0.0.7 d /home/kid/x e /home/kid") == \
        "a XX:XX:XX:XX:XX:XX b XX:XX:XX:XX:XX:XX c N.N.N.N d /home/USER/x e /home/USER"
    assert doctor.redact("/Users/me/.skywave and 8080 and 1.2.3", "/Users/me") == "/home/USER/.skywave and 8080 and 1.2.3"
    assert doctor.redact("bluez_output.AA_BB_CC_DD_EE_01.1") == "bluez_output.XX:XX:XX:XX:XX:XX.1"


def test_a_command_that_is_missing_is_said_not_hidden():
    h = Reporting()
    real = h.run
    h.run = lambda cmd, timeout=10: (127, "") if cmd[0] == "rfkill" else real(cmd, timeout)
    assert "== Radios ==\n(no answer: rfkill exit 127)" in doctor.support_report(h)


def test_the_report_flag_prints_only_the_report(capsys):
    out = io.StringIO()
    assert doctor.main(["--report"], Reporting(), out) == 0
    assert out.getvalue().startswith("Skywave support report") and "== Session log" in out.getvalue()


def test_wifi_setup_is_checked_because_the_touchscreen_needs_permission_to_change_it():
    assert by_name(Pi())["wifi setup"].status == "ok"
    denied = by_name(Pi(nmcli=(0, PERMISSIONS.replace("settings.modify.system:yes", "settings.modify.system:auth"))))["wifi setup"]
    assert denied.status == "warn" and "polkit" in denied.fix and "installer" in denied.fix
    older = by_name(Pi(nmcli=(127, "No such file or directory: 'nmcli'")))["wifi setup"]
    assert older.status == "warn" and "couldn't ask NetworkManager" in older.detail
