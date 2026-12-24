"""The lid pieces: for each mission, a 9 x 6 inch sheet for the inside of the box lid (a picture of the screen, a QR
code and the short link to the mission) and one for the outside of the lid. A grown-up prints and glues them while
packing the box. Everything comes from kit/missions/; nothing here is written per mission.

Each mission also gets a short link, `box/N/`, that sends a phone to the best page about that mission right now:
the step-by-step build guide once the mission has steps, otherwise the mission's tile on the kid page. The QR code
on the lid holds the short link, so a printed lid keeps working when the guide arrives.
"""
from __future__ import annotations

import html
import json
import sys
from pathlib import Path

import segno

sys.path.insert(0, str(Path(__file__).resolve().parent))
from theme import SITE  # noqa: E402

e = html.escape
SITE_URL = SITE.url.rstrip("/")          # https://opencrates.org/skywave, from kit/crate.yaml


def has_steps(m) -> bool:
    return bool(m.get("guide", {}).get("steps"))


def short_path(n: int) -> str:
    return f"box/{n}/"


def short_url(n: int) -> str:
    return f"{SITE_URL}/{short_path(n)}"


def printed_link(n: int) -> str:
    """What is printed under the QR code: the short link without https://."""
    return short_url(n).removeprefix("https://").rstrip("/")


def target(m) -> str:
    """Where box/N/ sends a phone, relative to the box/N/ folder."""
    n = m["mission"]
    if has_steps(m):
        return f"../../guide/m{n:02d}.html#{m['guide']['steps'][0]['id']}"
    return f"../../#mission-{n}"


def redirect_parts(m) -> tuple[str, str]:
    """box/N/index.html, as (head tags, body): a plain page that forwards to the mission (GitHub Pages cannot redirect
    on the server, so the page does it with a refresh tag and a script)."""
    n, to = m["mission"], target(m)
    head = (f'<meta http-equiv="refresh" content="0;url={e(to)}"><link rel="canonical" href="{e(short_url(n))}">'
            f'<meta name="robots" content="noindex">')
    body = (f'<h1>Mission {n}: {e(m["name"])}</h1><p>Taking you to <a href="{e(to)}">the mission page</a>…</p>'
            f'<script>location.replace({json.dumps(to).replace("</", "<\\/")});</script>')
    return head, body


def qr_svg(url: str, label: str) -> str:
    """The URL as a QR code: dark squares in one path, with a four-square quiet zone around it, in the page's ink."""
    q = segno.make(url, error="m", boost_error=False)
    rows = [[bool(c) for c in row] for row in q.matrix]
    size, border = len(rows), 4
    d = []
    for y, row in enumerate(rows):
        x = 0
        while x < size:
            if row[x]:
                start = x
                while x < size and row[x]:
                    x += 1
                d.append(f"M{start + border} {y + border}h{x - start}v1h-{x - start}z")
            else:
                x += 1
    total = size + 2 * border
    return (f'<svg class="qr" viewBox="0 0 {total} {total}" role="img" aria-label="{e(label)}" shape-rendering="crispEdges">'
            f'<path d="{"".join(d)}" fill="currentColor"/></svg>')


def screen_svg(m, missions, icons: dict[str, str]) -> str:
    """The Command Center screen as it looks when this mission's power arrives: earlier powers lit, this one
    in its mission colour, later ones locked."""
    n = m["mission"]
    cols, tw, th, gap, x0, y0 = 6, 64, 76, 8, 28, 64
    tiles = []
    for i, mm in enumerate(sorted(missions, key=lambda x: x["mission"])):
        k = mm["mission"]
        x, y = x0 + (i % cols) * (tw + gap), y0 + (i // cols) * (th + gap)
        if k == n:
            tiles.append(f'<rect x="{x}" y="{y}" width="{tw}" height="{th}" rx="10" fill="{e(mm["color"])}" class="scr-glow"/>'
                         f'<g transform="translate({x + 16} {y + 14}) scale(1.35)" class="scr-ico-on">{icons.get(mm["icon"], "")}</g>'
                         f'<text x="{x + tw / 2}" y="{y + 66}" text-anchor="middle" class="scr-num scr-num-on">{k:02d}</text>')
        elif k < n:
            tiles.append(f'<rect x="{x}" y="{y}" width="{tw}" height="{th}" rx="10" class="scr-tile"/>'
                         f'<g transform="translate({x + 16} {y + 14}) scale(1.35)" class="scr-ico">{icons.get(mm["icon"], "")}</g>'
                         f'<text x="{x + tw / 2}" y="{y + 66}" text-anchor="middle" class="scr-num">{k:02d}</text>')
        else:
            tiles.append(f'<rect x="{x}" y="{y}" width="{tw}" height="{th}" rx="10" class="scr-lock"/>'
                         f'<g transform="translate({x + 20} {y + 18}) scale(1.1)" class="scr-ico-lock">{icons.get("lock", "")}</g>'
                         f'<text x="{x + tw / 2}" y="{y + 66}" text-anchor="middle" class="scr-num scr-num-lock">{k:02d}</text>')
    return f"""<svg class="screen" viewBox="0 0 480 300" role="img" aria-label="Command Center with {n} of 12 powers unlocked">
<rect x="3" y="3" width="474" height="294" rx="28" class="scr-frame"/><rect x="20" y="20" width="440" height="260" rx="14" class="scr-bg"/>
<text x="34" y="46" class="scr-head">COMMAND CENTER</text><text x="446" y="46" text-anchor="end" class="scr-head scr-head-r">POWERS {n}/12</text>
{''.join(tiles)}
<text x="240" y="256" text-anchor="middle" class="scr-new">NEW POWER UNLOCKED: {e(m['name'].upper())}</text></svg>"""


def inside(m, missions, icons, tagline: str) -> str:
    n = m["mission"]
    build = has_steps(m)
    sub = "Scan to build along, step by step" if build else "Scan to see what you'll build"
    return f"""<section class="piece inside" style="--lid-bg:{e(m['color'])}" aria-label="Inside of the lid, mission {n}"><div class="bleed"></div>
<div class="in-top"><span class="kick">SKYWAVE · MISSION {n} · BOX {n} OF 12</span><h2>{e(m['name'])}</h2><p class="sub">{sub}</p></div>
<div class="in-mid"><div class="pic">{screen_svg(m, missions, icons)}</div>
<div class="qr-card">{qr_svg(short_url(n), f"Scan to open Mission {n}: {m['name']}")}<span>Point your phone's camera here</span></div></div>
<p class="url">{e(printed_link(n))}</p></section>"""


def outside(m, patch: str, logo: str, tagline: str) -> str:
    n = m["mission"]
    return f"""<section class="piece outside" style="--lid-bg:{e(m['color'])}" aria-label="Outside of the lid, mission {n}"><div class="bleed"></div>
<div class="out-word"><span class="logo">{logo}</span><span>SKYWAVE</span></div>
<div class="out-patch">{patch}</div>
<div class="out-text"><span class="kick">MISSION {n} OF 12 · {e(m['freq'].upper())}</span><h2>{e(m['name'])}</h2><p class="sub">{e(tagline)}</p></div>
<span class="out-foot">A radio lab that levels up · Ages 12+ · opencrates.org/skywave</span></section>"""


LID_CSS = """
.lid-help{max-width:46rem}.lid-help li{margin:var(--oc-space-2) 0}
.sheets{display:grid;gap:var(--oc-space-6);justify-items:start;overflow-x:auto;padding-bottom:var(--oc-space-4)}
.sheet{position:relative;flex:none}
.piece{position:relative;width:9in;height:6in;box-sizing:border-box;background:var(--lid-bg);color:var(--oc-white);overflow:visible;
  font-family:var(--oc-font-body);isolation:isolate}
.piece .bleed{position:absolute;inset:-.2in;background:var(--lid-bg);z-index:-1}
.piece h2{font:var(--oc-weight-bold) 54pt/1 var(--oc-font-display);text-transform:uppercase;letter-spacing:var(--oc-tracking-display);margin:0;color:var(--oc-white)}
.piece .kick{font:var(--oc-weight-bold) 10.5pt var(--oc-font-mono);letter-spacing:var(--oc-tracking-wide)}
.piece .sub{font:var(--oc-weight-heavy) 18pt/1.15 var(--oc-font-display);text-transform:uppercase;margin:.08in 0 0}
.inside{padding:.4in .5in .35in;display:grid;grid-template-rows:auto minmax(0,1fr) auto;gap:.14in}
.inside .in-mid{display:grid;grid-template-columns:1fr 2.45in;gap:.3in;align-items:center;min-height:0}
.inside .pic{min-width:0;min-height:0;height:100%;display:grid;align-items:center}.inside .screen{max-width:100%;max-height:100%;margin:0 auto;display:block}
.inside .qr-card{background:var(--oc-white);color:var(--oc-navy-900);border-radius:.16in;padding:.1in .1in .08in;display:grid;gap:.04in;justify-items:center;text-align:center}
.inside .qr{width:2.2in;height:2.2in;display:block}.inside .qr-card span{font:var(--oc-weight-bold) 9pt var(--oc-font-body);color:var(--oc-navy-900)}
.inside .url{margin:0;text-align:center;font:var(--oc-weight-bold) 27pt/1 var(--oc-font-mono);letter-spacing:.01em;background:var(--oc-navy-900);color:var(--oc-white);border-radius:.14in;padding:.12in .2in}
.outside{background:var(--oc-navy-900);--lid-ink:var(--lid-bg);padding:.45in .55in;display:grid;grid-template-columns:3.3in 1fr;grid-template-rows:auto 1fr auto;column-gap:.4in}
.outside .bleed{background:var(--oc-navy-900)}
.outside .out-word{grid-column:1/-1;display:flex;align-items:center;gap:.12in;font:var(--oc-weight-bold) 20pt var(--oc-font-display);letter-spacing:var(--oc-tracking-wide)}
.outside .logo svg{width:.5in;height:.5in;color:var(--oc-sun-400)}
.outside .out-patch{grid-row:2;align-self:center;justify-self:center;width:3.2in;color:var(--oc-white)}.outside .out-patch .patch{width:100%;height:auto;display:block}
.outside .out-text{grid-row:2;align-self:center}.outside h2{font-size:60pt;color:var(--oc-white)}.outside .kick{color:var(--oc-sun-400)}
.outside .sub{font-size:20pt;text-transform:none;font-family:var(--oc-font-body);font-weight:var(--oc-weight-semibold);max-width:4.4in;margin-top:.15in}
.outside .out-foot{grid-column:1/-1;font:var(--oc-weight-semibold) 10pt var(--oc-font-mono);letter-spacing:var(--oc-tracking-label);color:var(--oc-fog-300)}
.scr-frame{fill:var(--sw-signal-500)}.scr-bg{fill:var(--sw-abyss-900)}.scr-tile{fill:var(--sw-abyss-800);stroke:var(--sw-abyss-700);stroke-width:2}
.scr-lock{fill:var(--sw-abyss-950);stroke:var(--sw-abyss-800);stroke-width:2;stroke-dasharray:5 4}
.scr-ico,.scr-ico-on{color:var(--oc-white)}.scr-ico-lock{color:var(--sw-frost-300);opacity:.55}.scr-glow{stroke:var(--oc-white);stroke-width:3}
.scr-head{font:700 14px var(--oc-font-mono);fill:var(--sw-radar-300);letter-spacing:.14em}.scr-head-r{fill:var(--oc-sun-400)}
.scr-num{font:700 12px var(--oc-font-mono);fill:var(--sw-frost-200)}.scr-num-on{fill:var(--oc-white)}.scr-num-lock{fill:var(--sw-frost-300)}
.scr-new{font:700 17px var(--oc-font-display);fill:var(--sw-radar-300);letter-spacing:.06em}
.crop{position:absolute;width:.5in;height:.5in;pointer-events:none}.crop::before,.crop::after{content:"";position:absolute;background:var(--oc-ink)}
.crop::before{width:.3in;height:1px;left:0;top:.5in}.crop::after{height:.3in;width:1px;left:.5in;top:0}
.crop.tl{left:-.5in;top:-.5in}.crop.tr{right:-.5in;top:-.5in;transform:scaleX(-1)}.crop.bl{left:-.5in;bottom:-.5in;transform:scaleY(-1)}.crop.br{right:-.5in;bottom:-.5in;transform:scale(-1)}
.outside .out-patch polygon:first-child{fill-opacity:1;stroke:var(--oc-white)}
.outside .out-patch text:first-of-type{display:none}      /* the headline already names the mission; long names overflow the hexagon */
@media print{
  @page{size:landscape;margin:0}
  html,body{background:var(--oc-white)!important;margin:0}
  .wrap{max-width:none!important;padding:0!important;margin:0!important}
  .noprint,.nav,.site-bar,header,footer,.oc-toggle,.lid-help,.top{display:none!important}
  .sheets{display:block;overflow:visible;padding:0}
  .sheet{break-after:page;break-inside:avoid;width:100vw;height:100vh;display:grid;place-items:center}
  .sheet:last-child{break-after:auto}
  .sheet .frame{position:relative;width:9in;height:6in}
  *{-webkit-print-color-adjust:exact;print-color-adjust:exact}
}
"""
