"""Tonight's one thing: the one sight worth going to a window for this evening, when to look, and which way.

Between 4 PM and bedtime on the family's clock: 9 PM, or 10 PM when the sun sets after 8. Something that only happens
now and then comes first: a space station pass, a meteor shower's peak night, the moon coming up (a few evenings a
month, around full moon). Other nights take turns with whatever is up: the moon and planets one night, the easiest star
patterns or the sunset the next. When clouds are forecast it picks from the lights bright enough to show through a gap.
When tonight's is over it moves on to the next thing still up, and after that to tomorrow's.

It says which way to look, never how high: how high it is, is what Mission 1's checks ask.

Directions are learned from the kid's own window. Once Command Center knows which way that faces, a direction is also
"out your window, to the left". The kid finds out by looking for the sun or the moon: Command Center knows where that is.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from functools import lru_cache

from . import sky

FROM_HOUR = 16
BEDTIME, SUMMER_BEDTIME, LATE_SUNSET = 21, 22, 20      # a sunset from 8 PM on makes it a summer evening
STEP = 10                      # minutes between looks at where things are
CLEAR_OF_ROOFS = 15            # degrees up before something shows over the houses across the street
RISING = 10                    # the moon is worth catching a little lower, as it comes up
TOO_HIGH = 60                  # above this, a window doesn't show it and a compass direction says little
COMING_UP = timedelta(minutes=40)                  # how long the moon counts as "coming up"
DARK = {"moon": -1, "planet": -6, "star": -10}     # how far down the sun must be to see each kind
WORTH_IT = timedelta(minutes=20)                   # up for less than this before bedtime: not tonight's thing
SUNSET_COLORS = timedelta(minutes=30)

WORDS = {"N": "north", "NE": "north-east", "E": "east", "SE": "south-east", "S": "south", "SW": "south-west",
         "W": "west", "NW": "north-west"}

LOOK_FOR = {
    "Moon": "Look along the line between its light and dark parts. That's where craters show best.",
    "Moonrise": "Look again ten minutes later. It will have moved.",
    "Full moon": "A full moon comes up as the Sun goes down, on the opposite side of the sky.",
    "Mercury": "A small steady light. Lots of grown-ups have never seen it.",
    "Venus": "The brightest light in the sky after the Moon. It hardly twinkles.",
    "Mars": "A steady orange light. Stars twinkle; planets hardly do.",
    "Jupiter": "Brighter than any star, and it hardly twinkles.",
    "Saturn": "A steady, yellowish light. Stars twinkle; planets hardly do.",
    "North Star": "It isn't the brightest, but it hardly moves all night. Face it and you face north.",
    "Orion": "Three stars in a short, straight row. That's Orion's belt.",
    "Big Dipper": "Seven stars shaped like a giant ladle.",
    "Cassiopeia": "Five stars in the shape of a W. Sometimes it's on its side.",
    "Sirius": "The brightest star in the night sky. It twinkles a lot.",
    "Vega": "A very bright, blue-white star.",
    "Arcturus": "A bright orange star. The Big Dipper's handle curves toward it.",
    "Space station": "A bright light gliding across the sky without blinking. People live on it.",
    "Meteors": "Any dark part of the sky will do. Give your eyes 10 minutes to get used to the dark.",
    "Sunset": "Watch the colors after the Sun has gone down. Never look right at the Sun.",
}
TITLE = {"Moon": "Find the Moon", "Moonrise": "Watch the Moon come up", "Full moon": "Watch the full moon come up", "North Star": "Find the North Star",
         "Big Dipper": "Find the Big Dipper", "Space station": "Catch the space station", "Sunset": "Watch the sunset"}
BRIGHT = ("Moon", "Venus", "Jupiter")          # these show through a gap in the clouds


def _at(d: date, place: sky.Place, hour: int) -> datetime:
    return datetime(d.year, d.month, d.day, hour, tzinfo=place.zone)


def _thing(name: str, kind: str, track: list[tuple[datetime, float]], until: datetime, title: str | None = None) -> dict:
    return {"name": name, "kind": kind, "title": title or TITLE.get(name) or f"Find {name}", "look_for": LOOK_FOR.get(name, ""),
            "start": track[0][0], "until": until, "track": track}


@lru_cache(maxsize=4)
def evening(d: date, lat: float, lon: float, tz: str, tle: tuple[str, ...] | None) -> tuple[tuple[dict, ...], ...]:
    """(special, moon and planets, stars and sunset) for the evening of day d. The same all day: worked out once."""
    place = sky.Place(lat, lon, tz)
    down = sky.sun_times(_at(d, place, 12), place).get("sunset")
    down = datetime.fromisoformat(down) if down else None
    first = _at(d, place, FROM_HOUR)
    bed = _at(d, place, SUMMER_BEDTIME if down and down.hour >= LATE_SUNSET else BEDTIME)
    times = [first + timedelta(minutes=STEP * i) for i in range(int((bed - first).total_seconds() // (STEP * 60)) + 1)]
    seen = sky.tracks(times, place)
    sun = seen["Sun"][0]

    def up(name, kind, lowest=CLEAR_OF_ROOFS):
        alt, az = seen[name]
        run = []                                         # the first stretch that lasts long enough
        for i in range(len(times) + 1):
            if i < len(times) and lowest <= alt[i] <= TOO_HIGH and sun[i] < DARK[kind]:
                run.append((times[i], az[i]))
            elif run and run[-1][0] - run[0][0] >= WORTH_IT:
                return run
            else:
                run = []
        return None

    special = []
    for x in sky.iss_passes(first, place, list(tle), days=0.25) if tle else []:
        start = datetime.fromisoformat(x["start"])
        if start < bed:
            special.append(_thing("Space station", "station", [(start, sky.COMPASS.index(x["from"]) * 45.0)],
                                  start + timedelta(minutes=x["minutes"])))
    for m in sky.meteor_showers(first, place):
        if m["peak"] == d.isoformat() and m["rating"] in ("great", "good"):
            # many showers only get going after midnight: count them only if they come from well above the horizon
            falling = [t for t, a, s in zip(times, seen[m["name"]][0], sun) if a >= CLEAR_OF_ROOFS and s < sky.STARS_OUT]
            if falling and bed - falling[0] >= WORTH_IT:
                special.append(_thing("Meteors", "meteors", [(falling[0], None)], bed, f"Count {m['name']} shooting stars"))
    findable = sky.moon_findable(bed)
    rise = up("Moon", "moon", RISING) if findable else None
    if rise and (i := times.index(rise[0][0])) and seen["Moon"][0][i - 1] < RISING:       # it comes up in the dark, before bed
        until = min(rise[0][0] + COMING_UP, rise[-1][0])
        special.append(_thing("Full moon" if sky.phase_name(bed) == "Full moon" else "Moonrise", "moon",
                              [x for x in rise if x[0] <= until], until))
    moon = up("Moon", "moon") if findable else None
    wanderers = [_thing("Moon", "moon", moon, moon[-1][0])] if moon else []
    wanderers += [_thing(n, "planet", t, t[-1][0]) for n, _ in sky.PLANETS if (t := up(n, "planet"))]
    stars = [_thing(n, "star", t, t[-1][0]) for n in sky.STARS if (t := up(n, "star"))]
    if down and first <= down < bed:
        az = sky.tracks([down], place)["Sun"][1][0]
        stars.append(_thing("Sunset", "sunset", [(down, az)], down + SUNSET_COLORS))
    return tuple(special), tuple(wanderers), tuple(stars)


def pick(d: date, now: datetime, place: sky.Place, tle: list[str] | None, cloudy: bool = False) -> dict | None:
    """The one thing for the evening of day d that isn't over yet."""
    special, *groups = evening(d, place.lat, place.lon, place.tz, tuple(tle) if tle else None)
    night, which = divmod(d.toordinal(), 2)            # moon and planets one night, stars and sunset the next
    turns = []
    for g in (groups[which], groups[1 - which]):
        turn = night % len(g) if g else 0
        turns += g[turn:] + g[:turn]
    if cloudy:                                         # a steady sort: the bright ones first, the turns kept
        turns.sort(key=lambda x: x["name"] not in BRIGHT)
    return next((x for x in (*special, *turns) if x["until"] > now), None)


def _bearing(x: dict, now: datetime, place: sky.Place) -> float | None:
    """Which way it is right now, or will be when it first shows. The station's is always where it comes from: where it
    goes is Mission 1's question."""
    start, az = x["track"][0]
    if x["kind"] in ("moon", "planet", "star") and now > start:
        return sky.tracks([now], place)["Moon" if x["kind"] == "moon" else x["name"]][1][0]
    return az


def screen(now: datetime, place: sky.Place, tle: list[str] | None, facing: str = "", cloudy=lambda d: False) -> dict:
    """What the screen shows. `cloudy(day)` says whether the forecast has clouds that evening."""
    today = now.astimezone(place.zone).date()
    for d in (today, today + timedelta(days=1)):
        clouds = bool(cloudy(d))
        x = pick(d, now, place, tle, clouds)
        if x:
            break
    else:
        return {"thing": None, "facing": facing}
    az = _bearing(x, now, place)
    direction = sky.compass(az) if az is not None else None
    return {"facing": facing, "thing": {
        "name": x["name"], "kind": x["kind"], "title": x["title"], "look_for": x["look_for"], "tomorrow": d != today,
        "start": x["start"].isoformat(timespec="minutes"), "until": x["until"].isoformat(timespec="minutes"),
        "now": x["start"] <= now, "clouds": clouds, "direction": direction, "word": WORDS.get(direction),
        "window": from_window(az, facing) if az is not None and facing else None}}


# ---------- the kid's window ----------

def from_window(azimuth: float, facing: str) -> dict:
    """A direction as seen from a window that faces `facing`: {"side", "say", "visible"}."""
    off = (azimuth - sky.COMPASS.index(facing) * 45 + 180) % 360 - 180          # -180..180: left is negative
    hand = "left" if off < 0 else "right"
    if abs(off) <= 22.5:
        return {"side": "ahead", "visible": True, "say": "straight out your window"}
    if abs(off) <= 67.5:
        return {"side": hand, "visible": True, "say": f"out your window, to the {hand}"}
    if abs(off) <= 112.5:
        return {"side": f"{hand}-side", "visible": False, "say": f"off to the {hand} side of your home"}
    return {"side": "behind", "visible": False, "say": "on the other side of your home"}


SEEN = {"left": 45, "ahead": 0, "right": -45}         # seen to the left: the window faces 45 degrees right of it


def guide(now: datetime, place: sky.Place) -> dict | None:
    """What to find the window's direction with right now: the sun, or else the moon, if it's up where it can be seen."""
    for name in ("Sun", "Moon"):
        alt, az = (x[0] for x in sky.tracks([now], place)[name])
        if RISING <= alt <= 60 and (name == "Sun" or sky.moon_findable(now)):      # nearly overhead says little about direction
            return {"name": name, "azimuth": az, "direction": sky.compass(az), "word": WORDS[sky.compass(az)]}
    return None


def facing_from(name: str, seen: str, now: datetime, place: sky.Place) -> str | None:
    """Which way the window faces, from where the kid sees the sun or moon through it."""
    g = guide(now, place)
    if seen not in SEEN or g is None or g["name"] != name:
        return None
    return sky.compass(g["azimuth"] + SEEN[seen])
