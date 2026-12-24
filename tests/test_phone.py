"""The alarm's message, and a grown-up's note from their phone: what gets in, what can't, and when it shows."""
import http.client
import json
import os
import stat
from datetime import timedelta

import pytest

from skywave_center import phone, play, server, setup
from skywave_center.config import MESSAGE_MAX, Alarm, Settings, clean
from tests.test_server_and_screens import request, srv  # noqa: F401 (a fixture)

FAMILY = "👨\u200d👩\u200d👧"


@pytest.fixture
def door(tmp_path):
    d = phone.Door(phone.Notes(tmp_path / "phone.json"), lambda: "Fri 7:00 AM", everyone=False, port=0)
    yield d
    d.close()


def ask(door, method="GET", path="/api/note", key=None, body=None, host=None):
    c = http.client.HTTPConnection("127.0.0.1", door.port, timeout=10)
    headers = {"X-Skywave-Key": door.notes.key if key is None else key} | ({"Host": host} if host else {})
    c.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, (json.loads(data) if "json" in r.getheader("Content-Type") else data), r


# ---------- words ----------

@pytest.mark.parametrize("raw,kept", [
    ("  Soccer   today! ", "Soccer today!"), ("one\ntwo\r\n\tthree", "one two three"), ("", ""),
    ("a\u202eb\x00c\u200b", "abc"), (f"Love, us {FAMILY} 🎄", f"Love, us {FAMILY} 🎄"), ("<b>hi</b>", "<b>hi</b>"),
])
def test_clean_keeps_words_and_drops_tricks(raw, kept):
    assert clean(raw, 60) == kept


@pytest.mark.parametrize("raw", [None, 5, ["a"], "x" * 61, " " * 1000])
def test_clean_refuses(raw):
    assert clean(raw, 60) is None


# ---------- the alarm's own message ----------

def alarm(**kw):
    return {"id": 1, "enabled": True, "time": "07:00", "days": ["mon"], "glow_minutes": 10, "sound": "chimes"} | kw


def test_each_alarm_has_its_own_message():
    s = setup.apply_alarm(Settings(), {"alarms": [alarm(message="  Library day! "), alarm(id=2, message="Sleep in")]})
    assert [a.message for a in s.alarms] == ["Library day!", "Sleep in"]
    assert setup.apply_alarm(s, {"alarms": [alarm(), alarm(id=2, message="")]}).alarms[0].message == "Library day!"     # not sent: kept
    assert setup.apply_alarm(s, {"alarms": [alarm(message="")]}).alarms[0].message == ""
    with pytest.raises(setup.SetupError, match="up to 60"):
        setup.apply_alarm(s, {"alarms": [alarm(message="x" * (MESSAGE_MAX + 1))]})


def test_a_message_survives_a_restart_and_a_damaged_one_does_not_stop_the_alarm(tmp_path):
    f = tmp_path / "settings.json"
    Settings(alarms=[Alarm(message=f"Hi {FAMILY}")], window="SW").save(f)
    s = Settings.load(f)
    assert (s.alarms[0].message, s.window) == (f"Hi {FAMILY}", "SW")
    raw = json.loads(f.read_text())
    raw["alarms"][0]["message"], raw["window"] = 7, "up"
    f.write_text(json.dumps(raw))
    s = Settings.load(f)
    assert (s.alarms[0].message, s.alarms[0].time, s.window) == ("", "07:00", "")


# ---------- the note ----------

def test_a_note_waits_through_a_power_cut_is_private_and_is_taken_once(tmp_path):
    f = tmp_path / "data" / "phone.json"
    n = phone.Notes(f)
    key = n.new_key()
    n.write("Pancakes!")
    again = phone.Notes(f)
    assert (again.key, again.note) == (key, "Pancakes!") and stat.S_IMODE(f.stat().st_mode) == 0o600
    assert again.show("1:2026-12-25") == again.show("1:2026-12-25") == "Pancakes!"        # all through that ring
    after = phone.Notes(saved(again).path)                                                              # and through a power cut in it
    assert after.note == "" and after.show("1:2026-12-25") == "Pancakes!"
    assert after.show("1:2026-12-26") == "" and phone.Notes(saved(after).path).show("1:2026-12-25") == ""   # nobody silenced it: still once
    assert os.listdir(f.parent) == ["phone.json"]


def test_a_note_written_while_it_rings_waits_for_the_next_ring(tmp_path):
    n = phone.Notes(tmp_path / "phone.json")
    n.write("Today's")
    assert n.show("1:2026-12-25") == "Today's"
    n.write("Tomorrow's")
    assert n.show("1:2026-12-25") == "Today's" and n.note == "Tomorrow's"
    assert n.show("1:2026-12-26") == "Tomorrow's" and n.note == ""


def test_a_note_written_during_a_ring_that_had_none_shows_in_it(tmp_path):
    n = phone.Notes(tmp_path / "phone.json")
    assert n.show("1:2026-12-25") == ""
    n.write("Quick, before you get up")
    assert n.show("1:2026-12-25") == "Quick, before you get up"


@pytest.mark.parametrize("text", ["", "{", "[]", "7", "[" * 100_000, '{"key": 5, "note": ["x"]}'])
def test_a_damaged_file_means_off_and_no_note(tmp_path, text):
    f = tmp_path / "phone.json"
    f.write_text(text)
    n = phone.Notes(f)
    assert (n.key, n.note) == ("", "") and not n.opens("") and not n.opens(None)


def test_a_full_disk_cannot_stop_the_alarm_being_silenced(tmp_path, monkeypatch):
    n = phone.Notes(tmp_path / "phone.json")
    n.write("Hi")
    monkeypatch.setattr(phone.os, "open", lambda *a, **k: (_ for _ in ()).throw(OSError("full")))
    assert n.show("1:2026-12-25") == n.show("1:2026-12-25") == "Hi" and n.show("1:2026-12-26") == ""
    with pytest.raises(OSError):
        n.write("Not saved")
    assert n.note == ""                                 # the phone was told so


def test_a_note_that_could_not_be_saved_never_takes_the_place_of_one_that_was(tmp_path, monkeypatch):
    """The alarm rings while the new note is being saved, and then the save fails."""
    n = phone.Notes(tmp_path / "phone.json")
    n.write("Old")
    shown = []

    def failing(*a, **k):
        shown.append(n.show("ring"))
        raise OSError("full")
    monkeypatch.setattr(phone.os, "open", failing)
    monkeypatch.setattr(n, "_save_soon", lambda: None)
    with pytest.raises(OSError):
        n.write("New")
    assert shown == ["Old"] and n.note == ""


def test_no_thread_to_spare_means_no_phone_notes_and_off_still_works(tmp_path, monkeypatch):
    d = phone.Door(phone.Notes(tmp_path / "phone.json"), lambda: None, everyone=False, port=0)
    with monkeypatch.context() as m:
        m.setattr(phone.threading.Thread, "start", lambda self: (_ for _ in ()).throw(RuntimeError("can't start new thread")))
        assert phone.grownup(d, "phone-on")[0] == 500 and not d.is_open
    assert phone.grownup(d, "phone-off")[0] == 200                # this used to wait for ever


def saved(n):
    """Wait for a save that's under way in the background."""
    import time
    for _ in range(100):
        with n._disk:
            if json.loads(n.path.read_text()) == n._data:
                return n
        time.sleep(.02)
    raise AssertionError("never saved")


def test_a_stuck_disk_cannot_hold_up_the_alarm(tmp_path):
    n = phone.Notes(tmp_path / "phone.json")
    n.write("Hi")
    with n._disk:                                       # a save that never finishes
        assert n.show("a") == "Hi"
        n.done()
        assert n.show("a") == ""


def test_a_note_does_not_come_back_when_the_alarm_is_moved_later(tmp_path):
    n = phone.Notes(tmp_path / "phone.json")
    n.write("Once")
    assert n.show("1:2026-12-25:07:00") == "Once"
    n.done()
    assert n.show("1:2026-12-25:08:00") == "" and n.show("1:2026-12-25:07:00") == ""


def test_a_phone_cut_off_while_sending_does_not_get_its_note_in(tmp_path):
    n = phone.Notes(tmp_path / "phone.json")
    old = n.new_key()
    n.write("Good")
    n.new_key()
    assert n.write("Late", old) is False and n.note == "Good"
    n.off()
    assert n.write("Later", old) is False and n.write("x", "") is False and n.note == "Good"


# ---------- the phones' door ----------

def test_the_door_is_shut_until_a_grown_up_opens_it_and_shut_again_after(door):
    assert phone.state(door) == {"on": False, "url": None, "qr": None}
    code, out = phone.grownup(door, "phone-on")
    assert code == 200 and out["phone"]["on"] and out["phone"]["qr"].startswith("<svg") and "viewBox" in out["phone"]["qr"]
    assert door.notes.key not in out["phone"]["url"]                    # the key is only in the picture
    assert ask(door)[0] == 200
    door.notes.write("Waiting")
    assert phone.grownup(door, "phone-off")[1]["phone"]["on"] is False
    with pytest.raises(OSError):
        ask(door)
    assert door.notes.note == "Waiting"                                 # it was written: it still shows


def test_the_qr_code_holds_the_address_and_the_key(door, monkeypatch):
    import segno
    made = []
    real = segno.make
    monkeypatch.setattr(segno, "make", lambda text, **k: made.append(text) or real(text, **k))
    phone.grownup(door, "phone-on")
    assert made == [f"http://127.0.0.1:{door.port}/#{door.notes.key}"] and len(door.notes.key) >= 20


def test_a_phone_writes_reads_and_takes_back_a_note(door):
    phone.grownup(door, "phone-on")
    assert ask(door)[1] == {"note": "", "next": "Fri 7:00 AM", "max": 160}
    assert ask(door, "POST", body={"note": " See you\nat breakfast 🎄 "})[1]["note"] == "See you at breakfast 🎄"
    assert ask(door)[1]["note"] == door.notes.note == "See you at breakfast 🎄"
    assert ask(door, "POST", body={"note": ""})[1]["note"] == ""


@pytest.mark.parametrize("body", [None, {}, [], {"note": 5}, {"note": "x" * 161}, {"note": "x" * 9000}])
def test_a_bad_note_changes_nothing(door, body):
    phone.grownup(door, "phone-on")
    door.notes.write("Keep me")
    assert ask(door, "POST", body=body)[0] == 400 and door.notes.note == "Keep me"


def test_without_the_right_key_nothing_is_read_or_written(door):
    phone.grownup(door, "phone-on")
    door.notes.write("Secret")
    old = door.notes.key
    for key in ("", "wrong", old[:-1], old + "x", "é"):
        for method, body in (("GET", None), ("POST", {"note": "Mine now"})):
            code, out, _ = ask(door, method, key=key.encode().decode("latin-1"), body=body)
            assert code == 403 and "Secret" not in json.dumps(out)
    phone.grownup(door, "phone-new")
    assert ask(door, key=old)[0] == 403 and ask(door)[0] == 200 and door.notes.note == "Secret"


@pytest.mark.parametrize("host,ok", [("192.168.1.20:8081", True), ("skywave.local:8081", True), ("[fe80::1]:8081", True),
                                     ("evil.test", False), ("evil.test:8081", False), ("192.168.1.20.evil.test", False), ("local", False)])
def test_a_web_page_cannot_reach_it_with_a_dns_trick(door, host, ok):
    phone.grownup(door, "phone-on")
    assert (ask(door, host=host)[0] == 200) is ok


@pytest.mark.parametrize("path", ["/api/settings", "/api/status", "/api/sky", "/api/grownup", "/index.html", "/app.js", "/../config.py", "/api/note/"])
def test_the_door_leads_nowhere_else(door, path):
    phone.grownup(door, "phone-on")
    assert ask(door, path=path)[0] == 404 and ask(door, "POST", path, body={"note": "x"})[0] == 404


def test_the_page_itself_has_no_secrets_and_no_outside_links(door):
    phone.grownup(door, "phone-on")
    code, page, r = ask(door, path="/", key="")
    assert code == 200 and door.notes.key.encode() not in page and b"http://" not in page and b"https://" not in page
    assert "default-src 'none'" in r.getheader("Content-Security-Policy") and r.getheader("Cache-Control") == "no-store"


def test_a_flood_of_connections_is_turned_away_and_the_door_works_after(door, monkeypatch):
    import socket
    import threading
    import time
    monkeypatch.setattr(phone.Handler, "timeout", 1)
    phone.grownup(door, "phone-on")
    before = threading.active_count()
    idle = [socket.create_connection(("127.0.0.1", door.port), timeout=5) for _ in range(60)]
    time.sleep(.3)
    assert threading.active_count() - before <= phone.FewAtOnce.MOST
    for s in idle:
        s.close()
    time.sleep(1.5)
    assert ask(door)[0] == 200


def test_a_busy_port_is_said_in_words(door):
    phone.grownup(door, "phone-on")
    other = phone.Door(door.notes, lambda: None, everyone=False, port=door.port)
    code, out = phone.grownup(other, "phone-on")
    assert code == 500 and "Couldn't turn it on" in out["error"]


@pytest.mark.parametrize("port", ["abc", "-1", "99999999"])
def test_a_bad_port_never_stops_the_clock(tmp_path, monkeypatch, port):
    monkeypatch.setenv("SKYWAVE_PHONE_PORT", port)
    assert phone.Door(phone.Notes(None), lambda: None).open() is False


def test_the_clock_gets_its_port_before_the_phones_do(monkeypatch):
    """Both set to the same port: the alarm clock runs, and phone notes don't."""
    order = []

    class Clock:
        def __init__(self, *a):
            order.append("clock")

        def serve_forever(self):
            order.append("serving")
    monkeypatch.setattr(server, "ThreadingHTTPServer", Clock)
    play.reset()
    play.notes().new_key()

    def broken():
        order.append("phones")
        raise RuntimeError("anything at all")
    monkeypatch.setattr(play.door(), "open", broken)
    server.main()
    assert order == ["clock", "phones", "serving"]
    play.reset()


def test_off_the_network_there_is_no_code_to_scan(door, monkeypatch):
    phone.grownup(door, "phone-on")
    door.everyone = True
    monkeypatch.setattr(phone, "home_address", lambda: None)
    assert phone.state(door) == {"on": True, "url": None, "qr": None}


def test_ring_text():
    assert phone.ring_text(None) is None
    assert phone.ring_text("2027-01-01T00:05:00-06:00") == "Fri 12:05 AM"
    assert phone.ring_text("2027-01-01T13:30:00-06:00") == "Fri 1:30 PM"


# ---------- together, through the touchscreen's server ----------

def post(srv, path, body):  # noqa: F811
    code, _, data = request(srv, "POST", path, json.dumps(body), {"Content-Type": "application/json"})
    return code, json.loads(data)


@pytest.fixture
def home(srv):  # noqa: F811
    server.demo_reset()
    yield srv
    server.demo_reset()


def test_turning_it_on_needs_the_pin(home):
    for do in ("phone", "phone-on", "phone-new", "phone-off"):
        assert post(home, "/api/grownup", {"pin": "0000", "do": do})[0] == 403
    assert not play.door().is_open and play.notes().key == ""


def test_a_slow_disk_under_phone_settings_never_holds_up_silence(home, monkeypatch):
    import threading
    s = server.settings()
    s.pin = setup.hash_pin("1234")
    server.save_settings(s)
    stuck, go = threading.Event(), threading.Event()
    monkeypatch.setattr(play.notes(), "_save", lambda **k: (stuck.set(), go.wait(20)))
    t = threading.Thread(target=post, args=(home, "/api/grownup", {"pin": "1234", "do": "phone-new"}))
    t.start()
    try:
        assert stuck.wait(10) and not server._write_lock.locked()
        assert post(home, "/api/alarm/silence", {})[0] == 200
    finally:
        go.set()
        t.join()


def test_the_note_shows_when_it_rings_and_once(home):
    play.notes().write("Look in your slipper")
    now = {"enabled": True, "days": ["sat"], "glow_minutes": 10}          # the demo is stopped at 6:30 PM on a Saturday
    for time, mode in (("20:00", "night"), ("18:35", "glow")):
        assert post(home, "/api/alarm/settings", {**now, "time": time})[1]["mode"] == mode
        assert "slipper" not in request(home, "GET", "/api/alarm")[2].decode()          # no peeking before it rings
    post(home, "/api/alarm/settings", {**now, "time": "18:30", "message": "Up you get"})
    a = json.loads(request(home, "GET", "/api/alarm")[2])
    assert (a["mode"], a["note"], a["message"]) == ("ring", "Look in your slipper", "Up you get")
    assert post(home, "/api/alarm/silence", {})[1]["note"] == "Look in your slipper"
    assert play.notes().note == "" and "note" not in post(home, "/api/alarm/silence", {})[1]


def test_a_silenced_note_is_gone_even_if_the_alarm_is_moved_later_that_day(home):
    play.notes().write("Once")
    on = {"enabled": True, "days": ["sat"], "glow_minutes": 10}
    post(home, "/api/alarm/settings", {**on, "time": "18:25"})
    assert post(home, "/api/alarm/silence", {})[1]["note"] == "Once"
    assert play.notes()._data["showing"] == ""                      # not kept anywhere, on disk or off
    post(home, "/api/alarm/settings", {**on, "time": "18:30"})
    assert json.loads(request(home, "GET", "/api/alarm")[2])["note"] == ""


def test_whatever_breaks_in_notes_the_alarm_rings_and_is_silenced(home, monkeypatch):
    post(home, "/api/alarm/settings", {"enabled": True, "days": ["sat"], "glow_minutes": 10, "time": "18:30"})
    monkeypatch.setattr(play, "notes", lambda: (_ for _ in ()).throw(RuntimeError("anything")))
    code, _, body = request(home, "GET", "/api/alarm")
    assert code == 200 and json.loads(body)["mode"] == "ring" and json.loads(body)["note"] == ""
    code, out = post(home, "/api/alarm/silence", {})
    assert code == 200 and out["mode"] == "night"


def test_the_doctors_test_ring_does_not_use_up_the_note(home):
    play.notes().write("For the morning")
    post(home, "/api/alarm/settings", {"enabled": True, "days": ["sat"], "glow_minutes": 10, "time": "18:30", "test": True})
    a = json.loads(request(home, "GET", "/api/alarm")[2])
    assert a["mode"] == "ring" and "note" not in a
    post(home, "/api/alarm/silence", {})
    assert play.notes().note == "For the morning"


def test_the_phone_is_told_when_the_alarm_next_rings(home):
    assert server.next_ring() == "Mon 7:00 AM"


def test_the_real_door_is_on_the_home_network_and_a_demos_is_not(monkeypatch, tmp_path):
    play.reset()
    assert play.door().everyone is False
    play.reset()
    monkeypatch.setattr(play.feeds, "demo", lambda: False)
    monkeypatch.setattr(play.progress, "DATA_DIR", tmp_path)
    assert play.door().everyone is True and play.notes().path == tmp_path / "phone.json"
    play.reset()
