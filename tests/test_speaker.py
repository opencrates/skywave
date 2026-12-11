"""skywave-speaker: pairing a Bluetooth speaker once, keeping it connected, and the checks that say so."""
import io
import json
import re
from pathlib import Path

import pytest

from skywave_center import doctor, speaker

MAC = "AA:BB:CC:DD:EE:01"
OTHER = "AA:BB:CC:DD:EE:02"

SCAN = f"""[NEW] Device {MAC} KiwiCo Speaker
[NEW] Device {OTHER} Someone's Phone
[NEW] Device 11-22-33-44-55-66 11-22-33-44-55-66
[CHG] Device {OTHER} RSSI: -60
"""
KNOWN = f"Device {MAC} KiwiCo Speaker\nDevice 00:11:22:33:44:55 Old Headset\n"
WPCTL_BT = """Audio
 ├─ Sinks:
 │  *   48. Built-in Audio Digital Stereo (HDMI) [vol: 0.40]
 │      77. KiwiCo Speaker                      [vol: 0.50]
 │
 ├─ Sources:
"""
INSPECT_BT = 'id 77\\n  node.name = "bluez_output.AA_BB_CC_DD_EE_01.1"\\n  device.api = "bluez5"\\n'


class Bt(doctor.Host):
    """A pretend Pi with a Bluetooth controller. `connected` flips when `bluetoothctl connect` works."""

    def __init__(self, tmp, connected=False, connect_works=True, scan_out=SCAN, devices_out=KNOWN):
        self.port, self.data_dir = 8080, tmp
        self.connected, self.connect_works, self.scan_out, self.devices_out = connected, connect_works, scan_out, devices_out
        self.cmds, self.sound_status = [], WPCTL_BT

    def run(self, cmd, timeout=10):
        self.cmds.append(cmd)
        if cmd[0] == "bluetoothctl" and cmd[1] == "--timeout":
            return 0, self.scan_out
        if cmd[:2] == ["bluetoothctl", "devices"]:
            return 0, self.devices_out
        if cmd[:2] == ["bluetoothctl", "info"]:
            return 0, f"Device {cmd[2]} (public)\n\tName: KiwiCo Speaker\n\tConnected: {'yes' if self.connected else 'no'}\n"
        if cmd[:2] == ["bluetoothctl", "connect"] and self.connect_works:
            self.connected = True
            return 0, "Connection successful"
        if cmd[:2] == ["wpctl", "status"]:
            return 0, self.sound_status
        if cmd[:2] == ["wpctl", "inspect"]:
            return 0, INSPECT_BT if cmd[2] == "77" else ""
        if cmd[:2] == ["wpctl", "set-default"]:
            self.sound_status = WPCTL_BT.replace("│  *   48.", "│      48.").replace("│      77.", "│  *   77.")
            return 0, ""
        if cmd[:2] == ["wpctl", "get-volume"]:
            return 0, "Volume: 0.50"
        return 0, ""


class FakeBluetoothctl:
    """Plays bluetoothctl's side of pairing, like a real pipe: a read waits for a line and says "" (end) only when
    the process has ended. Each command typed to it brings the lines `script` has for it."""

    def __init__(self, script):
        import queue
        self.script, self.typed, self.q, self.stdin, self.stdout, self.done = script, [], queue.Queue(), self, self, False

    def write(self, text):
        for cmd in text.splitlines():
            self.typed.append(cmd)
            for line in self.script.get(cmd, self.script.get(cmd.split()[0], [])):
                self.q.put(line + "\n")

    def flush(self):
        pass

    def readline(self):
        return self.q.get()

    def poll(self):
        return 0 if self.done else None

    def wait(self, timeout=None):
        self.kill()

    def kill(self):
        self.done = True
        self.q.put("")


GOOD = {"default-agent": ["Agent registered", "Default agent request successful"], "pair": ["Attempting to pair", "Pairing successful"],
        "trust": ["Changing trust succeeded"], "connect": ["Attempting to connect", "Connection successful"], "quit": []}


def test_devices_are_read_from_scan_lines_and_nameless_ones_are_left_out():
    assert speaker.parse_devices(SCAN) == {MAC: "KiwiCo Speaker", OTHER: "Someone's Phone"}
    assert speaker.parse_devices(KNOWN) == {MAC: "KiwiCo Speaker", "00:11:22:33:44:55": "Old Headset"}
    assert speaker.parse_devices("nothing here\nDevice not-a-mac Name\n") == {}
    coloured = f"\x1b[0;92m[NEW]\x1b[0m Device {MAC} Coloured Speaker\r\n"                # bluetoothctl paints its tags
    assert speaker.parse_devices(coloured) == {MAC: "Coloured Speaker"}
    late = f"[NEW] Device {OTHER} {OTHER.replace(':', '-')}\n[CHG] Device {OTHER} Name: Late Name\n"
    assert speaker.parse_devices(late) == {OTHER: "Late Name"}
    assert speaker.parse_devices(f"[CHG] Device {MAC} RSSI: -60\n[CHG] Device {MAC} Connected: yes\n") == {}


def test_scan_unblocks_powers_on_scans_and_adds_the_devices_already_known(tmp_path):
    h = Bt(tmp_path)
    got = speaker.scan(h, seconds=5)
    assert got == {MAC: "KiwiCo Speaker", OTHER: "Someone's Phone", "00:11:22:33:44:55": "Old Headset"}
    assert h.cmds == [["rfkill", "unblock", "bluetooth"], ["bluetoothctl", "power", "on"],
                      ["bluetoothctl", "--timeout", "5", "scan", "on"], ["bluetoothctl", "devices"]]


@pytest.mark.parametrize("name,mac,want", [
    ("kiwico", None, (MAC, "KiwiCo Speaker")), ("KIWI", None, (MAC, "KiwiCo Speaker")),
    (None, OTHER.lower(), (OTHER, "Someone's Phone")), (None, "AA:BB:CC:DD:EE:99", ("AA:BB:CC:DD:EE:99", "AA:BB:CC:DD:EE:99"))])
def test_the_speaker_is_picked_by_name_or_address(name, mac, want):
    assert speaker.choose({MAC: "KiwiCo Speaker", OTHER: "Someone's Phone"}, name, mac) == want


@pytest.mark.parametrize("devices,name,mac,words", [
    ({}, None, None, "pairing mode"),
    ({MAC: "KiwiCo Speaker"}, "jbl", None, "No device has 'jbl'"),
    ({MAC: "Speaker A", OTHER: "Speaker B"}, "speaker", None, "More than one device"),
    ({MAC: "KiwiCo Speaker"}, None, None, "Say which one: KiwiCo Speaker (AA:BB:CC:DD:EE:01)"),
    ({MAC: "KiwiCo Speaker"}, None, "nonsense", "not a Bluetooth address")])
def test_when_there_is_no_single_answer_it_says_what_to_do(devices, name, mac, words):
    got = speaker.choose(devices, name, mac)
    assert isinstance(got, str) and words in got


def test_pairing_types_the_commands_in_order_and_says_it_worked():
    bt = FakeBluetoothctl(GOOD)
    assert speaker.pair(MAC, lambda: bt, clock=ticking(0.01)) == (True, "Connection successful")
    assert bt.typed == ["default-agent", f"pair {MAC}", f"trust {MAC}", f"connect {MAC}", "quit"]


def test_pairing_that_was_done_before_counts_as_paired():
    bt = FakeBluetoothctl({**GOOD, f"pair {MAC}": ["Failed to pair: org.bluez.Error.AlreadyExists"]})
    assert speaker.pair(MAC, lambda: bt, clock=ticking(0.01))[0] is True


@pytest.mark.parametrize("failing,line", [(f"pair {MAC}", "Failed to pair: org.bluez.Error.AuthenticationFailed"),
                                          ("connect", "Failed to connect: org.bluez.Error.Failed")])
def test_a_refusal_is_reported_in_bluetoothctls_words_and_the_session_is_closed(failing, line):
    script = {**GOOD, failing: ["Attempting", line]}
    bt = FakeBluetoothctl(script)
    assert speaker.pair(MAC, lambda: bt, clock=ticking(0.01)) == (False, line)
    assert bt.typed[-1] == "quit" and bt.done


def ticking(step):
    now = [0.0]
    def clock():
        now[0] += step
        return now[0]
    return clock


def test_a_speaker_that_never_answers_stops_after_the_patience_runs_out_and_never_hangs():
    bt = FakeBluetoothctl({**GOOD, f"pair {MAC}": []})                  # an open pipe that says nothing: a read would block for ever
    worked, said = speaker.pair(MAC, lambda: bt, patience=25, clock=ticking(10))
    assert not worked and said == "no answer to 'pair' within 25 seconds" and bt.done


def test_endless_chatter_does_not_hold_pairing_open():
    bt = FakeBluetoothctl({**GOOD, f"pair {MAC}": [f"[CHG] Device {MAC} RSSI: -{n}" for n in range(60)]})
    worked, said = speaker.pair(MAC, lambda: bt, patience=25, clock=ticking(1))
    assert not worked and said == "no answer to 'pair' within 25 seconds"


@pytest.mark.parametrize("line", ["Failed to set AA:BB:CC:DD:EE:01 trust: org.bluez.Error.Failed", "Device AA:BB:CC:DD:EE:01 not available",
                                  "Failed to pair: org.bluez.Error.AuthenticationTimeout", "org.bluez.Error.InProgress"])
def test_any_refusal_bluetoothctl_words_is_reported_as_it_is(line):
    bt = FakeBluetoothctl({**GOOD, f"trust {MAC}": [line]})
    assert speaker.pair(MAC, lambda: bt, clock=ticking(0.01)) == (False, line)


def test_coloured_output_is_understood():
    paint = lambda text: f"\x1b[0;92m{text}\x1b[0m"
    bt = FakeBluetoothctl({"default-agent": [paint("Default agent request successful")], "pair": [paint("Pairing successful")],
                           "trust": [paint("Changing trust succeeded")], "connect": [paint("Connection successful")]})
    assert speaker.pair(MAC, lambda: bt, clock=ticking(0.01)) == (True, "Connection successful")


def test_bluetoothctl_ending_early_is_reported():
    bt = FakeBluetoothctl({**GOOD, f"pair {MAC}": []})
    bt.q.put("")                                                        # the process is gone: end of output
    assert speaker.pair(MAC, lambda: bt, clock=ticking(0.01)) == (False, "bluetoothctl ended: no answer")


def test_the_pairing_agent_line_is_only_a_courtesy():
    script = {**GOOD, "default-agent": []}                              # a bluetoothctl that says nothing about its agent
    assert speaker.pair(MAC, lambda: FakeBluetoothctl(script), clock=ticking(1.5))[0] is True


def test_the_remembered_speaker_is_kept_privately_and_a_damaged_file_is_no_speaker(tmp_path):
    assert speaker.load(tmp_path) is None
    speaker.save(MAC.lower(), "KiwiCo Speaker", tmp_path)
    assert speaker.load(tmp_path) == {"mac": MAC, "name": "KiwiCo Speaker"}
    assert (tmp_path / "speaker.json").stat().st_mode & 0o777 == 0o600
    assert doctor.saved_speaker(tmp_path) == {"mac": MAC, "name": "KiwiCo Speaker"}
    for junk in ("", "{", "[]", '{"mac": "nonsense", "name": "x"}', '{"mac": 5}'):
        (tmp_path / "speaker.json").write_text(junk)
        assert speaker.load(tmp_path) is None
    (tmp_path / "speaker.json").write_text('{"mac": "AA:BB:CC:DD:EE:01"}')
    assert doctor.saved_speaker(tmp_path) is None                         # no name: not one of ours


def test_connect_unblocks_the_radio_and_only_connects_when_it_is_not_connected(tmp_path):
    h = Bt(tmp_path, connected=True)
    assert speaker.connect(h, MAC) is True and ["bluetoothctl", "connect", MAC] not in h.cmds
    h = Bt(tmp_path)
    assert speaker.connect(h, MAC) is True and ["bluetoothctl", "connect", MAC] in h.cmds and h.cmds[0] == ["rfkill", "unblock", "bluetooth"]
    assert speaker.connect(Bt(tmp_path, connect_works=False), MAC) is False


def test_the_watcher_connects_makes_it_the_default_and_checks_again_each_minute(tmp_path):
    speaker.save(MAC, "KiwiCo Speaker", tmp_path)
    h, state = Bt(tmp_path), {}
    assert speaker.watch_step(h, state, 0) == 15
    assert ["wpctl", "set-default", "77"] in h.cmds and state == {"up": True, "fails": 0, "nosink": 0, "checked": 0}
    h.cmds.clear()
    assert speaker.watch_step(h, state, 30) == 15 and ["wpctl", "status"] not in h.cmds        # nothing to do: a quiet look
    assert speaker.watch_step(h, state, 61) == 15 and ["wpctl", "status"] in h.cmds             # enforced again after a minute


def test_a_speaker_that_drops_is_reconnected_and_made_the_default_again(tmp_path):
    speaker.save(MAC, "KiwiCo Speaker", tmp_path)
    h, state = Bt(tmp_path), {}
    speaker.watch_step(h, state, 0)
    h.connected, h.sound_status = False, WPCTL_BT                       # it was switched off and on again
    h.cmds.clear()
    speaker.watch_step(h, {**state, "up": False}, 5)
    assert ["bluetoothctl", "connect", MAC] in h.cmds and ["wpctl", "set-default", "77"] in h.cmds


def test_a_speaker_that_is_off_is_tried_again_after_15_30_60_then_120_seconds(tmp_path):
    speaker.save(MAC, "KiwiCo Speaker", tmp_path)
    h, state = Bt(tmp_path, connect_works=False), {}
    assert [speaker.watch_step(h, state, t) for t in range(6)] == [15, 30, 60, 120, 120, 120]
    assert state["up"] is False
    h.connect_works = True
    assert speaker.watch_step(h, state, 10) == 15 and state["fails"] == 0                 # back to normal at once


def test_the_watcher_does_nothing_for_a_family_with_a_usb_speaker(tmp_path):
    h = Bt(tmp_path)
    assert speaker.watch_step(h, {}, 0) == 60 and h.cmds == []


def test_watch_sleeps_between_looks():
    naps = []
    class H(doctor.Host):
        def __init__(self): self.data_dir = Path("/nonexistent-skywave-data")
    speaker.watch(H(), sleep=naps.append, clock=lambda: 0, rounds=3)
    assert naps == [60, 60, 60]


def test_keep_awake_writes_and_removes_the_wireplumber_rule_and_restarts_it(tmp_path):
    h = Bt(tmp_path)
    said = speaker.keep_awake(h, True, tmp_path / "wp")
    f = tmp_path / "wp" / "51-skywave-bluetooth.conf"
    text = f.read_text()
    assert "session.suspend-timeout-seconds = 0" in text and 'node.name = "~bluez_output.*"' in text and "monitor.bluez.rules" in text
    assert text.count("[") == text.count("]") and text.count("{") == text.count("}")
    assert said.startswith("keep-awake on") and ["systemctl", "--user", "restart", "wireplumber"] in h.cmds
    assert speaker.keep_awake(h, False, tmp_path / "wp").startswith("keep-awake off") and not f.exists()
    speaker.keep_awake(h, False, tmp_path / "wp")                                  # again: nothing there, no error


def test_status_says_whether_the_remembered_speaker_is_connected(tmp_path):
    assert "No Bluetooth speaker is remembered" in speaker.status(Bt(tmp_path))[0]
    speaker.save(MAC, "KiwiCo Speaker", tmp_path)
    assert speaker.status(Bt(tmp_path, connected=True)) == [f"KiwiCo Speaker ({MAC}): connected"]
    assert speaker.status(Bt(tmp_path)) == [f"KiwiCo Speaker ({MAC}): not connected"]


# ---- the command line ----

def run_main(argv, h, spawn=None):
    out = io.StringIO()
    code = speaker.main(argv, h, out, spawn or (lambda: FakeBluetoothctl(GOOD)))
    return code, out.getvalue()


def test_pair_end_to_end_remembers_the_speaker_and_makes_it_the_default(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor.time, "sleep", lambda s: None)
    h = Bt(tmp_path)
    code, said = run_main(["pair", "--name", "kiwico"], h)
    assert code == 0 and "Pairing with KiwiCo Speaker (AA:BB:CC:DD:EE:01)" in said and "Done. Next: skywave-doctor" in said
    assert speaker.load(tmp_path) == {"mac": MAC, "name": "KiwiCo Speaker"} and ["wpctl", "set-default", "77"] in h.cmds
    assert "keep-awake on" in said


def test_pair_by_address_still_scans_because_bluez_pairs_only_what_it_has_seen(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor.time, "sleep", lambda s: None)
    h = Bt(tmp_path)
    code, said = run_main(["pair", "--mac", MAC], h)
    assert code == 0 and any(c[:2] == ["bluetoothctl", "--timeout"] for c in h.cmds) and ["bluetoothctl", "power", "on"] in h.cmds


def test_pair_says_what_to_do_when_the_choice_is_not_clear_or_pairing_fails(tmp_path):
    code, said = run_main(["pair"], Bt(tmp_path))
    assert code == 1 and "Say which one" in said and speaker.load(tmp_path) is None
    code, said = run_main(["pair", "--name", "kiwico"], Bt(tmp_path), spawn=lambda: FakeBluetoothctl({**GOOD, f"pair {MAC}": ["Failed to pair: org.bluez.Error.AuthenticationFailed"]}))
    assert code == 1 and "Could not pair: Failed to pair: org.bluez.Error.AuthenticationFailed" in said and "pairing mode" in said
    assert speaker.load(tmp_path) is None


def test_pair_reports_a_failure_when_the_sound_output_never_appears(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor.time, "sleep", lambda s: None)
    h = Bt(tmp_path)
    h.sound_status = "Audio\n ├─ Sinks:\n │  *   48. Built-in Audio Digital Stereo (HDMI) [vol: 0.40]\n"
    code, said = run_main(["pair", "--name", "kiwico"], h)
    assert code == 1 and "no speaker found" in said and speaker.load(tmp_path)["mac"] == MAC       # paired, but no sound output yet


def test_connect_forget_status_and_keep_awake_commands(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor.time, "sleep", lambda s: None)
    h = Bt(tmp_path)
    assert run_main(["connect"], h)[0] == 1 and "run skywave-speaker pair first" in run_main(["connect"], h)[1]
    speaker.save(MAC, "KiwiCo Speaker", tmp_path)
    code, said = run_main(["connect"], h)
    assert code == 0 and "KiwiCo Speaker is connected." in said
    assert run_main(["connect"], Bt(tmp_path, connect_works=False)) == (1, "Could not connect KiwiCo Speaker: is it switched on, and in range?\n")
    assert run_main(["status"], h)[1].startswith("KiwiCo Speaker")
    code, said = run_main(["forget"], h)
    assert code == 0 and "Forgot KiwiCo Speaker." in said and ["bluetoothctl", "remove", MAC] in h.cmds and speaker.load(tmp_path) is None
    assert run_main(["forget"], h) == (0, "")                                       # nothing to forget is not an error
    assert run_main(["keep-awake", "off"], h)[1].startswith("keep-awake off")
    code, said = run_main(["keep-awake", "maybe"], h)
    assert code == 2 and "skywave-speaker pair" in said
    assert run_main([], h)[0] == 2


def test_the_watch_command_runs_the_watcher(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(speaker, "watch", lambda h: seen.append(h))
    assert run_main(["watch"], Bt(tmp_path))[0] == 0 and len(seen) == 1


def test_spawn_starts_bluetoothctl_with_a_pairing_agent_that_asks_for_nothing(monkeypatch):
    seen = {}
    monkeypatch.setattr(speaker.subprocess, "Popen", lambda cmd, **kw: seen.update(cmd=cmd, kw=kw) or "p")
    assert speaker.spawn_bluetoothctl() == "p" and seen["cmd"] == ["bluetoothctl", "--agent", "NoInputNoOutput"] and seen["kw"]["text"] is True


# ---- the doctor with a Bluetooth speaker ----

def test_a_bluetooth_sink_with_only_a_product_name_is_found_as_the_speaker(tmp_path):
    h = Bt(tmp_path)
    assert doctor.find_speaker(h, doctor._sinks(WPCTL_BT)) == (False, "77", "KiwiCo Speaker")
    assert doctor.fix_sound(h, tries=1, sleep=lambda s: None)[0] == "made KiwiCo Speaker the default output"


def test_the_doctor_adds_a_bluetooth_line_only_when_a_speaker_was_paired(tmp_path):
    h = Bt(tmp_path)
    assert "bluetooth" not in [c.name for c in doctor.run_all(h)]
    speaker.save(MAC, "KiwiCo Speaker", tmp_path)
    names = [c.name for c in doctor.run_all(h)]
    assert names.index("bluetooth") == names.index("sound") + 1


def test_the_bluetooth_line_says_connected_or_how_to_connect(tmp_path):
    c = doctor.check_bluetooth(Bt(tmp_path, connected=True), {"mac": MAC, "name": "KiwiCo Speaker"})
    assert (c.status, c.detail, c.fix) == ("ok", "KiwiCo Speaker is connected", "")
    c = doctor.check_bluetooth(Bt(tmp_path), {"mac": MAC, "name": "KiwiCo Speaker"})
    assert (c.status, c.detail, c.fix) == ("warn", "KiwiCo Speaker is not connected: is it switched on and close by?", "skywave-speaker connect")


# ---- the half-done states Codex found ----

def test_a_link_with_no_sound_output_yet_is_looked_at_again_in_fifteen_seconds_not_a_minute(tmp_path):
    speaker.save(MAC, "KiwiCo Speaker", tmp_path)
    h, state = Bt(tmp_path), {}
    h.sound_status = "Audio\n ├─ Sinks:\n │  *   48. Built-in Audio Digital Stereo (HDMI) [vol: 0.40]\n"     # BlueZ says connected; no output yet
    naps = []
    assert speaker.watch_step(h, state, 0, naps.append) == 15 and state["up"] is False and state["nosink"] == 1 and len(naps) == 5
    h.sound_status = WPCTL_BT                                              # WirePlumber caught up a few seconds later
    assert speaker.watch_step(h, state, 15, naps.append) == 15
    assert state["up"] is True and ["wpctl", "set-default", "77"] in h.cmds and state["nosink"] == 0


def test_a_connected_speaker_whose_audio_part_is_down_is_asked_to_connect_again_then_disconnected_and_connected_afresh(tmp_path):
    speaker.save(MAC, "KiwiCo Speaker", tmp_path)
    h, state, naps = Bt(tmp_path, connected=True), {}, []
    h.sound_status = "Audio\n ├─ Sinks:\n │  *   48. Built-in Audio Digital Stereo (HDMI) [vol: 0.40]\n"
    speaker.watch_step(h, state, 0, naps.append)
    assert ["bluetoothctl", "connect", MAC] not in h.cmds                  # the first look: already connected, nothing asked
    speaker.watch_step(h, state, 15, naps.append)
    assert ["bluetoothctl", "connect", MAC] in h.cmds                      # the next: asked again, which brings up the audio part
    for t in (30, 45):
        speaker.watch_step(h, state, t, naps.append)
    assert ["bluetoothctl", "disconnect", MAC] in h.cmds and state["nosink"] == 1


def test_the_connect_command_fails_plainly_when_the_sound_output_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor.time, "sleep", lambda s: None)
    speaker.save(MAC, "KiwiCo Speaker", tmp_path)
    h = Bt(tmp_path, connected=True)
    h.sound_status = "Audio\n ├─ Sinks:\n │  *   48. Built-in Audio Digital Stereo (HDMI) [vol: 0.40]\n"
    code, said = run_main(["connect"], h)
    assert code == 1 and "its sound output is not there" in said


def test_the_paired_speakers_output_wins_over_a_usb_headset_beside_it(tmp_path):
    both = """Audio
 ├─ Sinks:
 │  *   48. Built-in Audio Digital Stereo (HDMI) [vol: 0.40]
 │      52. USB Headset Analog Stereo           [vol: 0.50]
 │      77. KiwiCo Speaker                      [vol: 0.50]
"""
    h = Bt(tmp_path)
    sinks = doctor._sinks(both)
    assert doctor.find_speaker(h, sinks)[1] == "52"                       # nothing paired: the first speaker-like output
    assert doctor.find_speaker(h, sinks, MAC)[1] == "77"                  # the paired Bluetooth speaker is the one
    speaker.save(MAC, "KiwiCo Speaker", tmp_path)
    h.sound_status = both
    assert doctor.fix_sound(h, tries=1, sleep=lambda s: None)[0] == "made KiwiCo Speaker the default output"


def test_forget_keeps_the_speaker_remembered_when_bluez_would_not_remove_it(tmp_path):
    speaker.save(MAC, "KiwiCo Speaker", tmp_path)
    class Refuses(Bt):
        def run(self, cmd, timeout=10):
            return (1, "org.bluez.Error.Failed") if cmd[:2] == ["bluetoothctl", "remove"] else super().run(cmd, timeout)
    code, said = run_main(["forget"], Refuses(tmp_path))
    assert code == 1 and "still remembered" in said and speaker.load(tmp_path) is not None
    class Unknown(Bt):
        def run(self, cmd, timeout=10):
            return (1, f"Device {MAC} not available") if cmd[:2] == ["bluetoothctl", "remove"] else super().run(cmd, timeout)
    assert run_main(["forget"], Unknown(tmp_path))[0] == 0 and speaker.load(tmp_path) is None     # BlueZ never knew it: forget it


def test_only_one_watcher_runs_per_login(tmp_path):
    first = speaker.single_instance(tmp_path)
    assert first is not None and speaker.single_instance(tmp_path) is None
    first.close()
    again = speaker.single_instance(tmp_path)
    assert again is not None
    again.close()


def test_a_second_watch_command_says_so_and_does_not_start_another_loop(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(speaker, "watch", lambda h: seen.append(h))
    held = speaker.single_instance(tmp_path)
    code, said = run_main(["watch"], Bt(tmp_path))
    held.close()
    assert code == 0 and "already running" in said and seen == []


def test_keep_awake_says_so_when_wireplumber_would_not_restart(tmp_path):
    class NoRestart(Bt):
        def run(self, cmd, timeout=10):
            return (1, "Unit wireplumber.service is masked.") if cmd[:2] == ["systemctl", "--user"] else super().run(cmd, timeout)
    said = speaker.keep_awake(NoRestart(tmp_path), True, tmp_path / "wp")
    assert said.startswith("keep-awake on") and "WirePlumber would not restart (Unit wireplumber.service is masked.)" in said
    assert "applies at the next start" in said
