"""Tonight's one thing and the kid's window: checked against facts about the sky, not the code's own numbers."""
import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from skywave_center import sky, tonight
from skywave_center.config import Settings
from skywave_center.missions import m01_sky
from tests.test_server_and_screens import request, srv  # noqa: F401 (a fixture)

KC = sky.Place(39.1, -94.58, "America/Chicago")
ANCHORAGE = sky.Place(61.2, -149.9, "America/Anchorage")


def at(place, *when):
    return datetime(*when, tzinfo=place.zone)


def thing(place, *when, facing="", tle=None, cloudy=False):
    return tonight.screen(at(place, *when), place, tle, facing, lambda d: cloudy)["thing"]


def month(place, year, m, hour=15, **kw):
    first = at(place, year, m, 1, hour)
    return [tonight.screen(first + timedelta(days=i), place, None, **kw)["thing"] for i in range(28)]


# ---------- where things are ----------

def test_the_north_star_is_due_north_as_high_as_the_latitude():
    for place in (KC, ANCHORAGE, sky.Place(21.3, -157.9, "Pacific/Honolulu")):
        for hour in (18, 23):
            alt, az = (x[0] for x in sky.tracks([at(place, 2027, 1, 10, hour)], place)["North Star"])
            assert alt == pytest.approx(place.lat, abs=1) and sky.compass(az) == "N"


def test_tracks_agree_with_the_positions_the_checks_use():
    when = at(KC, 2026, 11, 28, 20)
    for name, (alt, az) in sky.tracks([when], KC).items():
        if name in ("Moon", "Saturn"):
            p = sky.position(name.lower() if name == "Moon" else name, when, KC)
            assert (alt[0], sky.compass(az[0])) == (pytest.approx(p["altitude"]), p["direction"])


def test_orions_belt_crosses_the_south_at_midnight_in_mid_december():
    alt, az = (x[0] for x in sky.tracks([at(KC, 2026, 12, 15, 0)], KC)["Orion"])
    assert sky.compass(az) == "S" and alt == pytest.approx(90 - 39.1 - 1.2, abs=2)


# ---------- picking ----------

def test_christmas_night_is_a_moonrise():
    """Full moon was on the evening of 23 December 2026, so on the next two it comes up after dark, in the east."""
    eve, day = thing(KC, 2026, 12, 24, 15), thing(KC, 2026, 12, 25, 15)
    assert eve["title"] == day["title"] == "Watch the Moon come up"
    assert {eve["direction"], day["direction"]} <= {"NE", "E"}
    gap = datetime.fromisoformat(day["start"]) - datetime.fromisoformat(eve["start"]) - timedelta(days=1)
    assert timedelta(minutes=30) < gap < timedelta(minutes=90)            # it rises about an hour later each night


def test_a_full_moon_comes_up_opposite_the_sunset():
    x = thing(KC, 2026, 12, 23, 15)
    assert x["title"] == "Watch the full moon come up" and x["direction"] in ("NE", "E")


def test_the_station_comes_first_and_says_only_where_it_starts():
    from skywave_center import feeds
    now = at(KC, 2026, 11, 28, 18, 30)
    tle = feeds.iss_tle()
    first = next(p for p in sky.iss_passes(now, KC, tle) if p["start"].startswith("2026-11-28"))
    x = tonight.screen(now, KC, tle)["thing"]
    assert (x["name"], x["start"], x["direction"]) == ("Space station", first["start"], first["from"])
    assert not {"to", "fades", "altitude", "max_altitude"} & set(x)
    after = datetime.fromisoformat(x["until"])
    assert tonight.screen(after, KC, tle)["thing"]["name"] != "Space station"            # over: the next thing up


def test_a_shower_peak_is_tonights_thing_unless_the_moon_drowns_it():
    x = thing(KC, 2028, 12, 14, 15)                     # Geminids, two days before new moon; they come up in the evening
    assert x["title"] == "Count Geminids shooting stars" and x["direction"] is None and x["window"] is None
    shower = {date.fromisoformat(m["peak"]): m["rating"] for m in sky.meteor_showers(at(KC, 2026, 11, 28, 12), KC)}
    washed = [d for d, rating in shower.items() if rating == "washed out by the moon"]
    assert washed and all(thing(KC, d.year, d.month, d.day, 15)["name"] != "Meteors" for d in washed)


@pytest.mark.parametrize("day", [(2027, 5, 5), (2027, 10, 21), (2028, 11, 17), (2027, 1, 3)])
def test_no_shower_that_only_starts_after_bedtime(day):
    """Eta Aquariids, Orionids and Leonids are watched before dawn, Quadrantids after midnight: their radiants are down
    all evening. A kid sent out at 8 PM would see nothing."""
    assert thing(KC, *day, 15)["name"] != "Meteors"


def test_the_moon_is_only_coming_up_when_it_is():
    """In April 2027 it's already high when the sky gets dark. And 40 minutes after it comes up, it has come up."""
    assert thing(KC, 2027, 4, 16, 15)["name"] not in ("Moonrise", "Full moon")
    for i in range(0, 730):
        now = at(KC, 2027, 1, 1, 15) + timedelta(days=i)
        x = tonight.screen(now, KC, None)["thing"]
        if x and x["name"] in ("Moonrise", "Full moon"):
            start, until = datetime.fromisoformat(x["start"]), datetime.fromisoformat(x["until"])
            assert sky.position("moon", start, KC)["altitude"] < 14 and until - start <= timedelta(minutes=40)
    assert thing(KC, 2026, 12, 23, 20, 50)["name"] != "Full moon"


def test_nothing_overhead_is_out_your_window():
    honolulu = sky.Place(21.3, -157.9, "Pacific/Honolulu")
    for place in (KC, honolulu):
        for i in range(0, 365, 3):
            x = tonight.screen(at(place, 2027, 1, 1, 15) + timedelta(days=i), place, None)["thing"]
            if x and x["kind"] in ("moon", "planet", "star"):
                times = [datetime.fromisoformat(x[k]) for k in ("start", "until")]
                name = "Moon" if x["kind"] == "moon" else x["name"]
                assert max(sky.tracks(times, place)[name][0]) <= 60.5


def test_it_changes_from_night_to_night():
    names = [x["name"] for x in month(KC, 2027, 1)]
    assert len(set(names)) >= 6
    assert sum(a == b for a, b in zip(names, names[1:])) <= 4        # moonrises run for a few nights


def test_every_thing_is_really_up_and_dark_enough_when_it_says():
    for x in month(KC, 2027, 1) + month(KC, 2027, 6):
        start, until = datetime.fromisoformat(x["start"]), datetime.fromisoformat(x["until"])
        assert start.hour >= 16 and until - start >= timedelta(minutes=20)
        if x["kind"] in ("planet", "star"):
            seen = sky.tracks([start, until], KC)
            assert min(seen[x["name"]][0]) >= 15 and max(seen["Sun"][0]) < -6
            assert sky.compass(seen[x["name"]][1][0]) == x["direction"]


def test_bedtime_is_nine_and_ten_in_summer():
    assert max(datetime.fromisoformat(x["until"]).hour * 60 + datetime.fromisoformat(x["until"]).minute for x in month(KC, 2027, 1)) == 21 * 60
    june = [x for x in month(KC, 2027, 6) if x["kind"] == "planet"]
    assert june and all(datetime.fromisoformat(x["until"]).hour in (21, 22) for x in june)


def test_sunsets_are_north_west_in_june_and_south_west_in_december():
    june = [x for x in month(KC, 2027, 6) if x["kind"] == "sunset"]
    december = [x for x in month(KC, 2026, 12) if x["kind"] == "sunset"]
    assert june and {x["direction"] for x in june} == {"NW"}
    assert december and {x["direction"] for x in december} == {"SW"}
    assert "Never look right at the Sun" in june[0]["look_for"]


def test_clouds_bring_the_bright_ones_forward():
    clear = [thing(KC, 2027, 3, d, 15)["name"] for d in range(1, 15)]
    cloudy = [thing(KC, 2027, 3, d, 15, cloudy=True) for d in range(1, 15)]
    assert all(x["clouds"] for x in cloudy)
    bright = {"Moon", "Moonrise", "Full moon", "Venus", "Jupiter"}
    assert sum(x["name"] in bright for x in cloudy) > sum(n in bright for n in clear)


def test_late_at_night_it_is_tomorrows():
    x = thing(KC, 2026, 12, 25, 22)
    assert x["tomorrow"] and x["start"].startswith("2026-12-26") and not x["now"]
    x = thing(KC, 2026, 12, 26, 1)
    assert not x["tomorrow"] and x["start"].startswith("2026-12-26")


def test_now_while_it_is_up_and_the_direction_follows_it():
    x = thing(KC, 2026, 12, 24, 19, 20)
    assert x["now"] and x["direction"] == sky.position("moon", at(KC, 2026, 12, 24, 19, 20), KC)["direction"]
    assert not thing(KC, 2026, 12, 24, 17)["now"]


def test_the_direction_is_right_to_the_minute():
    """1 January 2027, 7:05 PM: Saturn has just crossed from south into south-west (202.7 degrees; the line is 202.5)."""
    x = thing(KC, 2027, 1, 1, 19, 5, facing="S")
    assert (x["name"], x["direction"], x["window"]["side"]) == ("Saturn", "SW", "right")


@pytest.mark.parametrize("minute", range(18 * 60, 20 * 60, 7))
def test_the_direction_is_where_it_really_is_at_every_moment(minute):
    """Not between two looks ten minutes apart: on 9 January 2027 Saturn crosses into the south-west at about 6:34 PM."""
    now = at(KC, 2027, 1, 9, minute // 60, minute % 60)
    x = tonight.screen(now, KC, None, "S")["thing"]
    if x["kind"] == "planet" and x["now"]:
        p = sky.position(x["name"], now, KC)["direction"]
        assert x["direction"] == p and x["window"]["side"] == {"S": "ahead", "SW": "right"}[p]


def test_nothing_to_send_a_kid_out_for_under_the_midnight_sun():
    assert tonight.screen(at(sky.Place(71.3, -156.8, "America/Anchorage"), 2027, 6, 20, 15),
                          sky.Place(71.3, -156.8, "America/Anchorage"), None) == {"thing": None, "facing": ""}


def test_the_screen_never_says_how_high(srv):  # noqa: F811
    x = json.loads(request(srv, "GET", "/api/tonight")[2])
    assert set(x["thing"]) == {"name", "kind", "title", "look_for", "tomorrow", "start", "until", "now", "clouds",
                               "direction", "word", "window"}
    g = json.loads(request(srv, "GET", "/api/window")[2])
    assert "altitude" not in json.dumps(g)


def test_a_cloudy_forecast_and_no_forecast(monkeypatch):
    s, now = Settings(lat=39.1, lon=-94.58, timezone="America/Chicago"), at(KC, 2026, 12, 26, 15)
    monkeypatch.setattr(m01_sky.feeds, "iss_tle", lambda: None)

    def forecast(words):
        t = at(KC, 2026, 12, 26, 15)
        return [{"start": (t + timedelta(hours=i)).isoformat(), "end": (t + timedelta(hours=i + 1)).isoformat(), "sky": w,
                 "temp_f": 30} for i, w in enumerate(words)]
    for words, clouds in ((["Clear"] * 8, False), (["Mostly Cloudy"] * 8, True), ([], False),
                          (["Cloudy", "Cloudy", "Clear", "Clear", "Partly Cloudy", "Cloudy", "Cloudy", "Cloudy"], False)):
        monkeypatch.setattr(m01_sky.feeds, "hourly_forecast", lambda *a, words=words: forecast(words))
        assert m01_sky.tonight_screen(s, now)["thing"]["clouds"] is clouds


# ---------- the window ----------

@pytest.mark.parametrize("facing,target,side", [
    ("S", 180, "ahead"), ("S", 135, "left"), ("S", 225, "right"), ("S", 90, "left-side"), ("S", 270, "right-side"), ("S", 0, "behind"),
    ("N", 350, "ahead"), ("N", 315, "left"), ("N", 45, "right"), ("N", 270, "left-side"), ("NW", 0, "right"), ("E", 45, "left"),
    ("W", 225, "left"), ("NE", 200, "behind"),
])
def test_a_direction_from_the_window(facing, target, side):
    """Facing south, east is on your left and west on your right."""
    x = tonight.from_window(target, facing)
    assert x["side"] == side and x["visible"] == (side in ("ahead", "left", "right"))
    assert ("left" in x["say"], "right" in x["say"]) == ("left" in side, "right" in side)


@pytest.mark.parametrize("seen,facing", [("ahead", "S"), ("left", "SW"), ("right", "SE")])
def test_the_noon_sun_tells_which_way_the_window_faces(seen, facing):
    noon = at(KC, 2026, 12, 25, 12, 20)                 # the sun is due south around 12:20 in Kansas City in December
    assert tonight.guide(noon, KC)["direction"] == "S"
    assert tonight.facing_from("Sun", seen, noon, KC) == facing


def test_the_guide_is_the_moon_after_dark_and_nothing_when_neither_is_up():
    assert tonight.guide(at(KC, 2026, 12, 24, 20, 30), KC)["name"] == "Moon"
    assert tonight.guide(at(KC, 2027, 1, 7, 20), KC) is None                   # new moon
    assert tonight.guide(at(KC, 2027, 6, 21, 13, 20), KC) is None              # the sun is nearly overhead
    assert tonight.facing_from("Moon", "left", at(KC, 2026, 12, 25, 12), KC) is None       # it's the sun that's up
    assert tonight.facing_from("Sun", "up", at(KC, 2026, 12, 25, 12), KC) is None


def post(srv, path, body):  # noqa: F811
    code, _, data = request(srv, "POST", path, json.dumps(body), {"Content-Type": "application/json"})
    return code, json.loads(data)


def test_a_stalled_sky_never_holds_up_silence(srv, monkeypatch):  # noqa: F811
    import threading
    from skywave_center import server
    server.demo_reset()
    stuck, go = threading.Event(), threading.Event()
    monkeypatch.setattr(server.tonight, "facing_from", lambda *a: (stuck.set(), go.wait(20), "S")[2])
    t = threading.Thread(target=post, args=(srv, "/api/window", {"sees": "Sun", "seen": "left"}))
    t.start()
    assert stuck.wait(10)
    try:
        assert not server._write_lock.locked() and post(srv, "/api/alarm/silence", {})[0] == 200
    finally:
        go.set()
        t.join()
        server.demo_reset()


def test_the_window_is_saved_and_changes_what_tonight_says(srv):  # noqa: F811
    from skywave_center import server
    server.demo_reset()
    assert json.loads(request(srv, "GET", "/api/tonight")[2])["thing"]["window"] is None
    assert post(srv, "/api/window", {"facing": "NW"}) == (200, {"ok": True, "facing": "NW", "word": "north-west"})
    assert json.loads(request(srv, "GET", "/api/tonight")[2])["thing"]["window"]["side"] == "ahead"      # the demo pass starts in the NW
    for bad in ({"facing": "up"}, {"facing": None}, {"facing": ["N"]}, {}, [], {"sees": "Sun", "seen": ["left"]}, {"sees": "Sun", "seen": "left"}):
        assert post(srv, "/api/window", bad)[0] == 400                          # at 6:30 PM the sun is down
    assert json.loads(request(srv, "GET", "/api/window")[2])["facing"] == "NW"
    assert post(srv, "/api/window", {"facing": ""})[1]["facing"] == ""
    server.demo_reset()
