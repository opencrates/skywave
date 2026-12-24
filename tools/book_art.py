"""Drawings for the mission books: the cables in Mission 1's step 4, and ways to arrange patches on a wall.

Line drawings in one ink, so they work on a black-and-white printer; where a color matters (the red wire), it is also
written. Sizes are in hundredths of an inch: 460 wide is a book page between its margins.
"""
from __future__ import annotations

import math
from html import escape as e

INK, SOFT = "currentColor", "#8a93a3"
A, B = "#3B6FD9", "#D9601A"                          # the two cables: a light tint inside, the color as an outline
TINT = {A: "#dbe5fa", B: "#fbe3d3"}


def text(x, y, words, size=12, anchor="start", bold=False) -> str:
    """One line of words, or several (a list), 1.2 lines apart."""
    lines = [words] if isinstance(words, str) else words
    return "".join(f'<text x="{x}" y="{y + i * size * 1.22:.1f}" text-anchor="{anchor}" font-size="{size}"'
                   f'{" font-weight=\"800\"" if bold else ""}>{e(w)}</text>' for i, w in enumerate(lines))


def box(x, y, w, h, fill="none", width=1.6, r=3, stroke=INK) -> str:
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{width}"/>'


def line(*pts, width=1.6, stroke=INK, dash="") -> str:
    d = "M" + "L".join(f"{x} {y}" for x, y in pts)
    return f'<path d="{d}" fill="none" stroke="{stroke}" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"{f" stroke-dasharray=\"{dash}\"" if dash else ""}/>'


def tag(x, y, letter) -> str:
    c = {"A": A, "B": B}[letter]
    return f'<circle cx="{x}" cy="{y}" r="11" fill="{TINT[c]}" stroke="{c}" stroke-width="2"/><text x="{x}" y="{y + 4.8}" text-anchor="middle" font-size="13" font-weight="800">{letter}</text>'


def screen_cables() -> str:
    """Mission 1, step 4: where the ribbon (A) and the power plug (B) go on the computer, and each one close up."""
    x0, y0, w, h = 150, 34, 170, 258                     # the board, its USB sockets at the bottom
    out = [text(235, 14, "The computer, with its USB sockets at the bottom", 13, "middle", True), box(x0, y0, w, h, r=8, width=2)]
    out += [box(x0 - 7, 58, 24, 24), box(x0 - 5, 98, 22, 20), box(x0 - 5, 132, 22, 20)]        # power, two video sockets
    out += [box(196, 86, 74, 74, r=6, stroke=SOFT), f'<circle cx="233" cy="123" r="26" fill="none" stroke="{SOFT}" stroke-width="1.6"/>',
            text(233, 127, "cooler", 11, "middle")]
    out += [box(156, 180, 52, 10, fill=TINT[A], r=1, stroke=A, width=2), box(156, 202, 52, 10, fill=TINT[A], r=1, stroke=A, width=2)]            # the two ribbon sockets
    out += [box(158, 252, 46, 52, fill="#fff"), text(181, 282, "network", 9.5, "middle"), box(212, 252, 44, 52, fill="#fff"),
            text(234, 282, "USB", 11, "middle"), box(264, 252, 44, 52, fill="#fff"), text(286, 282, "USB", 11, "middle")]
    for row in range(20):
        out += [f'<circle cx="{cx}" cy="{56 + row * 8}" r="2.3" fill="{INK}"/>' for cx in (297, 307)]
    out += [box(301, 50, 13, 28, r=2, width=2.6, stroke=B)]
    out += [tag(12, 176, "A"), text(28, 180, "Ribbon", 13, bold=True), text(1, 200, ["It goes in one of these", "two sockets: the one", "marked DISP 1. Read", "the name beside it."], 11),
            line((121, 190), (152, 190), width=1.6, stroke=A)]
    out += [tag(350, 60, "B"), text(366, 64, "Power plug", 13, bold=True), text(339, 84, ["The top three pins,", "in the row nearest", "the edge."], 11), line((316, 62), (337, 60), width=1.6, stroke=B)]

    y = 344                                              # A, close up: the socket from the side, in three moves
    out += [line((0, y - 18), (460, y - 18), width=1, stroke=SOFT), tag(12, y + 4, "A"), text(30, y + 8.5, "Ribbon into a socket, from the side", 13, bold=True)]
    for i, words in enumerate(("Lift the dark latch.", "Slide the ribbon in.", "Press the latch down.")):
        x = 10 + i * 152
        up = i < 2
        out += [box(x + 38, y + 78, 60, 24, fill="#e9ecf1"), box(x + 36, y + (52 if up else 66), 64, 12, fill="#c9ced8", r=2)]
        if i == 0:
            out += [line((x + 118, y + 80), (x + 118, y + 52), width=2.4), line((x + 111, y + 60), (x + 118, y + 51), (x + 125, y + 60), width=2.4)]
        else:
            out += [line((x + 68, y + 24), (x + 68, y + 96), width=6, stroke=A), line((x + 71.5, y + 74), (x + 71.5, y + 96), width=2.4)]
            out += [line((x + 118, y + 50), (x + 118, y + 78), width=2.4), line((x + 111, y + 69), (x + 118, y + 79), (x + 125, y + 69), width=2.4)]
        out += [text(x + 68, y + 122, f"{i + 1}. {words}", 11.5, "middle")]
    out += [text(230, y + 144, "Computer end: narrow end, shiny stripes facing the USB sockets. Screen end: wide end.", 10.8, "middle")]

    y = 526                                              # B, close up: the corner of the long row of pins
    out += [line((0, y - 18), (460, y - 18), width=1, stroke=SOFT), tag(12, y + 4, "B"), text(30, y + 8.5, "Three-pin plug, at the top corner of the pins", 13, bold=True)]
    out += [line((60, y + 30), (196, y + 30), (196, y + 168), width=2.4), text(128, y + 46, "top of the computer", 10, "middle"), text(206, y + 162, "edge", 10)]
    for row in range(5):
        for cx in (142, 172):
            out += [f'<circle cx="{cx}" cy="{y + 64 + row * 23}" r="6.5" fill="{"#d5d9e1" if cx == 142 or row > 2 else "#fff"}" stroke="{INK}" stroke-width="1.6"/>']
    out += [box(159, y + 51, 26, 72, r=4, width=3, stroke=B)]
    out += [f'<path d="M172 {y + 64}C 215 {y + 60}, 225 {y + 70}, 262 {y + 66}" fill="none" stroke="#c62828" stroke-width="5" stroke-linecap="round"/>', text(270, y + 70, "RED wire: the top pin", 12.5, bold=True)]
    out += [f'<path d="M172 {y + 110}C 215 {y + 106}, 225 {y + 116}, 262 {y + 112}" fill="none" stroke="#111" stroke-width="5" stroke-linecap="round"/>', text(270, y + 116, "BLACK wire: the third pin", 12.5, bold=True)]
    out += [text(270, y + 140, ["The small plug on the other", "end goes in J1 on the screen."], 11)]
    return (f'<svg class="art" viewBox="0 0 460 700" role="img" aria-label="Where the ribbon and the three-pin power plug go. The ribbon goes in the socket '
            f'marked DISP 1. The plug goes on the top three pins of the row nearest the edge: red wire on the top pin, black wire on the third." '
            f'font-family="Nunito, sans-serif" fill="{INK}">{"".join(out)}</svg>')


# ---------- patches on a wall ----------

def hexagon(cx, cy, r) -> str:
    return " ".join(f"{cx + r * math.cos(math.radians(a)):.1f},{cy + r * math.sin(math.radians(a)):.1f}" for a in (-90, -30, 30, 90, 150, 210))


def _walk(moves: str) -> list[tuple[float, float]]:
    """A trail of touching hexagons: each letter steps up (u) or down (d) and half a hexagon to the right."""
    q, r, out = 0.0, 0, [(0.0, 0)]
    for m in moves:
        q, r = q + .5, r + (-1 if m == "u" else 1)
        out.append((q, r))
    return out


# (column, row) of each patch, in hexagon widths and rows; every other row sits half a hexagon over
WALLS = [
    ("After 3: a triangle", 3, [(0, 0), (-.5, 1), (.5, 1)]),
    ("After 7: a flower", 7, [(0, 0), (-.5, -1), (.5, -1), (1, 0), (.5, 1), (-.5, 1), (-1, 0)]),
    ("On the way: a radio wave", 5, _walk("uudduudduud")),
    ("All 12: a honeycomb", 12, [(i + off, row) for row, (n, off) in enumerate(((3, 1), (4, .5), (5, 0))) for i in range(n)]),
]


def wall(name: str, done: int, spots: list, missions: list, w=220, h=170) -> str:
    """One arrangement: finished missions in their own color with their number, the ones to come dashed."""
    xs, ys = [x for x, _ in spots], [y for _, y in spots]
    r = min(w / ((max(xs) - min(xs) + 1) * 3 ** .5), h / ((max(ys) - min(ys)) * 1.5 + 2), 34) * .97
    ox, oy = w / 2 - (max(xs) + min(xs)) / 2 * 3 ** .5 * r, h / 2 - (max(ys) + min(ys)) / 2 * 1.5 * r
    out = []
    for i, (x, y) in enumerate(spots):
        cx, cy = ox + x * 3 ** .5 * r, oy + y * 1.5 * r
        have = i < done
        look = f'fill="{missions[i]["color"]}" fill-opacity=".3" stroke-width="1.8"' if have else 'fill="none" stroke-width="1.2" stroke-dasharray="4 3"'
        out.append(f'<polygon points="{hexagon(cx, cy, r * .97)}" stroke="{INK}" {look}/>'
                   + (text(round(cx, 1), round(cy + r * .24, 1), str(missions[i]["mission"]), round(r * .7, 1), "middle", True) if have else ""))
    return (f'<figure><svg viewBox="0 0 {w} {h}" aria-hidden="true" font-family="Nunito, sans-serif" fill="{INK}">{"".join(out)}</svg>'
            f'<figcaption>{e(name)}</figcaption></figure>')


def walls(missions: list) -> str:
    return '<div class="walls">' + "".join(wall(n, done, spots, missions) for n, done, spots in WALLS) + "</div>"


# ---------- things to build with a patch ----------

CARD, WOOD, CLAY = "#f1e2c8", "#b98a4e", "#c9b6e4"


def _hex(cx, cy, r, fill="#dbe5fa", n="", dash="") -> str:
    return (f'<polygon points="{hexagon(cx, cy, r)}" fill="{fill}" stroke="{INK}" stroke-width="1.8" stroke-linejoin="round"{f" stroke-dasharray=\"{dash}\"" if dash else ""}/>'
            + (text(cx, round(cy + r * .22, 1), n, round(r * .62, 1), "middle", True) if n else ""))


def _pick(*pts) -> str:
    return line(*pts, width=4, stroke=WOOD)


def _backing() -> str:
    """Cardboard seen from its edge: two flat layers with a wavy one between, and the patch on top."""
    wave = "M22 78" + "".join(f"q7 {-22 if i % 2 == 0 else 22} 14 0" for i in range(12))
    return (box(22, 40, 168, 6, fill="#dbe5fa", width=1.4, r=1) + text(196, 47, "patch", 11) + box(22, 58, 168, 6, fill=CARD, width=1.4, r=1)
            + f'<path d="{wave}" fill="none" stroke="{INK}" stroke-width="2"/>' + box(22, 92, 168, 6, fill=CARD, width=1.4, r=1)
            + text(196, 82, "wavy", 11) + text(196, 95, "layer", 11) + line((106, 24), (106, 34)) + line((101, 29), (106, 35), (111, 29)))


def _legs() -> str:
    return (_pick((92, 84), (84, 122)) + _pick((128, 84), (136, 122)) + _hex(110, 58, 42, n="1")
            + "".join(f'<ellipse cx="{x}" cy="124" rx="17" ry="9" fill="{CLAY}" stroke="{INK}" stroke-width="1.6"/>' for x in (83, 137)) + text(166, 128, "clay", 11))


def _tower() -> str:
    r = 27
    dx, dy = 3 ** .5 * r / 2 + 3, 1.5 * r + 4
    spots = [(110 - dx, 98), (110 + dx, 98), (110, 98 - dy)]
    joins = [((110 - 13, 98), (110 + 13, 98)), ((110 - dx + 7, 98 - dy / 2 + 11), (110 - 7, 98 - dy / 2 - 11)), ((110 + dx - 7, 98 - dy / 2 + 11), (110 + 7, 98 - dy / 2 - 11))]
    return "".join(_hex(x, y, r, WALL_TINTS[i]) for i, (x, y) in enumerate(spots)) + "".join(_pick(*j) for j in joins) + "".join(
        text(x, y + (14 if i < 2 else -4), str(i + 1), 15, "middle", True) for i, (x, y) in enumerate(spots))


def _spinner() -> str:
    corners = [tuple(map(float, p.split(","))) for p in hexagon(62, 72, 44).split()]
    lines = "".join(line(corners[i], corners[i + 3], width=1.2, stroke=SOFT, dash="4 3") for i in range(3))
    top = _pick((166, 36), (166, 112)) + box(128, 70, 76, 9, fill=CARD, r=2)
    spin = f'<path d="M140 54A28 9 0 0 1 192 54" fill="none" stroke="{INK}" stroke-width="1.8"/>' + line((186, 47), (193, 55), (183, 58))
    return _hex(62, 72, 44, CARD) + lines + f'<circle cx="62" cy="72" r="5" fill="{WOOD}" stroke="{INK}" stroke-width="1.4"/>' + top + spin


WALL_TINTS = ("#dbe5fa", "#cfece7", "#f3dcc4")
IDEAS = [
    (_backing, "Stiff", "Cut around the patch with room to spare and glue it to cardboard. When it's dry, cut both along the dashed line."),
    (_legs, "Standing", "Push two toothpicks up into the cardboard's wavy layer. Stand them in clay."),
    (_tower, "Joined", "Push a toothpick halfway into one patch and halfway into the next. Go for a tower, a wall or a 3D shape."),
    (_spinner, "Spinning", "On the back, join opposite corners with three lines. They cross at the exact center: push a short toothpick halfway through there, and spin it."),
]


def ideas() -> str:
    return '<div class="walls ideas">' + "".join(
        f'<figure><svg viewBox="0 0 230 138" aria-hidden="true" font-family="Nunito, sans-serif" fill="{INK}">{draw()}</svg>'
        f'<figcaption>{e(name)}</figcaption><p>{e(words)}</p></figure>' for draw, name, words in IDEAS) + "</div>"


ART = {"screen-cables": screen_cables}
