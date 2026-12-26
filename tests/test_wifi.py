"""Joining another Wi-Fi network from the grown-ups screen: what is asked of nmcli, what a failed join leaves behind,
that the networks the Pi remembers are never lost, and that the password never comes back out."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from skywave_center import doctor, play, server, wifi
from tests.test_play import gu, post, srv  # noqa: F401 (a fixture)

PERMS = "\n".join(f"org.freedesktop.NetworkManager.{p}:yes" for p in ("network-control", "settings.modify.system", "wifi.scan")) + "\n"
HOME, AWAY, CAFE, WORK = "Home Wi-Fi", "Grandparents' House", "Corner Cafe", "Office"


class Nm(doctor.Host):
    """A pretend NetworkManager: the Pi remembers `Home Wi-Fi` (and is on it), and can see a few networks.
    A network accepts only its own password. Every command is kept in `cmds`."""

    def __init__(self, perms=PERMS, nmcli_rc=0, online=True, cleans_up=False, kind="802-11-wireless"):
        self.port, self.data_dir = 8080, None
        self.perms, self.nmcli_rc, self.online = perms, nmcli_rc, online
        self.nets = {HOME: (78, "WPA2", "homepass1"), AWAY: (64, "WPA2 WPA3", "grandpa-wifi-1"), CAFE: (40, "--", None),
                     WORK: (52, "WPA2 802.1X", None), "Mixed: 5G": (30, "WPA2", "x" * 8)}
        self.profiles = [{"name": HOME, "uuid": "u-home", "ssid": HOME, "psk": "homepass1"}]
        self.up = "u-home"
        self.cmds, self.timeouts, self.urls, self.reachable_calls, self.extra_list = [], {}, [], 0, []
        self.fail_with, self.kind = None, kind                # kind: what `connection show` calls a Wi-Fi connection (it depends on the version)
        self.fail_show_once = self.fail_scan_once = False
        self.cleans_up = cleans_up                           # does nmcli remove the connection it made for a try that failed? (leaving it is the worst case)

    def run(self, cmd, timeout=10):
        self.cmds.append(cmd)
        self.timeouts[tuple(cmd)] = timeout
        assert cmd[0] == "nmcli", cmd
        if self.nmcli_rc:
            return self.nmcli_rc, "nmcli: command not found" if self.nmcli_rc == 127 else "Error: NetworkManager is not running."
        a = [x for x in cmd[1:] if x not in ("--wait", "30")]
        if a == ["-t", "general", "permissions"]:
            return 0, self.perms
        if a[:3] == ["-t", "-f", "NAME,UUID,TYPE"]:
            assert a[3:5] == ["connection", "show"] and a[5:] in ([], ["--active"]), cmd
            if self.fail_show_once and "--active" not in a:
                self.fail_show_once = False
                return 1, "Error: timeout"
            rows = [p for p in self.profiles if "--active" not in a or p["uuid"] == self.up]
            wired = [] if "--active" in a else ["Wired connection 1:u-eth:802-3-ethernet"]
            return 0, "\n".join([*(f"{p['name'].replace(':', chr(92) + ':')}:{p['uuid']}:{self.kind}" for p in rows), *wired])
        if a[:4] == ["-e", "no", "-g", "802-11-wireless.ssid"]:                    # as it is, with no \: escapes, and a line end
            assert a[4:6] == ["connection", "show"] and a[6] == "uuid" and len(a) == 8, cmd
            return 0, next(p["ssid"] for p in self.profiles if p["uuid"] == a[-1]) + "\n"
        if a[:5] == ["-s", "-e", "no", "-g", "802-11-wireless-security.psk"]:
            assert a[5:7] == ["connection", "show"] and a[7] == "uuid" and len(a) == 9, cmd
            return 0, (next(p["psk"] for p in self.profiles if p["uuid"] == a[-1]) or "") + "\n"
        if a[:2] == ["-t", "-f"] and "list" in a:
            assert a[2:6] == ["IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list"] and a[6] == "--rescan" and len(a) == 8, cmd
            if self.fail_scan_once and "yes" in a:
                self.fail_scan_once = False
                return 1, "Error: Scanning not allowed immediately following previous scan."
            on = next((p["ssid"] for p in self.profiles if p["uuid"] == self.up), None)
            rows = [f"{'*' if s == on else ' '}:{s.replace(':', chr(92) + ':')}:{sig}:{sec}" for s, (sig, sec, _) in self.nets.items()]
            return 0, "\n".join(["Warning: scanning again soon", *rows, " ::50:WPA2", *self.extra_list])
        if a == ["radio", "wifi", "on"]:
            return 0, ""
        if a[:3] == ["connection", "modify", "uuid"]:
            assert len(a) == 6 and a[4] == "wifi-sec.psk", cmd
            next(p for p in self.profiles if p["uuid"] == a[3])["psk"] = a[-1]
            return 0, ""
        if a[:3] == ["connection", "delete", "uuid"]:
            assert len(a) == 4, cmd
            self.profiles = [p for p in self.profiles if p["uuid"] != a[3]]
            return 0, "Connection deleted"
        if a[:3] == ["connection", "up", "uuid"]:
            assert len(a) == 4, cmd
            p = next(p for p in self.profiles if p["uuid"] == a[3])
            return self._activate(p)
        if a[:3] == ["device", "wifi", "connect"]:
            ssid = a[3]
            if ssid not in self.nets and "hidden" not in a:
                return 10, f"Error: No network with SSID '{ssid}' found."
            pw = a[a.index("password") + 1] if "password" in a else None
            p = {"name": ssid, "uuid": f"u-{len(self.profiles)}-{ssid}", "ssid": ssid, "psk": pw}
            self.profiles.append(p)                          # nmcli makes the connection first, then tries it
            rc, out = self._activate(p)
            if rc and self.cleans_up:
                self.profiles.remove(p)
            return rc, out
        raise AssertionError(cmd)

    def _activate(self, p):
        want = self.nets.get(p["ssid"], (0, "--", p["psk"]))[2]
        if self.fail_with in ("timeout", "once", "all") and not (self.fail_with == "timeout" and p["ssid"] == HOME):
            if self.fail_with == "once":
                self.fail_with = None
            self.up = None                                   # a failed activation leaves the device off the network it was on
            return 3, "Error: Connection activation failed: Timeout expired (30 seconds)"
        if want is not None and p["psk"] != want:
            self.up = None
            return 4, f"Error: Connection activation failed: (7) Secrets were required, but not provided. {p['psk'] or ''}"
        self.up = p["uuid"]
        return 0, "Connection successfully activated"

    def reachable(self, url, timeout=8):
        self.reachable_calls += 1
        self.urls.append((url, timeout))
        return self.online


def tried(h):
    """What was asked of nmcli to join something (not to look)."""
    return [c for c in h.cmds if ("connect" in c and "device" in c and "list" not in c) or ("connection" in c and "up" in c)]


def names(h):
    return {p["name"] for p in h.profiles}


# ---------- reading nmcli ----------

@pytest.mark.parametrize("line,fields", [
    ("*:Home:78:WPA2", ["*", "Home", "78", "WPA2"]),
    (r" :Mixed\: 5G:30:WPA2", [" ", "Mixed: 5G", "30", "WPA2"]),
    (r" :back\\slash:30:--", [" ", "back\\slash", "30", "--"]),
    (":::", ["", "", "", ""]), ("", [""]), ("trailing\\", ["trailing\\"]),
])
def test_terse_lines_are_split_at_unescaped_colons(line, fields):
    assert wifi.split(line) == fields


@pytest.mark.parametrize("security,kind", [
    ("--", "open"), ("", "open"), ("WPA2", "password"), ("WPA1 WPA2", "password"), ("WPA3", "password"), ("WPA2 WPA3", "password"),
    ("OWE", "open"), ("OWE-TM", "open"), ("OWE OWE-TM", "open"), ("OWE WPA2", "password"),
    ("WPA2 802.1X", "unsupported"), ("WPA3 802.1X", "unsupported"), ("WEP", "unsupported"), ("WEP WPA2", "unsupported"),
])
def test_what_each_kind_of_security_needs(security, kind):
    assert wifi.kind(security) == kind


def test_the_list_has_each_name_once_with_home_first_then_the_strongest():
    h = Nm()
    h.extra_list = [" :Corner Cafe:70:--", " :\u202ehidden-trick:80:WPA2"]       # a stronger copy of one name; a name with a control character
    got = wifi.state(h)
    assert got["supported"] and got["can"] and got["connected"] == HOME and got["saved"] == [HOME]
    assert [(n["ssid"], n["signal"]) for n in got["networks"]] == [(HOME, 78), (CAFE, 70), (AWAY, 64), (WORK, 52), ("Mixed: 5G", 30)]
    by = {n["ssid"]: n for n in got["networks"]}
    assert by[HOME]["in_use"] and by[HOME]["saved"] and not by[AWAY]["in_use"] and not by[AWAY]["saved"]
    assert [by[n]["kind"] for n in (CAFE, AWAY, WORK)] == ["open", "password", "unsupported"]       # a colon in a name survives, too


def test_a_remembered_network_in_range_comes_before_a_stronger_stranger():
    h = Nm()
    h.profiles.append({"name": WORK, "uuid": "u-work", "ssid": WORK, "psk": None})
    h.up = "u-work"
    assert [n["ssid"] for n in wifi.state(h)["networks"]][:3] == [WORK, HOME, AWAY]


@pytest.mark.parametrize("kind", ["802-11-wireless", "wifi"])
def test_a_wifi_connection_is_recognised_under_either_name_nmcli_uses(kind):
    h = Nm(kind=kind)
    got = wifi.state(h)
    assert got["saved"] == [HOME] and got["connected"] == HOME and got["networks"][0]["saved"]
    code, out = wifi.join(h, AWAY, "wrong-pass-1")                       # and the failed try is undone, home included
    assert code == 400 and names(h) == {HOME} and h.up == "u-home"


def test_a_name_with_a_colon_or_edge_spaces_is_matched_as_it_is():
    h = Nm()
    h.profiles.append({"name": "x", "uuid": "u-mixed", "ssid": " Mixed: 5G ", "psk": "x" * 8})
    assert wifi.saved(h)[1]["ssid"] == " Mixed: 5G "
    assert ["nmcli", "-e", "no", "-g", "802-11-wireless.ssid", "connection", "show", "uuid", "u-mixed"] in h.cmds


def test_a_scan_nmcli_refuses_still_shows_the_list():
    h = Nm()
    h.fail_scan_once = True
    got = wifi.state(h)
    assert [n["ssid"] for n in got["networks"]][:2] == [HOME, AWAY]
    assert [c[c.index("--rescan") + 1] for c in h.cmds if "--rescan" in c] == ["yes", "no"]
    h = Nm(nmcli_rc=0)
    h.fail_scan_once = True
    assert wifi.networks(h, [], rescan=False) and wifi.networks(h, [], rescan=True)           # (no retry needed when it works)


def test_the_pi_is_asked_to_look_again_only_when_a_grown_up_asks():
    h = Nm()
    wifi.state(h)
    wifi.state(h, rescan=False)
    scans = [c[c.index("--rescan") + 1] for c in h.cmds if "--rescan" in c]
    assert scans == ["yes", "no"]


def test_remembered_networks_are_matched_by_their_wifi_name_not_the_connection_name():
    h = Nm()
    h.profiles[0]["name"] = "Home 1"                                     # NetworkManager names a second connection "Home Wi-Fi 1"
    got = wifi.state(h)
    assert got["saved"] == [HOME] and got["connected"] == "Home 1" and got["networks"][0]["saved"]


@pytest.mark.parametrize("rc", [127, 8])
def test_a_pi_without_networkmanager_says_so_and_changes_nothing(rc):
    h = Nm(nmcli_rc=rc)
    assert wifi.state(h) == {"supported": False, "can": False, "connected": None, "saved": [], "networks": []}
    code, out = wifi.join(h, AWAY, "grandpa-wifi-1")
    assert code == 409 and "skywave-doctor" in out["error"]
    assert tried(h) == []


@pytest.mark.parametrize("value", ["auth", "no"])
def test_a_login_that_may_not_change_wifi_is_told_so_before_anything_is_tried(value):
    h = Nm(perms=PERMS.replace("settings.modify.system:yes", f"settings.modify.system:{value}"))
    got = wifi.state(h)
    assert got["supported"] and not got["can"] and got["networks"] == []             # no list: nothing could be joined anyway
    assert wifi.join(h, AWAY, "grandpa-wifi-1")[0] == 409
    assert tried(h) == []


# ---------- joining ----------

def test_joining_a_new_network_keeps_the_home_one_and_says_it_worked():
    h = Nm()
    code, out = wifi.join(h, AWAY, "grandpa-wifi-1", sleep=lambda s: None)
    assert code == 200 and out["say"] == f"Joined {AWAY}. The internet answers." and out["online"]
    assert names(h) == {HOME, AWAY}                                      # home is still remembered
    assert out["wifi"]["connected"] == AWAY and set(out["wifi"]["saved"]) == {HOME, AWAY}
    join = next(c for c in h.cmds if c[1:5] == ["--wait", "30", "device", "wifi"])
    assert join[5:] == ["connect", AWAY, "password", "grandpa-wifi-1"]
    assert not any(c[1:3] == ["connection", "delete"] for c in h.cmds)


def test_an_open_network_needs_no_password_and_a_hidden_one_is_asked_for_by_name():
    h = Nm()
    assert wifi.join(h, CAFE, None, sleep=lambda s: None)[0] == 200
    join = next(c for c in h.cmds if "connect" in c)
    assert join[-2:] == ["connect", CAFE] and "password" not in join and "hidden" not in join
    h2 = Nm()
    h2.nets["Secret"] = (0, "WPA2", "secret-pass")
    code, out = wifi.join(h2, "Secret", "secret-pass", hidden=True, sleep=lambda s: None)
    assert code == 200 and next(c for c in h2.cmds if "connect" in c)[-2:] == ["hidden", "yes"]


def test_a_wrong_password_leaves_everything_as_it_was_and_never_echoes_the_password():
    h = Nm()
    code, out = wifi.join(h, AWAY, "wrong-pass-1")
    assert code == 400 and out["error"] == f"Couldn't join {AWAY}. Is the password right?" and out["again"] is False
    assert "wrong-pass-1" not in json.dumps(out)
    assert names(h) == {HOME} and h.up == "u-home"                            # the failed try is gone and home is back on
    assert ["nmcli", "--wait", "30", "connection", "up", "uuid", "u-home"] in h.cmds
    assert not any(c[1:3] == ["connection", "delete"] and c[-1] == "u-home" for c in h.cmds)


@pytest.mark.parametrize("cleans_up", [False, True])
def test_a_try_that_times_out_leaves_no_connection_behind_whether_or_not_nmcli_cleans_up(cleans_up):
    h = Nm(cleans_up=cleans_up)
    h.fail_with = "timeout"
    code, out = wifi.join(h, AWAY, "grandpa-wifi-1")
    assert code == 400 and out["error"] == f"{AWAY} didn't answer in time. Try again, a little closer."
    assert names(h) == {HOME} and h.up == "u-home"
    deleted = [c for c in h.cmds if c[1:3] == ["connection", "delete"]]
    assert len(deleted) == (0 if cleans_up else 1) and all(c[-1] != "u-home" for c in deleted)       # the remembered home is never deleted


def test_a_network_that_cannot_be_seen_says_so():
    h = Nm()
    code, out = wifi.join(h, "Nowhere", "whatever-1")
    assert code == 400 and out["error"] == "Can't see Nowhere from here. Move closer, or check the name." and names(h) == {HOME}


def test_a_remembered_network_joins_with_the_password_it_already_has():
    h = Nm()
    wifi.join(h, AWAY, "grandpa-wifi-1", sleep=lambda s: None)
    wifi.join(h, HOME, None, sleep=lambda s: None)
    up = [c for c in h.cmds if c[3:5] == ["connection", "up"]][-1]
    assert up[-2:] == ["uuid", "u-home"] and h.up == "u-home"
    assert not any("device" in c and "connect" in c and HOME in c for c in h.cmds)    # no new connection, no password asked for


def test_a_new_password_for_a_remembered_network_replaces_the_old_one_not_adds_another():
    h = Nm()
    h.nets[HOME] = (78, "WPA2", "changed-pass")
    assert wifi.join(h, HOME, "homepass1")[0] == 400                                     # the old one no longer works
    code, out = wifi.join(h, HOME, "changed-pass", sleep=lambda s: None)
    assert code == 200 and len(h.profiles) == 1 and h.profiles[0]["psk"] == "changed-pass"


def test_a_mistyped_new_password_never_costs_the_remembered_one():
    h = Nm()
    code, out = wifi.join(h, HOME, "mistyped-pw")
    assert code == 400 and out["again"] is True
    assert h.profiles[0]["psk"] == "homepass1"                                           # the old password is back
    assert wifi.join(h, HOME, None, sleep=lambda s: None)[0] == 200 and h.up == "u-home"    # and it still joins by itself
    assert "mistyped-pw" not in json.dumps(out)


def test_a_failed_try_brings_back_what_was_up_even_when_it_was_the_network_tried():
    h = Nm()
    h.fail_with = "once"
    code, out = wifi.join(h, HOME, None)                                                 # home was up, and re-joining it fails once
    assert code == 400 and h.up == "u-home" and out["wifi"]["connected"] == HOME
    assert [c[-1] for c in h.cmds if c[3:5] == ["connection", "up"]] == ["u-home", "u-home"]


def test_when_home_cannot_be_got_back_the_screen_says_so_with_the_real_state():
    h = Nm()
    h.fail_with = "all"                                                                  # every activation fails, home's included
    code, out = wifi.join(h, AWAY, "grandpa-wifi-1")
    assert code == 400 and "couldn't get back on Home Wi-Fi" in out["error"] and out["wifi"]["connected"] is None
    assert names(h) == {HOME}


def test_a_connection_that_is_not_the_one_just_tried_is_never_deleted():
    h = Nm()
    real = h.run

    def run(cmd, timeout=10):
        if cmd[3:5] == ["device", "wifi"]:
            h.profiles.append({"name": "Somebody else's", "uuid": "u-other", "ssid": "Other Net", "psk": None})      # made by someone else meanwhile
        return real(cmd, timeout)

    h.run = run
    wifi.join(h, AWAY, "wrong-pass-1")
    assert names(h) == {HOME, "Somebody else's"}


def test_when_the_pi_cannot_say_what_it_remembers_nothing_is_changed():
    h = Nm()
    h.fail_show_once = True
    code, out = wifi.join(h, AWAY, "grandpa-wifi-1")
    assert code == 503 and "Try again" in out["error"] and tried(h) == [] and names(h) == {HOME}
    h = Nm()
    real = h.run
    calls = []

    def run(cmd, timeout=10):
        if cmd[3:5] == ["device", "wifi"]:
            h.fail_show_once = True                                                      # the look after the failed try fails
        calls.append(cmd)
        return real(cmd, timeout)

    h.run = run
    code, out = wifi.join(h, AWAY, "wrong-pass-1")
    assert code == 400 and not any(c[1:3] == ["connection", "delete"] for c in calls) and "u-home" in {p["uuid"] for p in h.profiles}


@pytest.mark.parametrize("ssid", ["aa:bb:cc:dd:ee:ff", "AA:BB:CC:DD:EE:FF"])
def test_a_name_that_looks_like_a_hardware_address_is_refused_because_nmcli_would_take_it_for_one(ssid):
    h = Nm()
    code, out = wifi.join(h, ssid, "grandpa-wifi-1")
    assert code == 400 and "hardware address" in out["error"] and h.cmds == []
    assert wifi.check_ssid("aa:bb:cc:dd:ee") is None and wifi.check_ssid("aa:bb:cc:dd:ee:ff:00") is None


def test_a_remembered_network_that_will_not_join_offers_to_type_its_password_again():
    h = Nm()
    wifi.join(h, AWAY, "grandpa-wifi-1", sleep=lambda s: None)
    h.nets[AWAY] = (64, "WPA2", "new-password")
    wifi.join(h, HOME, None, sleep=lambda s: None)
    code, out = wifi.join(h, AWAY, None)
    assert code == 400 and out["again"] is True and names(h) == {HOME, AWAY} and h.up == "u-home"        # still remembered, home back on


def test_a_secured_network_that_is_not_remembered_needs_a_password_and_work_networks_are_refused():
    h = Nm()
    code, out = wifi.join(h, AWAY, None)
    assert code == 400 and out["error"] == f"{AWAY} needs a password." and tried(h) == []
    code, out = wifi.join(h, WORK, "any-password")
    assert code == 400 and "user name" in out["error"] and tried(h) == []


@pytest.mark.parametrize("ssid", [None, "", 5, "-x", "a" * 33, "bad\nname", "tab\tname", "back\u202ewards", "zero\u200bwidth", "\u00e9" * 17])
def test_a_name_nmcli_cannot_be_given_is_refused_before_anything_runs(ssid):
    h = Nm()
    assert wifi.join(h, ssid, "grandpa-wifi-1")[0] == 400
    assert h.cmds == []


@pytest.mark.parametrize("password,ok", [
    ("short", False), ("1234567", False), ("12345678", True), ("x" * 63, True), ("x" * 64, False), ("ab" * 32, True), ("g" * 64, False),
    ("with space and Sym!bols#", True), ("bad\npass1", False), (5, False),
])
def test_a_password_is_eight_to_sixty_three_characters_or_sixty_four_hex_digits(password, ok):
    assert (wifi.check_password(password) is None) is ok


def test_the_password_is_hidden_even_when_nmcli_repeats_it():
    h = Nm()
    h.nets[AWAY] = (64, "WPA2", "right-pass-1")
    code, out = wifi.join(h, AWAY, "wrong-pass-9")                       # the fake's error text includes the password it was given
    assert "wrong-pass-9" not in json.dumps(out)


def test_when_the_internet_does_not_answer_it_is_said_after_a_few_tries():
    h, naps = Nm(online=False), []
    code, out = wifi.join(h, AWAY, "grandpa-wifi-1", sleep=naps.append)
    assert code == 200 and out["online"] is False and "didn't answer" in out["say"] and h.reachable_calls == 3 and naps == [3, 3, 3]
    assert out["wifi"]["connected"] == AWAY                                # it did join


def test_two_taps_never_join_twice_at_once(monkeypatch):
    import threading
    h, started, release, runs = Nm(), threading.Event(), threading.Event(), []
    real = h.run

    def slow(cmd, timeout=10):
        if cmd[3:5] == ["device", "wifi"]:
            runs.append(cmd)
            started.set()
            release.wait(5)
        return real(cmd, timeout)

    h.run = slow
    t = threading.Thread(target=wifi.join, args=(h, AWAY, "grandpa-wifi-1"), kwargs={"sleep": lambda s: None})
    t.start()
    started.wait(5)
    assert wifi.join(h, AWAY, "grandpa-wifi-1")[0] == 409                    # the second is told to wait
    assert wifi.grownup(h, {"do": "wifi"})[1]["wifi"]["networks"]            # a list still shows, without scanning: a scan can break a join
    assert [c for c in h.cmds if "--rescan" in c and "yes" in c] == []
    release.set()
    t.join(5)
    assert len(runs) == 1 and names(h) == {HOME, AWAY}


# ---------- exact words and exact commands (what a mutation would change without a test noticing) ----------

@pytest.mark.parametrize("ssid,words", [
    (None, "Pick a network."), ("", "Pick a network."), ("bad\u2028x", "Pick a network."), ("bad\u2029x", "Pick a network."),
    ("a" * 33, "A Wi-Fi name is at most 32 characters."), ("-x", "Names that start with a dash aren't supported here."),
    ("aa:bb:cc:dd:ee:ff", "Command Center can't join a network whose name looks like a hardware address."),
])
def test_why_a_name_is_refused_is_said_in_plain_words(ssid, words):
    assert wifi.check_ssid(ssid) == words
    assert wifi.check_ssid("a" * 32) is None and wifi.check_ssid("\u00e9" * 16) is None         # 32 bytes is allowed, 33 isn't


@pytest.mark.parametrize("password,words", [
    (5, "Type the password again."), ("bad\x7fpass1", "Type the password again."), ("short", "A Wi-Fi password is 8 to 63 characters."),
])
def test_why_a_password_is_refused_is_said_in_plain_words(password, words):
    assert wifi.check_password(password) == words
    assert wifi.check_password("ABCDEFabcdef" + "0123456789" * 5 + "ab") is None                 # 64 hex digits, either case


def test_a_backslash_before_the_last_character_still_escapes_it():
    assert wifi.split("ab\\:") == ["ab:"]


@pytest.mark.parametrize("out,words", [
    ("Error: No network with SSID 'X' found.", "Can't see X from here. Move closer, or check the name."),
    ("Error: Secrets were required", "Couldn't join X. Is the password right?"), ("Error: 802-1X failed", "Couldn't join X. Is the password right?"),
    ("Error: 4-Way handshake failed", "Couldn't join X. Is the password right?"), ("Supplicant said no", "Couldn't join X. Is the password right?"),
    ("Bad PASSWORD", "Couldn't join X. Is the password right?"), ("No Secrets", "Couldn't join X. Is the password right?"),
    ("Timeout expired", "X didn't answer in time. Try again, a little closer."), ("Request TIMED OUT", "X didn't answer in time. Try again, a little closer."),
    ("something else", "Couldn't join X. Try again."), ("", "Couldn't join X. Try again."),
])
def test_what_nmcli_said_becomes_words_for_a_person(out, words):
    assert wifi.explain(out, "X") == words


def test_what_it_asks_of_a_saved_connection_and_what_comes_back():
    h = Nm()
    h.profiles.append({"name": "Second", "uuid": "u-2", "ssid": "Café: \u00fc", "psk": None})
    assert wifi.saved(h) == [{"name": HOME, "uuid": "u-home", "ssid": HOME}, {"name": "Second", "uuid": "u-2", "ssid": "Café: \u00fc"}]
    assert wifi.active(h) == {"name": HOME, "uuid": "u-home"}
    h.up = None
    assert wifi.active(h) is None


def test_a_connection_whose_wifi_name_nmcli_cannot_give_is_known_by_its_own_name():
    class Odd(Nm):
        def run(self, cmd, timeout=10):
            if "802-11-wireless.ssid" in cmd:
                return 1, "garbage that must not be taken for a name"
            return super().run(cmd, timeout)
    assert wifi.saved(Odd())[0]["ssid"] == HOME


def test_a_failed_listing_of_the_active_connection_means_none_is_active_and_a_short_line_is_skipped():
    class Odd(Nm):
        def run(self, cmd, timeout=10):
            if "--active" in cmd:
                return (1, f"{HOME}:u-home:802-11-wireless") if self.fail_show_once else (0, f"short:{HOME}\n{HOME}:u-home:{self.kind}")
            return super().run(cmd, timeout)
    h = Odd()
    h.fail_show_once = True
    assert wifi.active(h) is None
    h.fail_show_once = False
    assert wifi.active(h) == {"name": HOME, "uuid": "u-home"}


def test_the_list_keeps_the_strongest_copy_the_first_of_a_tie_and_in_use_from_any_copy():
    h = Nm()
    h.extra_list = [" :Dup:50:WPA2", "*:Dup:70:WPA2", " :Dup2:70:WPA2", "*:Dup2:40:WPA2", " :Tie:50:WPA2", " :Tie:50:--", " :Loud:140:--",
                    " :_x:20:--", " :a:20:--", " :B:20:--"]
    h.profiles = [{"name": "x", "uuid": "u-x", "ssid": "Dup", "psk": None}]
    h.up = None
    by = {n["ssid"]: n for n in wifi.state(h)["networks"]}
    assert (by["Dup"]["signal"], by["Dup"]["in_use"]) == (70, True)
    assert (by["Dup2"]["signal"], by["Dup2"]["in_use"]) == (70, True)
    assert (by["Tie"]["kind"], by["Loud"]["signal"]) == ("password", 100)
    assert not by[HOME]["in_use"] and not by[CAFE]["in_use"]
    low = [n["ssid"] for n in wifi.state(h)["networks"] if n["signal"] == 20]
    assert low == ["_x", "a", "B"]                                                      # same strength: by name, upper and lower case alike


def test_the_pi_is_given_time_to_scan_and_the_list_is_capped():
    h = Nm()
    h.extra_list = [f" :Net {i:02d}:{20 + i}:WPA2" for i in range(40)]
    got = wifi.state(h)
    assert len(got["networks"]) == wifi.MAX_LISTED
    assert {t for c, t in h.timeouts.items() if "list" in c} == {25}


def test_a_join_gives_nmcli_time_and_then_a_little_more_and_never_scans_again():
    h = Nm()
    code, out = wifi.join(h, AWAY, "grandpa-wifi-1", sleep=lambda s: None)
    assert out["ok"] is True and code == 200
    assert {t for c, t in h.timeouts.items() if "connect" in c} == {wifi.JOIN_SECONDS + 20}
    assert [c for c in h.cmds if "--rescan" in c and "yes" in c] == []                  # not before, not after (the answer shows what it saw)
    assert h.urls == [(wifi.ONLINE_URL, 6)]
    h = Nm()
    wifi.join(h, AWAY, "wrong-pass-1")
    assert {t for c, t in h.timeouts.items() if c[-2] == "uuid" and "up" in c} == {wifi.JOIN_SECONDS + 20}
    assert [c for c in h.cmds if "--rescan" in c and "yes" in c] == []


def test_a_failed_try_from_off_the_network_does_not_try_to_bring_anything_back():
    h = Nm()
    h.up = None                                                                         # the Pi wasn't on Wi-Fi at all
    code, out = wifi.join(h, AWAY, "wrong-pass-1")
    assert code == 400 and out["error"] == f"Couldn't join {AWAY}. Is the password right?" and out["wifi"]["connected"] is None
    assert not any(c[3:5] == ["connection", "up"] for c in h.cmds) and names(h) == {HOME}


def test_a_try_that_changed_nothing_does_not_touch_the_connection_that_is_still_up():
    h = Nm()
    code, out = wifi.join(h, "Nowhere", "whatever-1")                                   # nmcli never left home
    assert code == 400 and h.up == "u-home" and not any(c[3:5] == ["connection", "up"] for c in h.cmds)


def test_a_new_password_is_written_once_by_its_property_and_the_old_one_is_put_back_as_it_was():
    h = Nm()
    h.profiles[0]["psk"] = " spaced pass "                                              # edges count
    code, out = wifi.join(h, HOME, "mistyped-pw")
    assert code == 400 and h.profiles[0]["psk"] == " spaced pass "
    writes = [c[-1] for c in h.cmds if c[1:3] == ["connection", "modify"]]
    assert writes == ["mistyped-pw", " spaced pass "]
    assert wifi.join(Nm(), HOME, "mistyped-pw")[1]["again"] is True


def test_nothing_is_put_back_when_there_was_no_password_to_put_back():
    h = Nm()
    h.profiles[0]["psk"] = None
    wifi.join(h, HOME, "mistyped-pw")
    assert [c[-1] for c in h.cmds if c[1:3] == ["connection", "modify"]] == ["mistyped-pw"]


def test_the_words_of_a_busy_pi_and_of_a_login_that_may_not():
    h = Nm()
    assert wifi.join(h, AWAY, "grandpa-wifi-1")[0] == 200
    wifi._one_change.acquire()
    try:
        assert wifi.join(h, AWAY, "grandpa-wifi-1") == (409, {"error": "Wi-Fi is changing right now. Wait a moment, then look again."})
    finally:
        wifi._one_change.release()
    h = Nm(perms=PERMS.replace("network-control:yes", "network-control:no"))
    assert wifi.join(h, AWAY, "grandpa-wifi-1") == (409, {"error": "This Pi won't let Command Center change Wi-Fi. Run skywave-doctor over SSH."})
    assert wifi.join(Nm(), "", None) == (400, {"error": "Pick a network."})


def test_the_screens_route_reads_its_flags_strictly():
    h = Nm()
    assert wifi.grownup(h, {"do": "wifi"})[1]["ok"] is True
    wifi.grownup(h, {"do": "wifi", "rescan": False})
    wifi.grownup(h, {"do": "wifi", "rescan": True})
    wifi.grownup(h, {"do": "wifi", "rescan": "no"})                                       # only a real False skips the scan
    assert [c[c.index("--rescan") + 1] for c in h.cmds if "--rescan" in c] == ["yes", "no", "yes", "yes"]
    for hidden, asked in ((True, True), (False, False), ("yes", False), (1, False), (None, False)):
        h = Nm()
        h.nets["Secret"] = (0, "WPA2", "secret-pass")
        wifi.grownup(h, {"do": "wifi-join", "ssid": "Secret", "password": "secret-pass", "hidden": hidden})
        assert any(c[-2:] == ["hidden", "yes"] for c in h.cmds) is asked, hidden
    h = Nm()
    wifi._one_change.acquire()
    try:
        wifi.grownup(h, {"do": "wifi"})
    finally:
        wifi._one_change.release()
    assert [c[c.index("--rescan") + 1] for c in h.cmds if "--rescan" in c] == ["no"]    # a join under way is never scanned over
    assert wifi.grownup(Nm(), {"do": "wifi-join", "ssid": "Corner Cafe"})[1]["ok"] is True
    assert wifi.grownup(Nm(), {"do": "wifi-join", "ssid": "Corner Cafe", "password": ""})[1]["ok"] is True


def test_the_internet_is_asked_for_by_its_address_with_a_short_wait():
    h = Nm()
    wifi.join(h, AWAY, "grandpa-wifi-1", sleep=lambda s: None)
    assert h.urls == [(wifi.ONLINE_URL, 6)] and wifi.ONLINE_URL.startswith("https://")


def test_the_sorted_list_puts_in_use_then_remembered_then_strongest():
    h = Nm()
    h.profiles.append({"name": CAFE, "uuid": "u-cafe", "ssid": CAFE, "psk": None})
    order = [n["ssid"] for n in wifi.state(h)["networks"]]
    assert order[:3] == [HOME, CAFE, AWAY]



# Mutants that stay alive on purpose (tools/mutation.py wifi): changes that cannot change what anything does.
#   kind: "" for open (an empty list of words is "open" anyway). join: acquire(blocking=None) is "don't wait" too; rescan=None
#   is rescan=False; the starting value of `out` and `online` is always overwritten before it is read; the "…" that stands in
#   for a password in nmcli's text is never shown; `active(h) if was or True` only reads what isn't used when nothing was on.
#   DemoHost: the made-up Pi of demo mode, judged by the browser tests that read its answers, not by these.

def test_a_name_or_password_ending_in_an_x_is_kept_whole():
    h = Nm()
    h.profiles[0].update(ssid="WaX", psk="old-passX")
    h.nets["WaX"] = (50, "WPA2", "old-passX")
    assert wifi.saved(h)[0]["ssid"] == "WaX"
    wifi.join(h, "WaX", "mistyped-X")
    assert h.profiles[0]["psk"] == "old-passX"


class ListFails(Nm):
    def run(self, cmd, timeout=10):
        if "list" in cmd and "device" in cmd:
            self.cmds.append(cmd)
            return 1, " :Ghost:50:WPA2\n *:Ghost2:60:--"
        return super().run(cmd, timeout)


def test_a_list_nmcli_could_not_give_shows_nothing_and_is_asked_for_again_without_a_scan_only_once():
    h = ListFails()
    assert wifi.networks(h, [], rescan=True) == []
    assert [c[c.index("--rescan") + 1] for c in h.cmds if "--rescan" in c] == ["yes", "no"]
    h = ListFails()
    assert wifi.networks(h, [], rescan=False) == []
    assert [c[c.index("--rescan") + 1] for c in h.cmds if "--rescan" in c] == ["no"]


def test_a_weaker_copy_in_use_makes_the_stronger_one_in_use_too():
    h = Nm()
    h.extra_list = ["*:Dup:40:WPA2", " :Dup:70:WPA2"]
    by = {n["ssid"]: n for n in wifi.state(h)["networks"]}
    assert (by["Dup"]["signal"], by["Dup"]["in_use"]) == (70, True)


def test_the_words_of_every_refusal_come_back_under_error():
    h = Nm()
    assert wifi.join(h, AWAY, "short") == (400, {"error": "A Wi-Fi password is 8 to 63 characters."})
    assert wifi.join(h, AWAY, "bad\npass1") == (400, {"error": "Type the password again."})
    h.fail_show_once = True
    assert wifi.join(h, AWAY, "grandpa-wifi-1") == (503, {"error": "Couldn't read this Pi's Wi-Fi. Try again in a moment."})


def test_when_the_internet_does_not_answer_the_words_say_how_to_go_on():
    code, out = wifi.join(Nm(online=False), AWAY, "grandpa-wifi-1", sleep=lambda s: None)
    assert out["say"] == f"Joined {AWAY}. The internet didn't answer yet. Give it a minute, then check again."


# ---------- the screen's route ----------

@pytest.fixture
def pretend(monkeypatch):
    """The grown-ups screen in a demo asks a pretend Pi: the real machine is never touched."""
    server.demo_reset()
    yield
    server.demo_reset()


def test_wifi_needs_the_grown_up_pin(srv, pretend):  # noqa: F811
    for do in ("wifi", "wifi-join"):
        assert post(srv, "/api/grownup", {"pin": "0000", "do": do, "ssid": "Grandparents", "password": "grandparents"})[0] == 403
    assert wifi.host().saved == [("Home Wi-Fi", "uuid-home")]


def test_a_demo_never_runs_nmcli(srv, pretend, monkeypatch):  # noqa: F811
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail(f"ran {a}"))
    code, out = gu(srv, do="wifi")
    assert code == 200 and out["wifi"]["connected"] == "Home Wi-Fi" and {n["ssid"] for n in out["wifi"]["networks"]} >= {"Home Wi-Fi", "Grandparents"}
    assert gu(srv, do="wifi-join", ssid="Grandparents", password="nope-nope")[0] == 400
    code, out = gu(srv, do="wifi-join", ssid="Grandparents", password="grandparents")
    assert code == 200 and out["wifi"]["connected"] == "Grandparents" and out["wifi"]["saved"] == ["Home Wi-Fi", "Grandparents"]
    server.demo_reset()
    assert gu(srv, do="wifi")[1]["wifi"]["connected"] == "Home Wi-Fi"            # a demo reset puts the pretend Pi back


def test_the_route_refuses_what_is_not_json_or_not_asked_properly(srv, pretend):  # noqa: F811
    assert post(srv, "/api/grownup", b"do=wifi", {"Content-Type": "text/plain"})[0] == 400
    assert gu(srv, do="wifi-join")[0] == 400 and gu(srv, do="wifi-join", ssid=["a"], password="grandparents")[0] == 400
    assert gu(srv, do="wifi-join", ssid="Grandparents", password=["x"])[0] == 400


def test_a_join_does_not_hold_up_the_alarm_or_other_screens(srv, pretend, monkeypatch):  # noqa: F811
    import threading
    started, release = threading.Event(), threading.Event()
    real = wifi.join

    def slow(*a, **k):
        started.set()
        release.wait(5)
        return real(*a, **k)

    monkeypatch.setattr(wifi, "join", slow)
    t = threading.Thread(target=gu, args=(srv,), kwargs={"do": "wifi-join", "ssid": "Grandparents", "password": "grandparents"})
    t.start()
    started.wait(5)
    assert post(srv, "/api/alarm/silence", {})[0] == 200 and gu(srv, do="summary")[0] == 200
    release.set()
    t.join(5)


def test_the_real_host_is_used_outside_a_demo(monkeypatch):
    monkeypatch.delenv("SKYWAVE_DEMO", raising=False)
    assert type(wifi.host()) is doctor.Host
    monkeypatch.setenv("SKYWAVE_DEMO", "1")
    assert isinstance(wifi.host(), wifi.DemoHost) and wifi.host() is wifi.host()


ROOT = Path(__file__).resolve().parents[1]
RULE = ROOT / "deploy" / "polkit" / "50-skywave-wifi.rules"
ACTIONS = ["org.freedesktop.NetworkManager.settings.modify.system", "org.freedesktop.NetworkManager.network-control", "org.freedesktop.NetworkManager.wifi.scan"]


def decide(user, action, tmp_path):
    """What polkit would answer: runs the rule (with the login filled in) in node against a pretend polkit."""
    rule = tmp_path / "rule.js"
    rule.write_text(RULE.read_text().replace("@USER@", "skywave"))
    js = ('const rules=[];global.polkit={Result:{YES:"yes",NO:"no"},addRule:f=>rules.push(f)};require(process.argv[1]);'
          'const [u,a]=process.argv.slice(2);for(const f of rules){const r=f({id:a},{user:u});if(r!==undefined){console.log(r);process.exit()}}console.log("undecided")')
    return subprocess.run(["node", "-e", js, str(rule), user, action], capture_output=True, text=True, timeout=20).stdout.strip()


@pytest.mark.skipif(not shutil.which("node"), reason="node runs the polkit rule")
def test_the_polkit_rule_lets_only_the_install_login_do_only_what_the_wifi_screen_does(tmp_path):
    for a in ACTIONS:
        assert decide("skywave", a, tmp_path) == "yes" and decide("someone", a, tmp_path) == "undecided"
    for other in ("org.freedesktop.NetworkManager.enable-disable-wifi", "org.freedesktop.NetworkManager.enable-disable-network",
                  "org.freedesktop.NetworkManager.settings.modify.global-dns", "org.freedesktop.NetworkManager.reload", "org.freedesktop.login1.reboot"):
        assert decide("skywave", other, tmp_path) == "undecided"
    assert decide("skywave2", ACTIONS[0], tmp_path) == "undecided"                   # the name must match whole
    assert re.findall(r'"(org\.freedesktop\.[^"]+)"', RULE.read_text()) == ACTIONS      # nothing is named that is not listed here


def run_allow_wifi(tmp_path, user="skywave", nmcli=True, rules_dir=True, old=None):
    """install.sh's allow_wifi on its own, against a pretend release folder and /etc/polkit-1/rules.d."""
    func = subprocess.run(["sed", "-n", "/^allow_wifi() {/,/^}/p", str(ROOT / "deploy" / "install.sh")], capture_output=True, text=True).stdout
    assert func.startswith("allow_wifi() {")
    rel, rules, bin_ = tmp_path / "rel", tmp_path / "rules.d", tmp_path / "bin"
    (rel / "deploy" / "polkit").mkdir(parents=True)
    shutil.copy(RULE, rel / "deploy" / "polkit")
    bin_.mkdir()
    if nmcli:
        (bin_ / "nmcli").write_text("#!/bin/sh\n")
        (bin_ / "nmcli").chmod(0o755)
    if rules_dir:
        rules.mkdir()
        if old:
            (rules / "50-skywave-wifi.rules").write_text(old)             # what an earlier install for another login left
    script = f'note() {{ echo "NOTE $*"; }}\nREL={rel}\nTARGET_USER={user!r}\n{func}\nallow_wifi\n'
    got = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30,
                         env={"PATH": f"{bin_}:/usr/bin:/bin", "SKYWAVE_POLKIT": str(rules)})
    return got, rules / "50-skywave-wifi.rules"


def test_the_installer_writes_the_rule_for_its_login_and_only_where_networkmanager_is(tmp_path):
    got, rule = run_allow_wifi(tmp_path)
    assert got.returncode == 0 and rule.read_text() == RULE.read_text().replace("@USER@", "skywave") and rule.stat().st_mode & 0o777 == 0o644
    assert not list(rule.parent.glob("*.new"))
    assert run_allow_wifi(tmp_path / "a", nmcli=False)[1].exists() is False and run_allow_wifi(tmp_path / "b", rules_dir=False)[0].returncode == 0


@pytest.mark.parametrize("user", ["", "-x", 'a"b', "a b", "a|b", "Ünï", "a;rm"])
def test_a_login_name_that_could_change_the_rule_gets_no_rule(tmp_path, user):
    got, rule = run_allow_wifi(tmp_path, user=user)
    assert got.returncode == 0 and not rule.exists() and "will not be allowed" in got.stdout


def test_the_rule_is_part_of_the_release_the_installer_unpacks_and_removed_with_it():
    from tools import make_bundle
    assert "deploy/polkit/50-skywave-wifi.rules" in make_bundle.release_files(ROOT, untracked=True)
    text = (ROOT / "deploy" / "install.sh").read_text()
    assert "$REL/deploy/polkit/50-skywave-wifi.rules" in text and text.count("50-skywave-wifi.rules") >= 3 and "\nallow_wifi\n" in text


def test_a_rule_left_for_another_login_is_removed_when_this_run_gives_none(tmp_path):
    for n, user in enumerate(("", 'a"b')):
        got, rule = run_allow_wifi(tmp_path / str(n), user=user, old="for olduser")
        assert got.returncode == 0 and not rule.exists()
    got, rule = run_allow_wifi(tmp_path / "new", user="skywave", old="for olduser")
    assert rule.read_text() == RULE.read_text().replace("@USER@", "skywave")                  # a good run replaces it
