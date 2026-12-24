"""The lid pieces and the short links on them (tools/lid.py): every box has a short link that lands on a page that
exists, the QR code on each lid holds that short link, and both sheets are 9 by 6 inches."""
import html
import importlib.util
import re
from pathlib import Path

import pytest
import segno
import yaml

ROOT = Path(__file__).resolve().parents[1]


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


build_site = _load("build_site")
lid = _load("lid")
MISSIONS = [yaml.safe_load(p.read_text()) for p in sorted((ROOT / "kit" / "missions").glob("*.yaml"))]


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    out = tmp_path_factory.mktemp("dist")
    build_site.build(out)
    return out


def refresh_target(page: str) -> str:
    return html.unescape(re.search(r'http-equiv="refresh" content="0;url=([^"]+)"', page).group(1))


def test_short_links_are_short_and_come_from_the_crate_site():
    assert lid.short_url(1) == "https://opencrates.org/skywave/box/1/"
    assert lid.printed_link(1) == "opencrates.org/skywave/box/1"
    assert lid.printed_link(12) == "opencrates.org/skywave/box/12"


@pytest.mark.parametrize("m", MISSIONS, ids=lambda m: f"m{m['mission']:02d}")
def test_each_short_link_lands_on_a_page_that_exists(site, m):
    n = m["mission"]
    short = site / "box" / str(n) / "index.html"
    page = short.read_text()
    to = refresh_target(page)
    path, _, frag = to.partition("#")
    dest = (short.parent / path).resolve()
    dest = dest / "index.html" if dest.is_dir() else dest     # a folder link is served as its index page
    assert dest.is_file(), f"box/{n} forwards to {to}, which isn't built"
    assert f'location.replace("{to}")' in page          # same place for a browser that skips refresh tags
    if m["guide"].get("steps"):
        assert dest == (site / "guide" / f"m{n:02d}.html").resolve()
        assert f'id="{frag}"' in dest.read_text()
        assert frag == m["guide"]["steps"][0]["id"]
    else:
        assert dest == (site / "index.html").resolve()      # the kid page draws mission-N tiles itself
        assert frag == f"mission-{n}" and 'id="mission-${p.n}"' in dest.read_text()


def test_short_link_follows_the_guide_when_steps_arrive():
    m = dict(MISSIONS[1])
    assert lid.target(m) == "../../#mission-2"
    m["guide"] = dict(m["guide"], steps=[{"id": "m02-s01"}])
    assert lid.target(m) == "../../guide/m02.html#m02-s01"


def qr_matrix(svg: str) -> list[list[int]]:
    """Read the QR code's squares back out of its SVG path."""
    vb = int(re.search(r'viewBox="0 0 (\d+) \d+"', svg).group(1))
    grid = [[0] * vb for _ in range(vb)]
    for x, y, w in re.findall(r"M(\d+) (\d+)h(\d+)v1h-\d+z", re.search(r'd="([^"]+)"', svg).group(1)):
        for i in range(int(w)):
            grid[int(y)][int(x) + i] = 1
    return grid


@pytest.mark.parametrize("n", [1, 7, 12])
def test_qr_code_holds_exactly_the_short_link(n):
    svg = lid.qr_svg(lid.short_url(n), "x")
    want = [[0] * 4 + [int(c) for c in row] + [0] * 4 for row in segno.make(lid.short_url(n), error="m", boost_error=False).matrix]
    pad = [[0] * len(want[0])] * 4
    assert qr_matrix(svg) == pad + want + pad                 # four-square quiet zone all around
    assert len(set(map(len, want))) == 1


@pytest.mark.parametrize("m", MISSIONS, ids=lambda m: f"m{m['mission']:02d}")
def test_lid_page_has_both_sheets_with_the_right_words(site, m):
    n = m["mission"]
    page = (site / "guide" / f"m{n:02d}-lid.html").read_text()
    assert page.count('class="piece inside"') == 1 and page.count('class="piece outside"') == 1
    assert f"MISSION {n} · BOX {n} OF 12" in page and html.escape(m["name"]) in page
    assert lid.printed_link(n) in page and lid.short_url(n) not in page.split('<div class="sheets">')[0]
    assert f"MISSION {n} OF 12 · {html.escape(m['freq'].upper())}" in page          # the outside sheet's line
    assert f"POWERS {n}/12" in page and page.count("NEW POWER UNLOCKED") == 1
    want = "Scan to build along, step by step" if m["guide"].get("steps") else "Scan to see what you'll build"
    assert want in page


def test_lid_sheets_are_nine_by_six_inches():
    assert "width:9in;height:6in;box-sizing:border-box" in lid.LID_CSS.replace(" ", "")
    assert "@page{size:landscape;margin:0}" in lid.LID_CSS.replace(" ", "")


def test_guide_index_links_every_lid_page(site):
    index = (site / "guide" / "index.html").read_text()
    for m in MISSIONS:
        assert f"m{m['mission']:02d}-lid.html" in index


@pytest.mark.parametrize("m", MISSIONS, ids=lambda m: f"m{m['mission']:02d}")
def test_screen_lights_earlier_powers_and_locks_later_ones(site, m):
    n = m["mission"]
    screen = re.search(r'<svg class="screen".*?NEW POWER UNLOCKED[^<]*</text></svg>', (site / "guide" / f"m{n:02d}-lid.html").read_text(), re.S).group(0)
    assert screen.count('class="scr-tile"') == n - 1          # earlier powers, already on
    assert screen.count('class="scr-glow"') == 1 and f'fill="{m["color"]}" class="scr-glow"' in screen
    assert screen.count('class="scr-lock"') == 12 - n         # the rest wait for later boxes
    assert [int(x) for x in re.findall(r'class="scr-num[^"]*">(\d\d)<', screen)] == list(range(1, 13))


@pytest.mark.parametrize("m", MISSIONS, ids=lambda m: f"m{m['mission']:02d}")
def test_qr_code_on_the_built_lid_is_this_missions_short_link(site, m):
    n = m["mission"]
    page = (site / "guide" / f"m{n:02d}-lid.html").read_text()
    svg = re.search(r'<svg class="qr".*?</svg>', page, re.S).group(0)
    assert page.count('<svg class="qr"') == 1
    assert qr_matrix(svg) == qr_matrix(lid.qr_svg(lid.short_url(n), "x"))
    other = qr_matrix(lid.qr_svg(lid.short_url(n % 12 + 1), "x"))
    assert qr_matrix(svg) != other


def test_a_step_id_cannot_break_out_of_the_forwarding_script():
    m = dict(MISSIONS[0])
    m["guide"] = dict(m["guide"], steps=[{"id": "x</script><b>"}])
    head, body = lid.redirect_parts(m)
    assert body.count("</script>") == 1 and "<\\/script>" in body
    assert "&lt;/script&gt;" in head


def test_rebuilding_keeps_files_in_box_that_the_site_did_not_make(tmp_path):
    build_site.build(tmp_path)
    build_site.build(tmp_path)                                 # our own box/N/index.html pages are replaced quietly
    (tmp_path / "box" / "notes").mkdir()
    (tmp_path / "box" / "notes" / "index.html").write_text("keep")
    with pytest.raises(SystemExit, match="box/notes/index.html"):
        build_site.build(tmp_path)
    assert (tmp_path / "box" / "notes" / "index.html").read_text() == "keep"
