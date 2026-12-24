"""One thing at a time: Command Center starts almost empty, and each step of Mission 1 adds one thing (reveal.py)."""
import json
import threading
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from zoneinfo import ZoneInfo

import pytest

from skywave_center import feeds, progress, reveal, server, sky, unlock
from skywave_center.missions import m01_sky
from skywave_center.sky import Place
from tests.test_server_and_screens import request
from tests.test_setup import post

CHI = ZoneInfo("America/Chicago")
KC = Place(39.1, -94.6, "America/Chicago")
NOW = datetime(2026, 12, 25, 9, tzinfo=CHI)
NOTHING = {"awake": False, "moons": False, "alarm": False, "tonight": False, "more": False}


@pytest.fixture
def kit():
    return progress.load_kit()


def seen(*events, star=False, alarm_on=False, kit):
    log = progress.Log(None)
    for kind, fields in events:
        log.add(kind, NOW, **fields)
    return reveal.reveal(kit, log.events(), star, alarm_on)


CODE = ("unlock", {"key": "1"})
APOD = ("saw", {"what": "apod"})
CALENDAR = ("saw", {"what": "calendar"})


def test_each_step_adds_the_next_thing(kit):
    assert seen(kit=kit) == NOTHING
    assert seen(CODE, kit=kit) == {**NOTHING, "awake": True}
    assert seen(CODE, APOD, kit=kit) == {**NOTHING, "awake": True, "moons": True}
    assert seen(CODE, APOD, CALENDAR, kit=kit) == {**NOTHING, "awake": True, "moons": True, "alarm": True}
    assert seen(CODE, APOD, CALENDAR, ("saw", {"what": "alarm-saved"}), kit=kit) == {**reveal.ALL, "more": False}
    assert seen(CODE, APOD, CALENDAR, star=True, kit=kit) == reveal.ALL


def test_tonights_one_thing_waits_for_the_first_alarm(kit):
    """Christmas night: the alarm is set but hasn't rung yet, so there's no star, and there is something to go and see."""
    saved = ("saw", {"what": "alarm-saved"})
    assert not seen(CODE, APOD, CALENDAR, kit=kit)["tonight"]
    assert not seen(CODE, saved, alarm_on=True, kit=kit)["tonight"]             # not before the tour
    assert seen(CODE, APOD, CALENDAR, ("mark", {"task": "m01-l1-alarm"}), kit=kit)["tonight"]


def test_nothing_is_earned_before_the_code(kit):
    assert seen(("unlock", {"key": "2"}), alarm_on=True, kit=kit) == NOTHING       # another mission's code
    assert seen(alarm_on=True, kit=kit) == NOTHING


def test_steps_come_in_order(kit):
    assert seen(CODE, CALENDAR, kit=kit) == {**NOTHING, "awake": True}     # no calendar step before the picture
    assert seen(CODE, star=True, kit=kit) == reveal.ALL                    # but a star (marked done) is everything


def test_an_alarm_that_is_switched_on_can_always_be_changed(kit):
    assert seen(CODE, alarm_on=True, kit=kit) == {**NOTHING, "awake": True, "alarm": True}
    assert seen(CODE, ("explorer", {}), alarm_on=True, kit=kit)["alarm"]           # a sibling takes over
    assert seen(alarm_on=True, kit=kit) == NOTHING                                  # still nothing before the code


def test_a_command_center_already_in_use_is_not_locked_behind_the_new_code(kit):
    assert seen(APOD, CALENDAR, star=True, kit=kit) == reveal.ALL
    for used in ("apod", "calendar", "alarm-saved", "alarm-silenced"):
        log = progress.Log(None)
        log.add("saw", NOW, what=used)
        assert unlock.states(kit, log.events())[1] == "live", used


def test_a_grown_up_can_get_in_without_the_book(kit):
    assert seen(("mark", {"task": "m01-l1-tour"}), kit=kit) == {**NOTHING, "awake": True, "moons": True, "alarm": True}


def test_only_signs_of_sky_command_in_use_wake_it(kit):
    assert seen(("saw", {"what": "something-else"}), ("mark", {"task": "m02-l1-something"}), kit=kit) == NOTHING


def test_a_kit_with_no_first_code_starts_awake(kit):
    del kit["missions"][1]["unlock"]
    assert seen(kit=kit)["awake"]
    assert unlock.states(kit, [])[1] == "live"


def test_an_alarm_task_marked_done_brings_the_alarm_button_after_the_picture(kit):
    assert seen(CODE, APOD, ("mark", {"task": "m01-l1-alarm"}), kit=kit)["alarm"]


def test_once_a_later_mission_is_in_the_house_nothing_hides_again(kit):
    assert seen(CODE, ("unlock", {"key": "2"}), ("explorer", {}), kit=kit) == reveal.ALL


def test_a_new_command_center_has_no_alarm_set():
    from skywave_center.config import Settings
    assert [a.enabled for a in Settings().alarms] == [False]


def test_the_doctors_alarm_test_is_not_the_kids_progress(srv):
    post(srv, "/api/demo/reset", {"configured": True, "fresh": True})
    post(srv, "/api/unlock", {"code": "384400"})
    test = [{"id": 1, "enabled": True, "time": "18:30", "glow_minutes": 0, "sound": "chimes",
             "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]}]          # the demo clock: 6:30 PM
    assert post(srv, "/api/alarm/settings", {"alarms": test, "test": True})[0] == 200
    assert post(srv, "/api/alarm/silence", {})[0] == 200
    post(srv, "/api/alarm/settings", {"alarms": [{**test[0], "enabled": False}], "test": False})
    assert not [e for e in server.play.log().events() if e["kind"] == "saw"]
    assert get(srv, "/api/status")[1]["reveal"] == {**NOTHING, "awake": True}
    post(srv, "/api/alarm/settings", {"alarms": [{**test[0], "time": "18:29"}]})       # the kid's own
    post(srv, "/api/alarm/silence", {})
    assert {e["what"] for e in server.play.log().events() if e["kind"] == "saw"} == {"alarm-saved", "alarm-silenced"}


def test_a_grown_up_marking_a_task_done_counts_like_doing_it(kit):
    toured = seen(CODE, ("mark", {"task": "m01-l1-tour"}), kit=kit)
    assert toured["moons"] and toured["alarm"] and not toured["more"]


def test_a_new_explorer_earns_it_again_but_the_code_stays_typed(kit):
    again = seen(CODE, APOD, CALENDAR, ("explorer", {}), kit=kit)
    assert again == {**NOTHING, "awake": True}


def test_mission_one_wakes_with_its_code_and_nothing_else_to_plug_in(kit):
    log = progress.Log(None)
    assert unlock.states(kit, log.events())[1] == "locked"
    assert unlock.states(kit, log.events(), all_live=True)[1] == "live"
    assert unlock.enter(kit, log, NOW, "384400") == (200, {"ok": True, "mission": 1, "name": "Sky Command", "say": "Sky Command is awake!"})
    assert unlock.states(kit, log.events())[1] == "live"
    assert unlock.enter(kit, log, NOW, "384400")[1]["say"] == "Sky Command is already running."


def test_the_calendar_names_each_nights_phase_and_shower():
    # U.S. Naval Observatory, December 2026: new moon Dec 9 00:52 UT, first quarter Dec 17 05:43 UT,
    # full moon Dec 24 01:28 UT, which is the evening of Dec 23 in Kansas City.
    days = {d["date"]: d for d in sky.calendar(datetime(2026, 12, 12, 12, tzinfo=CHI), KC)["days"]}
    assert days["2026-12-08"]["name"] == "New moon"
    assert days["2026-12-16"]["name"] == "First quarter"
    assert days["2026-12-23"]["name"] == "Full moon"
    assert days["2026-12-12"]["name"] == "Waxing crescent" and days["2026-12-20"]["name"] == "Waxing gibbous"
    assert days["2026-12-27"]["name"] == "Waning gibbous" and days["2026-12-05"]["name"] == "Waning crescent"
    assert days["2026-12-14"]["showers"] == ["Geminids"] and days["2026-12-15"]["showers"] == []


@pytest.fixture
def srv():
    server.demo_reset()
    s = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_address
    s.shutdown()
    s.server_close()
    server.demo_reset()


def get(addr, path):
    code, _, body = request(addr, "GET", path)
    return code, json.loads(body)


def test_the_demo_shows_everything_unless_asked_to_start_fresh(srv):
    assert get(srv, "/api/status")[1]["reveal"] == reveal.ALL
    assert get(srv, "/api/progress")[1]["reveal"] == reveal.ALL
    assert post(srv, "/api/demo/reset", {"configured": True, "fresh": True})[0] == 200
    s = get(srv, "/api/status")[1]
    assert s["reveal"] == NOTHING and s["activation"]["1"] == "locked"
    assert post(srv, "/api/unlock", {"code": "384400"})[0] == 200
    s = get(srv, "/api/status")[1]
    assert s["reveal"] == {**NOTHING, "awake": True} and s["activation"]["1"] == "live"
    post(srv, "/api/saw", {"what": "apod"})
    assert get(srv, "/api/progress")[1]["reveal"]["moons"]
    post(srv, "/api/demo/reset", {"configured": True})
    assert get(srv, "/api/status")[1]["reveal"] == reveal.ALL


def test_a_broken_event_log_shows_everything_rather_than_locking_the_kid_out(srv, monkeypatch):
    def boom(*a, **k):
        raise OSError("database is locked")
    post(srv, "/api/demo/reset", {"configured": True, "fresh": True})
    monkeypatch.setattr(server.play, "log", boom)                        # the log itself can't be read
    code, status = get(srv, "/api/status")
    assert code == 200 and status["reveal"] == reveal.ALL and status["activation"]["1"] == "live"


def test_the_home_screen_gets_the_weather_picture_for_this_hour(srv):
    now = get(srv, "/api/sky")[1]["now"]
    assert now["icon"] == "cloud" and now["sky"] == "Rain?" and isinstance(now["temp_f"], int)   # "Chance" rain: not yet


@pytest.mark.parametrize("words,night,icon", [
    ("Sunny", False, "sun"), ("Clear", True, "moon"), ("Mostly Clear", True, "moon"), ("Mostly Sunny", False, "sun"),
    ("Partly Cloudy", False, "partly"), ("Partly Sunny", True, "partly-night"), ("Mostly Cloudy", False, "cloud"),
    ("Cloudy", True, "cloud"), ("Light Rain", False, "rain"), ("Rain Showers", True, "rain"), ("Drizzle", False, "rain"),
    ("Slight Chance Light Rain", False, "cloud"), ("Heavy Snow", False, "snow"), ("Sleet", False, "snow"),
    ("Thunderstorms And Rain", False, "storm"), ("Patchy Fog", False, "fog"), ("", False, "cloud")])
def test_each_nws_wording_gets_its_picture(words, night, icon):
    assert m01_sky.weather_icon(words, night) == icon


def test_day_and_night_come_from_the_suns_height_even_far_north():
    north = Place(71.3, -156.8, "America/Anchorage")                  # Utqiagvik, Alaska
    zone = ZoneInfo("America/Anchorage")
    assert not sky.sun_up(datetime(2026, 12, 21, 13, tzinfo=zone), north)        # polar night: dark at 1 PM
    assert sky.sun_up(datetime(2026, 6, 21, 1, tzinfo=zone), north)              # midnight sun
    assert sky.sun_up(datetime(2026, 12, 21, 12, tzinfo=CHI), KC) and not sky.sun_up(datetime(2026, 12, 21, 20, tzinfo=CHI), KC)


def test_each_calendar_day_lists_its_launches_by_name(srv):
    days = get(srv, "/api/calendar")[1]["days"]
    flights = [l for d in days for l in d["launches"]]
    assert flights and all(l["name"] and l["at"][:4] == "2026" for l in flights)
    for d in days:
        assert all(l["at"][:10] == d["date"] for l in d["launches"])
        assert bool(d["launches"]) == ("rocket" in d["events"])
