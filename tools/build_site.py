"""Build the public site from kit/: the kid page and the build guide. Output goes to site/dist/.

    uv run python tools/build_site.py

Nothing here is written by hand: change kit/*.yaml and rebuild. GitHub Pages publishes site/dist.
The business pricing model is not part of this site; it stays private.
"""
from __future__ import annotations

import html
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlencode

import yaml
from opencrate.disclaimer import disclaimer_html as _disclaimer_html
from opencrate.kit import load as _load_kit
from opencrate.review import review_source as _review_source
from opencrate.review import with_review_loader as _with_review_loader

sys.path.insert(0, str(Path(__file__).resolve().parent))
import book_art  # noqa: E402  (the mission books' drawings)
import lid  # noqa: E402  (the lid pieces and the short links, tools/lid.py)
from theme import SITE, THEME, with_theme  # noqa: E402  (the design system on every page; see tools/theme.py)
from opencrate import design  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
KIT, DIST = ROOT / "kit", ROOT / "site" / "dist"
REPO = "opencrates/skywave"
WHO = {"kid": "Kid", "grown-up": "Grown-up", "grown-up helps": "Kid, grown-up helps", "together": "Together"}
e = html.escape


def kit_version() -> str:
    try:
        return subprocess.run(["git", "describe", "--tags", "--always", "--dirty"], cwd=ROOT, capture_output=True, text=True).stdout.strip() or "dev"
    except OSError:
        return "dev"


def load():
    parts = yaml.safe_load((KIT / "parts.yaml").read_text())
    features = {f["id"]: f for f in yaml.safe_load((KIT / "features.yaml").read_text())["features"]}
    missions = [yaml.safe_load(p.read_text()) for p in sorted((KIT / "missions").glob("*.yaml"))]
    return parts, features, missions


def load_software() -> dict:
    """kit/software.yaml: the grown-up's one-time software setup before Box 1 (guide/software.html, START-HERE.txt)."""
    return yaml.safe_load((KIT / "software.yaml").read_text())


def escaped(v):
    """Every string in kit data, HTML-escaped: shown through innerHTML it reads exactly as written."""
    if isinstance(v, str):
        return e(v, quote=True)
    if isinstance(v, list):
        return [escaped(x) for x in v]
    if isinstance(v, dict):
        return {k: escaped(x) for k, x in v.items()}
    return v


def prep_time(m) -> str:
    """The grown-up's prep for a box, as kit/missions says: 'about 75 min', marked as an estimate until timed."""
    p = m["prep"]
    return f"about {p['minutes']} min" + ("" if p.get("timed") else " (estimate)")


def prep_average(missions) -> int:
    """The average prep per box, to the nearest 5 minutes."""
    return 5 * round(sum(m["prep"]["minutes"] for m in missions) / len(missions) / 5)


STAR_NAMES = ("Get it working", "Figure it out", "Push it further")      # every mission's three levels, in order


def kid_page(missions, parts_doc=None) -> str:
    powers = [{"n": m["mission"], "name": m["name"], "icon": m["icon"], "color": m["color"], "val": m["page"]["tile"],
               "doit": m["page"]["pitch"], "mins": m["build_minutes"], "build": m["page"]["build"],
               "items": m["page"]["box_items"], "bonus": m["page"].get("bonus"), "fact": m["page"]["fact"], "freq": m["freq"],
               "label": m["page"].get("label"), "prep": prep_time(m),
               "levels": [{"n": lv["level"], "name": lv["name"], "summary": lv["summary"]} for lv in m.get("levels") or []]
               # until a mission's levels are written, its card shows the first drafts of its three stars
               or [{"n": i, "name": name, "summary": text} for i, (name, text) in enumerate(zip(STAR_NAMES, m["page"].get("stars") or []), 1)],
               "draft": not m.get("levels")}
              for m in missions]
    tpl = (ROOT / "site/templates/kid.html").read_text()
    # the page shows kit text as HTML; check.py keeps it plain words, and this makes sure even if it's skipped
    powers = escaped(powers)
    # "</" can't appear inside a <script>, or kit text could end the script early
    data = json.dumps(powers, ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\!--")
    page = tpl.replace("/*POWERS*/[]", data)
    # the grown-up numbers come from the same parts list as the crate guide, so the two pages always agree
    parts_doc = parts_doc or load()[0]
    cost = {m["mission"]: box_cost(box_rows(parts_doc, m["mission"])) for m in missions}
    later = sorted(v for n, v in cost.items() if n != 1)
    big = max(cost, key=cost.get)
    name = {m["mission"]: m["name"] for m in missions}
    for k, v in {"YEAR": usd(sum(cost.values()), False), "BOX1": usd(cost.get(1, 0), False),
                 "BIGGEST": e(f"Box {big} ({name[big]}): {usd(cost[big], False)}"),
                 "TYPICAL": usd(later[len(later) // 2] if later else 0, False)}.items():
        page = page.replace(f"<!--{k}-->", v)
    return page




def page(title: str, body: str, depth: int = 1, css: str = "", patterns=("build-guide",)) -> str:
    """A build-guide page: the shared build-guide pattern from the design system (tools/theme.py), plus any CSS of
    the page's own (tokens only)."""
    up = "../" * depth
    marks = "".join(f"<!--oc:pattern:{p}-->" for p in patterns)
    style = f"<style>{css}</style>" if css else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)}</title>{marks}{style}</head><body class="ocp-build"><div class="wrap"><p class="nav"><!--THEME--></p>{body}</div></body></html>"""


def issue_link(step_id: str, title: str, version: str, worked: bool) -> str:
    label = "worked" if worked else "stuck"
    q = {"title": f"[{step_id}] {'Worked' if worked else 'Stuck'}: {title}", "labels": f"feedback,{label}",
         "body": f"Step: {step_id}\nKit version: {version}\n\nWhat happened:\n\nPhoto (optional, drag it here):\n"}
    return f"https://github.com/{REPO}/issues/new?{urlencode(q)}"


def guide_index(missions, version, software: dict | None = None) -> str:
    rows = []
    first = (f'<p class="oc-card"><b>Before Box {software["before_mission"]}:</b> <a href="software.html">{e(software["title"])}</a>. '
             f'Once, on your own computer.</p>' if software else "")
    for m in missions:
        g = m.get("guide", {})
        st = g.get("status", "not-written")
        badge = {"ready": '<span class="oc-tag oc-tag--ok">Family-tested</span>', "draft": '<span class="oc-tag oc-tag--warn">Draft: help us test it</span>'}.get(st, '<span class="oc-tag">Coming</span>')
        name = f'<a href="m{m["mission"]:02d}.html">Mission {m["mission"]}: {e(m["name"])}</a>' if g.get("steps") else f'Mission {m["mission"]}: {e(m["name"])}'
        rows.append(f"<li><span>{name}<br><span class='meta'>Grown-up prep {e(prep_time(m))} · <a href='m{m['mission']:02d}-lid.html'>lid pieces to print</a></span></span>{badge}</li>")
    body = f"""<div class="top"><div><span class="oc-eyebrow">Skywave build guide · kit {e(version)}</span><h1>Build it with your kid</h1></div></div>
<p class="oc-lede">Every step, every part and where to buy it. Each family orders its own parts. This guide is being tested by a few families now: if a step works or trips you up, the buttons under it tell us, and that's how a step earns its Family-tested badge.</p>
{first}<ul class="missions">{''.join(rows)}</ul>
<p class="meta">Built from the kit's source files, so the parts lists here always match the guide steps and the Command Center software.</p>"""
    return page("Skywave build guide", body)


def part_row(r: dict) -> str:
    price = f"${r['price']:.2f}" if r["price"] else "optional"
    if r.get("price_status") == "test":
        price += '<br><span class="oc-tag oc-tag--warn">fit being tested</span>'
    elif r.get("price_status") == "est":
        price += '<br><span class="oc-tag">estimate</span>'
    buy = f'<a href="{e(r["link"])}">Buy</a>' if r.get("link") else ""
    return (f"<tr><td><b>{e(r['name'])}</b><br><span class='meta'>{e(r['model'])}</span></td>"
            f"<td>{e(r['job'])}</td><td class='num'>{price}</td><td>{buy}</td></tr>")


def mission_page(m, parts, features, version, software: dict | None = None) -> str:
    n = m["mission"]
    rows = [r for pm in parts["missions"] if pm["mission"] == n for r in pm["rows"] if "id" in r and r.get("kind") != "shipping"]
    by_id = {r["id"]: r for r in rows}
    total = sum(r["price"] for r in rows if r.get("kind") == "part")
    trs = "".join(part_row(r) for r in rows)
    g = m["guide"]
    steps = []
    for i, st in enumerate(g["steps"], 1):
        chips = "".join(f'<span class="oc-chip">{e(by_id[p]["name"])}</span>' for p in st.get("parts", []) if p in by_id)
        badges = []
        if st.get("bench"):
            badges.append('<span class="oc-tag oc-tag--ok">Software bench-tested</span>')
        if st.get("verify"):
            badges.append(f'<span class="oc-tag oc-tag--warn">To verify: {e(st["verify"])}</span>')
        coming = [features[f]["title"] for f in st.get("features", []) if features.get(f, {}).get("status") == "planned"]
        if coming:
            badges.append(f'<span class="oc-tag oc-tag--warn">Software coming: {e("; ".join(coming))}</span>')
        steps.append(f"""<div class="oc-card step" id="{st['id']}"><div class="num-circle">{i}</div><div>
<h3>{e(st['title'])}</h3><div class="meta">{e(WHO.get(st['who'], st['who']))} · about {st['minutes']} min · step {e(st['id'])}</div>
{f'<div class="chips">{chips}</div>' if chips else ''}<p>{e(st['text'])}</p>{actions(st)}{step_art(st)}
<div class="photo">Photo from the test build goes here</div>
<div class="check"><b>Check it works:</b> {e(st['check'])}</div>
<div class="badges">{''.join(badges)}</div>
<p class="feedback"><a href="{e(issue_link(st['id'], st['title'], version, True))}">This step worked</a> · <a href="{e(issue_link(st['id'], st['title'], version, False))}">I got stuck</a></p>
</div></div>""")
    mins = sum(s["minutes"] for s in g["steps"])
    sw_link = (f' <a href="software.html">{e(software["title"])}: step by step</a>.'
               if software and software.get("before_mission") == n else "")
    body = f"""<div class="top"><div><span class="oc-eyebrow">Mission {n} · {e(m['freq'])} · kit {e(version)}</span><h1>{e(m['name'])}</h1></div>
<span class="oc-tag {'oc-tag--ok' if g['status'] == 'ready' else 'oc-tag--warn'}">{'Family-tested' if g['status'] == 'ready' else 'Draft: help us test it'}</span></div>
<p class="oc-lede">{e(m['page']['pitch'])}</p>
<p class="noprint"><a href="m{n:02d}-book.html">Print the kid's mission book</a> (build steps, levels and field notes, folded into a booklet) · <button class="oc-btn oc-btn--sm oc-btn--secondary" type="button" onclick="print()">Print this guide</button></p>
<h2>What to buy</h2><div class="oc-card"><div class="scroll"><table><thead><tr><th>Part</th><th>What it does</th><th>Price</th><th></th></tr></thead><tbody>{trs}</tbody></table></div>
<p class="meta">About ${total:,.0f} in parts before shipping. Prices are US retail at quantity 1, checked at the store; shipping depends on your address.</p></div>
<h2>Before build day</h2><div class="oc-card"><p class="prep">Grown-up prep: {e(prep_time(m))}. {e(m['prep']['what'])}</p>{e(g.get('grown_up_prep', ''))}{sw_link}</div>
<h2>Build it · about {mins} minutes</h2>{''.join(steps)}{levels_section(m) if m.get("levels") else ""}"""
    return page(f"Mission {n}: {m['name']} · Skywave guide", body, css=LEVEL_CSS)


def lid_page(m, missions) -> str:
    """guide/mNN-lid.html: the two 9 x 6 inch sheets for this mission's box lid (inside and outside), to print and glue."""
    n, ico = m["mission"], icons()
    tagline = first_sentence(m["page"]["pitch"])
    frames = "".join(f'<div class="sheet"><div class="frame"><i class="crop tl"></i><i class="crop tr"></i><i class="crop bl"></i><i class="crop br"></i>{piece}</div></div>'
                     for piece in (lid.inside(m, missions, ico, tagline), lid.outside(m, patch_svg(m, cut=False), ico.get("logo", ""), tagline)))
    where = ("the step-by-step build guide" if lid.has_steps(m)
             else "this mission's tile on the kid page, until its build guide is written (the short link then moves by itself)")
    body = f"""<div class="top"><div><span class="oc-eyebrow">Mission {n} · Box {n} of 12</span><h1>{e(m['name'])}: lid pieces</h1></div></div>
<div class="lid-help"><p class="oc-lede">Two sheets for the box lid, each 9 by 6 inches: the inside shows the screen and a QR code, the outside covers whatever is printed on the lid. A grown-up prints and glues them while packing the box.</p>
<ol><li>Print this page at 100% (no "fit to page") on letter or A4 paper, landscape. Turn on background graphics if your browser asks.</li>
<li>Cut along the lines that join the corner marks. The color runs a little past them, so a crooked cut still looks right.</li>
<li>Glue the inside sheet to the lid's inside and the outside sheet to the lid's top. Check the QR code with a phone before you close the box: it opens {where}.</li></ol>
<p class="noprint"><button class="oc-btn" type="button" onclick="print()">Print both sheets</button></p></div>
<div class="sheets">{frames}</div>"""
    return page(f"Mission {n}: {m['name']} lid pieces · Skywave", body, css=lid.LID_CSS)


def box_page(m) -> str:
    """box/N/index.html: the short link on the lid, which forwards a phone to the mission's best page."""
    head, body = lid.redirect_parts(m)
    return page(f"Mission {m['mission']}: {m['name']} · Skywave", body, depth=2).replace("</head>", head + "</head>", 1)


SOFTWARE_CSS = """
.step>div{min-width:0}.step a{overflow-wrap:anywhere}
.cmd{font:var(--oc-text-base-sm) var(--oc-font-mono);background:var(--oc-sunken);border-radius:10px;padding:10px var(--oc-space-3);margin:10px 0;overflow-x:auto;white-space:pre}
.need{padding-left:var(--oc-space-5);margin:0}.need li{margin:var(--oc-space-1) 0}
.trouble h3{margin:0}.trouble p{margin:var(--oc-space-1) 0 0}
"""


def software_page(sw: dict, version: str) -> str:
    """guide/software.html: Raspberry Pi OS and Skywave's software on the memory card, from kit/software.yaml."""
    steps = []
    for i, st in enumerate(sw["steps"], 1):
        cmds = "".join(f'<pre class="cmd">{e(c)}</pre>' for c in st.get("commands", []))
        link = f'<p><a href="{e(st["link"])}">{e(st["link"].removeprefix("https://"))}</a></p>' if st.get("link") else ""
        badge = f'<div class="badges"><span class="oc-tag oc-tag--warn">To verify: {e(st["verify"])}</span></div>' if st.get("verify") else ""
        steps.append(f"""<div class="oc-card step" id="{e(st['id'])}"><div class="num-circle">{i}</div><div>
<h3>{e(st['title'])}</h3><div class="meta">Grown-up · step {e(st['id'])}</div>
<p>{e(st['text'])}</p>{cmds}{link}
<div class="check"><b>Check it works:</b> {e(st['check'])}</div>{badge}
<p class="feedback"><a href="{e(issue_link(st['id'], st['title'], version, True))}">This step worked</a> · <a href="{e(issue_link(st['id'], st['title'], version, False))}">I got stuck</a></p>
</div></div>""")
    need = "".join(f"<li>{e(x)}</li>" for x in sw["you_need"])
    troubles = "".join(f'<div class="oc-card trouble"><h3>{e(t["problem"])}</h3><p>{e(t["fix"])}</p></div>' for t in sw["troubles"])
    n = sw["before_mission"]
    ok = sw["status"] == "ready"
    body = f"""<div class="top"><div><span class="oc-eyebrow">Before Box {n} · kit {e(version)}</span><h1>{e(sw['title'])}</h1></div>
<span class="oc-tag {'oc-tag--ok' if ok else 'oc-tag--warn'}">{'Family-tested' if ok else 'Draft: help us test it'}</span></div>
<p class="oc-lede">{e(sw['lede'])}</p>
<p class="noprint"><button class="oc-btn oc-btn--sm oc-btn--secondary" type="button" onclick="print()">Print these steps</button> · <a href="m{n:02d}.html">Box {n}'s build guide</a></p>
<h2>What you need</h2><div class="oc-card"><ul class="need">{need}</ul></div>
<h2>Steps</h2>{''.join(steps)}
<h2>On build day</h2><div class="oc-card"><p>{e(sw['build_day'])}</p></div>
<h2>If something goes wrong</h2>{troubles}
<p class="meta">{e(sw['coming'])}</p>"""
    return page(f"{sw['title']} · Skywave guide", body, css=SOFTWARE_CSS)


def actions(st) -> str:
    """A step's single actions, each with a box to tick. {"head": "..."} starts a new group."""
    out, opened = "", False
    for x in st.get("do", []):
        head = isinstance(x, dict)
        if head or not opened:
            out += ("</ul>" if opened else "") + (f"<h4>{e(x['head'])}</h4>" if head else "") + '<ul class="boxes">'
            opened = True
        if not head:
            out += f"<li>{e(x)}</li>"
    return out + ("</ul>" if opened else "")


def step_art(st) -> str:
    """The drawing or the key a step asks for."""
    out = f'<div class="art-box">{book_art.ART[st["diagram"]]()}</div>' if st.get("diagram") else ""
    return out + (calendar_key() if st.get("calendar_marks") else "")


CALENDAR_KEY = [("best", "Sparkle: one of the best nights for stars. The sky should be clear, with little moonlight."),
                ("maybe", "Outline sparkle: little moonlight, but it's too early to know about clouds."),
                ("cloudy", "Cloud: little moonlight, but clouds are forecast."),
                ("rocket", "Rocket: a launch that day."), ("meteor", "Shooting star: a meteor shower's best night.")]


def calendar_key() -> str:
    """What the sky calendar's marks mean, with the marks themselves taken from Command Center's screen code."""
    js = (ROOT / "apps/center/ui/app.js").read_text()
    svg = {k: re.search(rf"^  {k}: `(<svg.*?</svg>)`", js, re.M)[1] for k, _ in CALENDAR_KEY}
    return ('<div class="key"><h4>What the marks on a day mean</h4><ul>'
            + "".join(f"<li>{svg[k]}<span>{e(words)}</span></li>" for k, words in CALENDAR_KEY) + "</ul></div>")


EVIDENCE = {"device": "Command Center checks it", "checked": "Checked against the real sky",
            "predict": "The kid predicts first, then the sky is checked", "honor": "On the kid's honor"}
STAR = ('<svg class="star" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.6l2.8 6 6.6.8-4.9 4.5 1.3 6.5L12 17.2l-5.8 '
        '3.2 1.3-6.5-4.9-4.5 6.6-.8z" fill="none" stroke="currentColor" stroke-width="1.4"/></svg>')


NEEDS = {"sky": " · needs a clear sky", "event": " · needs the right night"}


def task_item(t: dict) -> str:
    alt = f"<br><span class='meta'>{e(t['alt'])}</span>" if t.get("alt") else ""
    return f"<li><b>{e(t['text'])}</b><br><span class='meta'>{EVIDENCE[t['evidence']]}{NEEDS.get(t.get('needs'), '')}</span>{alt}</li>"


def levels_section(m) -> str:
    """The guide's levels: what each task asks and how Command Center checks it."""
    n, out = m["mission"], []
    for lv in m["levels"]:
        rule = "All of these on build day." if lv["level"] == 1 else "Any two earn the star; the third stays open for when the sky cooperates."
        tasks = "".join(task_item(t) for t in lv["tasks"])
        out.append(f"""<div class="oc-card level"><div class="lv-head">{STAR}<div><span class="oc-eyebrow">Level {lv['level']}</span><h3>{e(lv['name'])}</h3></div></div>
<p>{e(lv['summary'])} <span class="meta">{rule}</span></p><ul class="tasks">{tasks}</ul></div>""")
    return (f"""<h2>Three levels</h2><p class="oc-lede">After the build, each mission has three levels that go deeper: get it working, figure it out, push it further. Each one opens the next, and stars show on the Command Center tile. <a href="m{n:02d}-book.html">Print the mission book</a> for your kid to color in each star and write the date.</p>"""
            + "".join(out))


def icons() -> dict[str, str]:
    """The mission icons, taken from the kid page's own SVG symbols, so the book and page always match."""
    tpl = (ROOT / "site/templates/kid.html").read_text()
    return {name: f'<svg width="24" height="24" viewBox="{vb}"{attrs}>{body}</svg>'
            for name, vb, attrs, body in re.findall(r'<symbol id="i-([\w-]+)" viewBox="([^"]+)"([^>]*)>(.*?)</symbol>', tpl, re.S)}


# Patches are pointy-top hexagons, all one size, so cut-out patches fit together on a wall. It's the biggest that fits a
# book page with room for a home printer's margins: HEX_W wide and HEX_H tall (a hexagon's width is its height x sqrt(3)/2).
HEX_W, HEX_H = 4.9, round(4.9 * 2 / 3 ** .5, 4)       # inches
HEX_VB = "0 0 173.2 200"                              # the same ratio, in the SVG's own units


def hex_points(r: float) -> str:
    """A pointy-top hexagon around the middle of HEX_VB, r from the centre to each corner."""
    import math
    return " ".join(f"{86.6 + r * math.cos(math.radians(a)):.1f},{100 + r * math.sin(math.radians(a)):.1f}"
                    for a in (-90, -30, 30, 90, 150, 210))


def patch_svg(m, size: str = "100%", colour: bool = True, cut: bool = True) -> str:
    """A hexagonal mission patch: icon, name and number, to color in. With `cut`, a dashed outer edge to cut along."""
    icon = icons().get(m["icon"], "")
    fill = m["color"] if colour else "none"
    edge = 'stroke="currentColor" stroke-width="2" stroke-dasharray="6 5"' if cut else 'stroke="none"'
    return f"""<svg class="patch" viewBox="{HEX_VB}" width="{size}" aria-hidden="true">
<polygon points="{hex_points(98.5)}" fill="{fill}" fill-opacity="{.18 if colour else 0}" {edge}/>
<polygon points="{hex_points(86)}" fill="none" stroke="currentColor" stroke-width="2.5"/>
<g transform="translate(50.6 40) scale(3)" color="currentColor">{icon}</g>
<text x="86.6" y="138" text-anchor="middle" font-family="Chakra Petch, sans-serif" font-weight="700" font-size="16" fill="currentColor">{e(m['name'].upper())}</text>
<text x="86.6" y="157" text-anchor="middle" font-family="JetBrains Mono, monospace" font-size="11" fill="currentColor">MISSION {m['mission']}</text></svg>"""


def chunk(items: list, size, budget: int, alone=lambda it: False) -> list[list]:
    """Group items into pages so each page's text stays under a budget. An item that stands `alone` gets its own page
    (its drawing goes on the next one)."""
    pages, cur, used = [], [], 0
    for it in items:
        n = size(it)
        if cur and (used + n > budget or alone(it) or alone(cur[-1])):
            pages.append(cur)
            cur, used = [], 0
        cur.append(it)
        used += n
    return pages + ([cur] if cur else [])


def book_pages(m, parts, all_missions) -> list[str]:
    """The mission book's pages in reading order, each one half a sheet of letter paper (5.5 x 8.5 in)."""
    n, g = m["mission"], m["guide"]
    box = [r for pm in parts["missions"] if pm["mission"] == n for r in pm["rows"] if r.get("kind") == "part"]
    maybe = [r["name"] for r in box if r.get("id") in g.get("maybe_at_home", [])]
    sure = [r["name"] for r in box if r["name"] not in maybe]
    ticks = lambda names: f"<ul class='boxes'>{''.join(f'<li>{e(x)}</li>' for x in names)}</ul>"
    lists = f"<h2>What's in the box</h2>{ticks(sure)}"
    if maybe:
        lists += f"<h3>In the box, or already at home</h3>{ticks(maybe)}"
    if g.get("from_home"):
        lists += f"<h3>From around the house</h3>{ticks(g['from_home'])}"
    pages = [f"""<div class="cover"><span class="oc-eyebrow">Skywave · Mission {n} · {e(m['freq'])}</span><h1>{e(m['name'])}</h1>
<p class="oc-lede">My mission book</p><div class="cover-patch">{patch_svg(m, cut=False)}</div><p class="who">This book belongs to: ____________________</p></div>""",
             f"""<h2>Before build day</h2><p class="small"><b>For your grown-up ({e(prep_time(m))}).</b> {e(g.get('grown_up_prep', ''))}</p>
{lists}"""]
    code_at = code_step(m)
    if m.get("unlock") and code_at is None:
        pages.append(unlock_page(m))
    steps = list(enumerate(g["steps"], 1))

    def size(item) -> int:                              # how much of a page a step takes, in characters of text
        st = item[1]
        acts = sum(len(x["head"] if isinstance(x, dict) else x) + 40 for x in st.get("do", []))
        return len(st["text"]) + len(st["check"]) + 160 + acts + (550 if st.get("calendar_marks") else 0) + (500 if code_at and st.get("id") == code_at else 0)
    for group in chunk(steps, size, 1900, alone=lambda item: item[1].get("diagram")):
        pages.append("".join(f"""<div class="bstep"><b class="num">{i}</b><div><h3>{e(st['title'])}</h3>
<p class="meta">{e(WHO.get(st['who'], st['who']))} · about {st['minutes']} min</p><p>{e(st['text'])}</p>{actions(st)}
<p class="check">☐ <b>Check it works:</b> {e(st['check'])}</p>{calendar_key() if st.get('calendar_marks') else ''}</div></div>{unlock_page(m) if code_at and st.get('id') == code_at else ''}""" for i, st in group))
        pages += [f'<h2>Step {i}: the picture</h2>{step_art(st)}' for i, st in group if st.get("diagram")]      # the facing page
    for lv in m.get("levels") or []:
        pages.append(f"""<div class="b-level"><div class="lv-top">{STAR}<div><span class="oc-eyebrow">Level {lv['level']}</span><h2>{e(lv['name'])}</h2></div></div>
<p>{e(lv['summary'])}</p><p class="date">Date I earned this star: ______________</p>
<ul class="boxes">{''.join(f'<li>{e(t["text"])}</li>' for t in lv['tasks'])}</ul>
<p class="small">{'All three on build day.' if lv['level'] == 1 else 'Any two earn the star.'} Color in the star when Command Center lights it up.</p></div>""")
    rows = "".join("<tr><td></td><td></td><td></td><td></td><td class='pts'>ground · low · half · high · up</td></tr>" for _ in range(13))
    notes = f"""<h2>Field notes</h2><p class="small">Take this outside. Write down when you looked, then log it on Command Center tonight or tomorrow morning. The sun sets in the west.</p>
<table><thead><tr><th>Date</th><th>Time</th><th>What I saw</th><th>Facing</th><th>How high (circle)</th></tr></thead><tbody>{rows}</tbody></table>"""
    pages.append(notes)
    # the patch fills the back cover; cutting it out goes through this page too, so it only holds what's read before
    end = [f"""<h2>Build with your patches</h2><p>A patch can be more than paper. All you need is glue, toothpicks and some cardboard your grown-up says you can cut.</p>
{book_art.ideas()}
<p class="small"><b>With a grown-up:</b> cardboard is tough to cut, and toothpicks are sharp. Snip off any points that stick out.</p>
<p><b>Puzzle:</b> can you join patches into a ball, using only hexagons? Look closely at a soccer ball for a clue.</p>""",
           f"""<h2>Your mission patch</h2><p>It's on the back cover, and it's yours once you finish Mission {n}.</p>
<ol><li>Read this page first: the scissors go through it too.</li><li>Color the patch in, if you like.</li>
<li>Cut along the dashed line. For a stiff one, glue it to cardboard first: see the page beside this one.</li><li>Put it on your wall. Ask your grown-up what to stick it up with.</li></ol>
<h3>Every patch fits with every other</h3><p>There are {len(all_missions)}, one for each mission. Here are some ways your wall could grow. What else can you think of?</p>
{book_art.walls(all_missions)}""",
           f"""<div class="patch-spot">{patch_svg(m)}</div><p class="back-line small">Cut along the dashed line. Before you do, see the two pages inside.<br>Mission {n} of {len(all_missions)} · opencrates.org/skywave</p>"""]
    while (len(pages) + len(end)) % 4:
        pages.append('<h2>Notes</h2><div class="lines"></div>')            # a booklet needs a multiple of 4 pages
    return pages + end


def code_step(m) -> str | None:
    """The step where Mission 1's code is typed, so the book prints the code right there. Later missions' codes are typed
    before the build starts."""
    ids = [st.get("id") for st in m["guide"].get("steps") or [] if "setup-screen" in st.get("features", [])]
    return ids[0] if ids else None


def unlock_page(m) -> str:
    """The end of the book's first chapter: the mission's unlock code. Typing it into Command Center wakes the mission up
    BEFORE the hardware goes on; it waits, asleep, until the kid says the module is plugged in."""
    u = m["unlock"]
    digits = "".join(f"<b>{e(d)}</b>" for d in u["code"])
    if m["mission"] == 1:
        return (f"""<div class="code-here"><h2>Your mission code</h2>
<div class="unlock-code" aria-label="Mission 1 unlock code">{digits}</div>
<p class="small">Where the number comes from: {e(u['why'])}.</p></div>""")
    return (f"""<h2>Your mission code</h2><p>You've read the plan. Now wake up Mission {m['mission']}.</p>
<div class="unlock-code" aria-label="Mission {m['mission']} unlock code">{digits}</div>
<p class="small">Where the number comes from: {e(u['why'])}.</p>
<ol class="small"><li>On Command Center, tap a locked mission patch and type the number on the pad.</li>
<li>The {e(m['name'])} tile wakes up, then waits. It won't look for anything yet.</li>
<li>Build. When you reach the plug-in step, tap <b>Plugged in</b> on the tile and Command Center checks for your hardware.</li></ol>""")


def booklet_order(n: int) -> list[tuple[int, int]]:
    """The page pairs for each printed side, so a double-sided stack folds into a book (saddle stitch).
    Side 1 of sheet k: last-but-2k on the left, 2k+1 on the right; side 2: 2k+2 left, last-1-2k right (1-based)."""
    out = []
    for k in range(n // 4):
        out += [(n - 2 * k, 2 * k + 1), (2 * k + 2, n - 1 - 2 * k)]
    return out


def book_page(m, parts=None, all_missions=None) -> str:
    """The mission book, printed at home. On screen the pages read in order; printed, they come out in booklet
    order (fold the stack in half) or two to a sheet in reading order (cut and stack)."""
    parts = parts or load()[0]
    all_missions = all_missions or load()[2]
    pages = book_pages(m, parts, all_missions)
    n = len(pages)
    page = lambda i: f'<section class="page" data-page="{i}">{pages[i - 1]}<span class="folio">{i}</span></section>'
    screen = "".join(page(i) for i in range(1, n + 1))
    booklet = "".join(f'<div class="side">{page(a)}{page(b)}</div>' for a, b in booklet_order(n))
    single = "".join(f'<div class="side">{page(i)}{page(i + 1)}</div>' for i in range(1, n + 1, 2))
    how = f"""<div class="howto noprint"><span class="oc-eyebrow">Skywave · Mission {m['mission']}</span><h1>{e(m['name'])}: mission book</h1>
<p class="oc-lede">{n} pages, half the size of a sheet of letter paper. Print it at home: no phone or computer needed at the build table.</p>
<div class="modes" role="radiogroup" aria-label="How to print">
<label><input type="radio" name="mode" value="booklet" checked> <b>As a booklet</b>: print double-sided, flipping on the short edge, on {n // 4} sheets. Fold the stack in half. Staple the fold twice, or punch two holes on the fold and tie them with string, kite string or dental floss.</label>
<label><input type="radio" name="mode" value="single"> <b>One side only</b>: {n // 2} sheets, two pages each in reading order. Cut each sheet in half, stack the pages, and staple the top corner.</label></div>
<p><button class="oc-btn" type="button" onclick="print()">Print</button></p></div>"""
    script = """<script>for (const r of document.querySelectorAll('[name=mode]')) r.addEventListener('change', () => { document.body.dataset.mode = r.value; });</script>"""
    body = f'{how}<div class="screen-pages noprint">{screen}</div><div class="print-booklet">{booklet}</div><div class="print-single">{single}</div>{script}'
    return page_html(f"Mission {m['mission']}: {m['name']} mission book · Skywave", body, m["color"])


def page_html(title, body, color):
    return (page(title, body, css=BOOK_CSS, patterns=("build-guide", "mission-book"))
            .replace('<div class="wrap">', f'<div class="wrap book ocp-book" style="--mission:{e(color)}">', 1))


BOOK_CSS = """
/* Skywave's own book pieces, on the shared mission-book pattern: the patch, the unlock code, the levels. Paper stays
   paper in dark mode, so these use the print-* tokens. */
@media (max-width:600px){.ocp-book .screen-pages .cover{grid-template-columns:minmax(0,1fr)}.ocp-book .screen-pages .cover-patch{max-width:100%}}
.ocp-book .cover{display:grid;justify-items:center;text-align:center;gap:.08in;padding-top:.3in}.ocp-book .cover-patch{width:3.2in;color:var(--oc-print-ink)}
.ocp-book .cover .who{margin-top:.25in}
.ocp-book .unlock-code{display:flex;gap:min(.1in,1.5vw);justify-content:center;margin:.2in 0}
.ocp-book .unlock-code b{font:var(--oc-weight-bold) clamp(18px,7vw,.5in) var(--oc-font-mono);border:var(--oc-border-thick) solid var(--oc-print-ink);border-radius:6px;padding:.05in min(.12in,1.5vw)}
.ocp-book .lv-top{display:flex;gap:.12in;align-items:center}.ocp-book .b-level .star{width:.9in;height:.9in;color:var(--oc-print-ink)}
.ocp-book .patch-spot{position:absolute;top:.55in;left:calc(50% - HEXW / 2);width:HEXW;height:HEXH;color:var(--oc-print-ink)}.ocp-book .patch-spot>svg{width:100%;height:100%}
.ocp-book .back-line{position:absolute;left:.45in;right:.45in;top:6.75in;text-align:center}
.ocp-book .page ol{margin:.06in 0;padding-left:.25in}.ocp-book .page ol li{margin:.04in 0}.ocp-book .page h2+h3,.ocp-book .page .boxes+h3{margin-top:.12in}
.ocp-book .page h4{font-size:10.5pt;margin:.09in 0 .02in}.ocp-book .bstep .boxes{font-size:10pt;line-height:1.3}
.ocp-book .code-here{border:var(--oc-border-thick) dashed var(--oc-print-line);border-radius:10px;padding:.02in .15in .08in;text-align:center;margin-top:.1in}
.ocp-book .key ul{list-style:none;margin:0;padding:0}.ocp-book .key li{display:grid;grid-template-columns:.3in 1fr;gap:.08in;align-items:center;font-size:10pt;margin:.05in 0}.ocp-book .key svg{width:.27in;height:.27in}
.ocp-book .art{width:4.6in;height:7in;display:block;color:var(--oc-print-ink)}
.ocp-book .walls{display:grid;grid-template-columns:1fr 1fr;gap:.12in .2in;margin-top:.1in}.ocp-book .walls figure{margin:0;text-align:center}.ocp-book .walls svg{width:100%;height:1.62in;color:var(--oc-print-ink)}.ocp-book .walls figcaption{font-size:9.5pt;font-weight:var(--oc-weight-bold)}
.ocp-book .ideas{gap:.1in .25in}.ocp-book .ideas svg{height:1.35in}.ocp-book .ideas p{font-size:9.5pt;line-height:1.3;text-align:left;margin:.02in 0 0}
.ocp-book td.pts{text-align:center;vertical-align:middle;font-size:8pt}.ocp-book th{background:color-mix(in srgb,var(--mission) 12%,var(--oc-print-paper))}
/* color from the mission, always as an outline or a light tint: it's printed on a home inkjet, and dark areas soak the paper */
.ocp-book .bstep .num{background:color-mix(in srgb,var(--mission) 18%,var(--oc-print-paper));border:2px solid var(--mission);color:var(--oc-print-ink);box-sizing:border-box}
.ocp-book .bstep .check{background:color-mix(in srgb,var(--mission) 11%,var(--oc-print-paper))}.ocp-book .boxes li::before{border-color:var(--mission)}
.ocp-book .page h2{padding-bottom:.03in;border-bottom:2.5px solid color-mix(in srgb,var(--mission) 55%,var(--oc-print-paper))}.ocp-book .code-here h2,.ocp-book .b-level h2{border:0}
.ocp-book .code-here{border-color:var(--mission)}.ocp-book .unlock-code b{border-color:var(--mission);background:color-mix(in srgb,var(--mission) 8%,var(--oc-print-paper))}
.ocp-book .key svg,.ocp-book .b-level .star{color:var(--mission)}.ocp-book .b-level .star path{fill:color-mix(in srgb,var(--mission) 10%,var(--oc-print-paper))}
@media (max-width:600px){.ocp-book .screen-pages .art{width:100%;height:auto}.ocp-book .screen-pages .patch-spot{position:static;width:100%;height:auto}.ocp-book .screen-pages .back-line{position:static}}
"""
BOOK_CSS = (BOOK_CSS.replace("HEXWN", str(HEX_W)).replace("HEXHN", str(HEX_H))
            .replace("HEXW", f"{HEX_W}in").replace("HEXH", f"{HEX_H}in"))        # the patch's size, from HEX_H
LEVEL_CSS = """
.level .lv-head{display:flex;gap:var(--oc-space-3);align-items:center}.level .star{width:40px;height:40px;color:var(--oc-accent-ink)}
.tasks{padding-left:var(--oc-space-5);margin:var(--oc-space-2) 0 0}.tasks li{margin:var(--oc-space-2) 0}
.step h4{margin:var(--oc-space-3) 0 0}.step .boxes{list-style:none;padding:0;margin:var(--oc-space-2) 0}.step .boxes li{position:relative;padding-left:28px;margin:var(--oc-space-2) 0}
.step .boxes li::before{content:"";position:absolute;left:0;top:.3em;width:14px;height:14px;border:2px solid currentColor;border-radius:3px}
.step .art{width:100%;max-width:560px;height:auto;display:block;background:var(--oc-print-paper);color:var(--oc-print-ink);border-radius:12px;padding:12px;box-sizing:border-box}
.step .key ul{list-style:none;padding:0;margin:var(--oc-space-2) 0}.step .key li{display:grid;grid-template-columns:28px 1fr;gap:10px;align-items:center;margin:var(--oc-space-2) 0}.step .key svg{width:26px;height:26px}
"""



# ---------- the crate guide: a grown-up's page for running the boxes at home ----------

LOCAL = {"hardware", "print", "home", "fees"}                 # nothing to order ahead
GENERIC = {"hardware", "online", "home", "print"}             # stuff a family may already have, or can buy anywhere
STATUS_TAG = {"test": '<span class="oc-tag oc-tag--warn">fit being tested</span>', "est": '<span class="oc-tag">estimate</span>'}


def first_sentence(text: str) -> str:
    return re.split(r"(?<=[.!?])\s", text.strip(), maxsplit=1)[0]


def usd(v: float, cents: bool = True) -> str:
    return f"${v:,.2f}" if cents and v != int(v) else f"${v:,.0f}"


def box_rows(parts_doc, n: int) -> list[dict]:
    """What box n's orders hold: its own parts, less any bought with an earlier box, plus later boxes' parts that
    are bought with this one (marked for_box), so each box's total is what its orders really cost."""
    own = [r for pm in parts_doc["missions"] if pm["mission"] == n for r in pm["rows"] if "id" in r and r.get("buy_with", n) == n]
    early = [dict(r, for_box=pm["mission"]) for pm in parts_doc["missions"] if pm["mission"] != n
             for r in pm["rows"] if "id" in r and r.get("buy_with") == n]
    return own + early


def bought_earlier(parts_doc, n: int) -> list[dict]:
    return [r for pm in parts_doc["missions"] if pm["mission"] == n for r in pm["rows"] if "id" in r and r.get("buy_with", n) != n]


def box_cost(rows) -> float:
    return sum(r["price"] for r in rows if r.get("kind") in ("part", "shipping"))


def lead_days(r, stores) -> int:
    return (r.get("days") or stores[r["store"]]["days"])[1]


def box_lead(rows, stores) -> int:
    return max([lead_days(r, stores) for r in rows if r.get("kind") in ("part", "shipping")] or [0])


def ahead(days: int) -> str:
    if days <= 0:
        return "nothing to order ahead"
    weeks = -(-days // 7)
    return "order a week ahead" if weeks == 1 else f"order {weeks} weeks ahead"


def order_table(rows, stores) -> str:
    """The box's parts as one order per store, in the order the stores first come up, each with its subtotal."""
    buy = [r for r in rows if r.get("kind") in ("part", "shipping")]
    out = []
    for key in dict.fromkeys(r["store"] for r in buy):
        st, mine = stores[key], [r for r in buy if r["store"] == key]
        lo, hi = mine[0].get("days") or st["days"]
        hi = max(lead_days(r, stores) for r in mine)
        when = "" if key in LOCAL else f" · usually {lo}–{hi} days"
        name = f'<a href="{e(st["url"])}">{e(st["name"])}</a>' if st.get("url") else e(st["name"])
        out.append(f'<tr class="store"><th>{name}<span>{when}</span></th><th class="num">{usd(box_cost(mine))}</th></tr>')
        for r in mine:
            title = f'<a href="{e(r["link"])}">{e(r["name"])}</a>' if r.get("link") and r.get("kind") != "shipping" else e(r["name"])
            why = r.get("job") or ""
            if r.get("for_box"):
                title += f" <b>(for Box {r['for_box']})</b>"
            stock = r.get("note") if "stock" in (r.get("note") or "").lower() else ""
            out.append(f'<tr><td>{title}<span class="model">{e(r["model"])}</span>'
                       f'{f"<span class=why>{e(why)}</span>" if why else ""}{f"<span class=stock>{e(stock)}</span>" if stock else ""}</td>'
                       f'<td class="num">{usd(r["price"]) if r["price"] else "free"}<br>{STATUS_TAG.get(r.get("price_status"), "")}</td></tr>')
    return f'<div class="order"><table><tbody>{"".join(out)}</tbody></table></div>'


def disclaimer_html() -> str:
    """The fine print beside the shopping lists, from kit/disclaimer.yaml (the one place its words live)."""
    html_ = _disclaimer_html(ROOT)
    if not html_:
        raise FileNotFoundError("kit/disclaimer.yaml: every crate guide shows the fine print")
    return html_


def crate_page(parts_doc, features, missions, books: set[int] | None = None) -> str:
    """The grown-up's guide to running Skywave at home: the year, the monthly rhythm, each box as one order per
    store with how early to order, the cost trade-offs, and how to help. Every number comes from parts.yaml."""
    stores, books = parts_doc["stores"], books or set()
    by_n = {m["mission"]: m for m in missions}
    boxes = [(m, box_rows(parts_doc, m["mission"])) for m in missions]
    cost = {m["mission"]: box_cost(rows) for m, rows in boxes}
    year = sum(cost.values())
    top = max(cost.values())
    later = sorted(cost[n] for n in cost if n != 1)
    typical = later[len(later) // 2]
    real_stores = {r["store"] for _, rows in boxes for r in rows if r.get("kind") in ("part", "shipping") and r["store"] not in GENERIC | LOCAL}
    longest = max(box_lead(rows, stores) for _, rows in boxes)
    slowest = next(m["mission"] for m, rows in boxes if box_lead(rows, stores) == longest)
    ship = sum(r["price"] for _, rows in boxes for r in rows if r.get("kind") == "shipping")

    crates = "".join(
        f'<a class="crate" role="listitem" href="#box-{m["mission"]}" aria-label="Box {m["mission"]}, {e(m["name"])}, {usd(cost[m["mission"]], False)}">'
        f'<i style="height:{max(10, round(cost[m["mission"]] / top * 100))}%"></i><b>{m["mission"]}</b></a>' for m, _ in boxes)
    tiles = "".join(f'<div class="oc-stat"><b>{b}</b><span>{t}</span></div>' for b, t in [
        (usd(year, False), "parts for the whole year, shipping included"),
        (usd(cost[1], False), "Box 1, the Command Center every other box plugs into"),
        (usd(top, False), f"the biggest: Box {max(cost, key=cost.get)}, {by_n[max(cost, key=cost.get)]['name']}"),
        (usd(typical, False), "a typical box after Box 1 (the middle of boxes 2–12)"),
        (f"{-(-longest // 7)} weeks", f"the furthest ahead you'll order (Box {slowest}); most boxes need 1–3"),
        (f"{prep_average(missions)} min", "your prep for a typical box: order, print, pack (an estimate)"),
    ])

    cards = []
    for m, rows in boxes:
        n = m["mission"]
        optional = [r for r in rows if r.get("kind") == "optional"]
        used = [k for k in dict.fromkeys(r["store"] for r in rows if r.get("kind") in ("part", "shipping")) if k not in ("print", "home", "fees")]
        facts = [m["page"].get("label") or f"about {m['build_minutes']} min to build", ahead(box_lead(rows, stores))] + ([f"{len(used)} stores" if len(used) > 1 else "1 store"] if used else [])
        extra = ""
        earlier = bought_earlier(parts_doc, n)
        if earlier:
            extra += ('<div class="extra"><h4>Already bought with an earlier box</h4><ul>'
                      + "".join(f'<li>{e(r["name"])} <span class="model">(with Box {r["buy_with"]})</span></li>' for r in earlier) + "</ul></div>")
        if optional:
            def item(r):
                bare = r["name"].removeprefix("Optional: ").removeprefix("Optional upgrade: ")
                name = e(bare[:1].upper() + bare[1:])
                name = f'<a href="{e(r["link"])}">{name}</a>' if r.get("link") else name
                why = (r.get("note") or r.get("job") or "").removeprefix("Not in the box; ").removeprefix("Not in the box. ")
                return f'<li>{name} <span class="model">{e(why[:1].upper() + why[1:])}</span></li>'
            items = "".join(item(r) for r in optional)
            extra += f'<div class="extra"><h4>Not in the box: optional extras</h4><ul>{items}</ul></div>'
        prints = (f'<a href="guide/m{n:02d}-book.html">Mission book and patch</a><a href="guide/m{n:02d}.html">Grown-up build guide</a>'
                  if n in books else "<span>Mission book: still under development. The parts list here is final enough to order from.</span>")
        cards.append(f"""<details class="box" id="box-{n}"><summary>
<span class="oc-badge" style="--c:{e(m['color'])}">{n}</span>
<span class="sum-t"><h3>{e(m['name'])}</h3><span>{e(first_sentence(m['page']['build']))}</span></span>
<span class="sum-r"><b>{usd(cost[n], False)}</b><span class="ahead">{ahead(box_lead(rows, stores))}</span><span class="prep">{e(prep_time(m).removesuffix(" (estimate)"))} of prep</span></span></summary>
<div class="box-body"><p class="pitch">{e(m['page']['pitch'])}</p>
<div class="facts">{''.join(f'<span class="oc-chip">{e(f)}</span>' for f in facts)}</div>
<p class="prep-what"><b>Grown-up prep, {e(prep_time(m))}:</b> {e(m['prep']['what'])}</p>
{order_table(rows, stores)}{extra}
<div class="printlist"><b>Print:</b> {prints}</div></div></details>""")

    allrows = [(m["mission"], r) for m, rows in boxes for r in rows]
    generic_rows = [r for _, r in allrows if r.get("kind") == "part" and r.get("generic")]
    generic = sum(r["price"] for r in generic_rows)
    ext = [(n, r) for n, r in allrows if r.get("buy_with") == 1]
    rak_ship = sum(r["price"] for _, r in allrows if r.get("kind") == "shipping" and r["store"] == "rak")
    outpost = sum(cost[n] for n in (7, 8, 9) if n in cost)
    opts = [r for _, r in allrows if r.get("kind") == "optional"]
    save = [
        ("Use what you already have", usd(generic, False),
         "of the year is odds and ends any store sells: " + ", ".join(r["name"].lower() for r in generic_rows)
         + ". Some of it is probably in the garage already, and the rest is cheapest wherever you usually shop."),
        ("Buy the little things early", f"{len(ext)} cables",
         f"The short USB cables for boxes {', '.join(str(n) for n, _ in ext[:-1])} and {ext[-1][0]} cost "
         f"{usd(ext[0][1]['price'])} each, but several times that to ship on their own, so Box 1's PiShop order already "
         "includes them." if len(ext) > 1 else ""),
        ("Cheaper, or sooner", usd(rak_ship, False),
         "is what RAK charges to ship its radio parts from China over the year, tariffs included, in 15–21 days. Rokland "
         "sells many of the same parts from the US with free shipping, at higher prices per part: for Box 5 it comes to "
         "under a dollar more, delivered in days. Check both for the box you're ordering."),
        ("Spread the big boxes", usd(cost[1] + outpost, False),
         f"is Box 1 plus the three outpost boxes (7–9). Nothing says one box a month: give a big one two months, "
         "or order its slow parts while you pack the box before."),
        ("Optional means optional", f"{len(opts)} extras",
         "Weather-station upgrades, a pocket radio for another family member, a speaker you already own: each box lists "
         "them separately, so the box itself never needs them."),
    ]
    save_html = "".join(f'<div class="oc-card"><h3>{e(t)}</h3><span class="big">{e(b)}</span><p>{e(x)}</p></div>' for t, b, x in save if x)

    feats = {}
    for f in features.values():
        feats.setdefault(f["mission"], []).append(f)
    ready_feats = lambda n: sum(f.get("status") != "planned" for f in feats.get(n, []))
    with_code = [n for n in sorted(feats) if ready_feats(n)]
    parts_only = [m["mission"] for m, _ in boxes if m["mission"] not in books]
    status = " ".join(
        [f"Box {n} is ready to build: parts, mission book, and {ready_feats(n)} of its {len(feats.get(n, []))} software features."
         for n in sorted(books)]
        + ([f"Boxes {parts_only[0]}–{parts_only[-1]} have their parts lists; their software and mission books are still being "
            "written, so order each box once its software is ready."] if parts_only else []))
    tests = "".join(f'<li><b>{e(r["name"])}</b> <span class="model">(box {n}): {e(r.get("note") or r.get("job") or "")}</span></li>'
                    for n, r in allrows if r.get("price_status") == "test" and r.get("kind") == "part")
    planned = "".join(f'<li>Box {n}, {e(by_n[n]["name"])}: <span class="model">{sum(f.get("status") == "planned" for f in fs)} '
                      f'of {len(fs)} feature{"s" if len(fs) != 1 else ""} to write</span></li>'
                      for n, fs in sorted(feats.items()) if n in by_n and any(f.get("status") == "planned" for f in fs))
    ready = sorted(books)
    books_txt = (f"Box {', '.join(str(n) for n in ready)} has its mission book ready to print; the other boxes' books are still under development."
                 if ready else "The mission books are still under development.")

    tpl = (ROOT / "site/templates/crate.html").read_text()
    for k, v in {"STATUS": e(status), "YEAR": crates, "TILES": tiles, "PREP": str(prep_average(missions)), "BOXES": "".join(cards), "DISCLAIMER": disclaimer_html(), "SAVE": save_html, "TESTS": tests,
                 "PLANNED": planned or "<li>None right now.</li>", "BOOKS": e(books_txt), "SHIP": usd(ship, False)}.items():
        tpl = tpl.replace(f"<!--{k}-->", v)
    return tpl

# Review mode (hub README): every page carries a small loader that stays off for visitors. It lives in the Open Crate
# format (opencrate.review); the repo it files notes on is `repo` in kit/crate.yaml.
def review_source(rel: str) -> str:
    """Where the words on a generated page come from, for review notes."""
    return _review_source(rel, ROOT)


def with_review_loader(rel: str, page: str, kit=None) -> str:
    """The page with the review-mode loader just before its last </body> (or </html>)."""
    return _with_review_loader(rel, page, ROOT, kit)


GENERATED = {".nojekyll", "index.html", "crate.html", "crate.json", "guide", "design", "box"}
DESIGN_PAGES = ("design/index.html", "design/tokens.json")      # the design system's reference page and its tokens
IGNORED = {".DS_Store", "Thumbs.db"}                     # left by the computer's file browser; safe to remove


def build(out: Path) -> None:
    """Write the whole site into `out`, removing what an earlier build left (a withdrawn guide page)."""
    if out.exists():
        def ours(p: Path) -> bool:
            rel = p.relative_to(out)
            if p.name in IGNORED or p.is_dir():
                return True
            return (str(rel) in (".nojekyll", "index.html", "crate.html", "crate.json", *DESIGN_PAGES)
                    or (rel.parts[0] == "guide" and len(rel.parts) == 2 and p.suffix == ".html")
                    or (rel.parts[0] == "box" and len(rel.parts) == 3 and rel.parts[1].isdigit() and p.name == "index.html"))
        unexpected = sorted(str(p.relative_to(out)) for p in out.rglob("*") if not ours(p))
        if unexpected:
            raise SystemExit(f"{out} has files this script didn't make ({', '.join(unexpected)}); not wiping it")
    # make every page first: a broken kit raises here and leaves the old site alone
    parts, features, missions = load()
    software = load_software()
    version = kit_version()
    books = {m["mission"] for m in missions if m.get("guide", {}).get("steps") and m.get("levels")}
    pages = {"index.html": kid_page(missions, parts), "crate.html": crate_page(parts, features, missions, books=books),
             "guide/index.html": guide_index(missions, version, software), "guide/software.html": software_page(software, version),
             ".nojekyll": ""}
    for m in missions:
        if m.get("guide", {}).get("steps"):
            pages[f"guide/m{m['mission']:02d}.html"] = mission_page(m, parts, features, version, software)
            if m.get("levels"):
                pages[f"guide/m{m['mission']:02d}-book.html"] = book_page(m, parts, missions)
    for m in missions:
        pages[f"guide/m{m['mission']:02d}-lid.html"] = lid_page(m, missions)
        pages[f"box/{m['mission']}/index.html"] = box_page(m)
    pages = {rel: with_theme(text, rel) if rel.endswith(".html") else text for rel, text in pages.items()}
    kit = _load_kit(ROOT)                      # read once, and before anything is deleted: a bad kit leaves the old site
    pages["design/index.html"] = design.page(THEME, kit=kit, home="../", repo=f"https://github.com/{REPO}/tree/main/design", site=SITE)
    pages["design/tokens.json"] = design.tokens_json(THEME)
    pages = {rel: with_review_loader(rel, text, kit) if rel.endswith(".html") else text for rel, text in pages.items()}
    if out.exists():
        shutil.rmtree(out)
    (out / "guide").mkdir(parents=True)
    (out / "design").mkdir()
    for rel, text in pages.items():
        (out / rel).parent.mkdir(parents=True, exist_ok=True)
        (out / rel).write_text(text)


def main():
    import sys
    build(DIST)
    print("built", sorted(str(p.relative_to(DIST)) for p in DIST.rglob("*.html")))


if __name__ == "__main__":
    main()
