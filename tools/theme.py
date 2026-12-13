"""The Open Crates design system on every page, in Skywave's colors.

The system itself (tokens, base styles, components, the crate-guide and build-guide patterns, and the light/dark
toggle) lives in the Open Crate format, `opencrate.design`; see DESIGN.md there. Skywave's colors are in
design/theme.json, and its own notes in design/README.md.

How a page takes part:
- it has one `<!--THEME-->` where the toggle goes, and a <title>; `with_theme` puts the fonts, the CSS and the
  toggle script in the head just before the <title>, so the page's own <style> comes after them and wins;
- it uses tokens (var(--oc-ink), var(--oc-space-4)), never raw colors or sizes;
- a page built on a shared pattern asks for it with <!--oc:pattern:crate-guide-->, <!--oc:pattern:build-guide--> or <!--oc:pattern:mission-book-->.
"""
from __future__ import annotations

from pathlib import Path

from opencrate import design
from opencrate.kit import load as _load_kit

ROOT = Path(__file__).resolve().parents[1]
THEME = design.load(ROOT / "design" / "theme.json")
_CRATE = _load_kit(ROOT).crate
# the site bar, favicon and link previews every page shares (opencrate.design.chrome)
SITE = design.Site(name=_CRATE["name"], url=_CRATE["site"], description=" ".join(str(_CRATE.get("pitch", "")).split()),
                   links=[("For kids", "index.html"), ("Crate guide", "crate.html"), ("Build guide", "guide/"),
                          ("Design system", "design/")])
MARK, KEY, TOGGLE = design.MARK, "oc-theme", design.TOGGLE
HEAD = design.head(THEME)          # what a page without a pattern gets, just before its <title>


def with_theme(page: str, rel: str | None = None) -> str:
    """The page with the design system in its head and the toggle where its <!--THEME--> mark is. Given the page's path
    inside the site (`rel`), it also gets the shared chrome: the site bar, the favicon and the link preview."""
    return design.with_design(page, THEME, site=SITE if rel else None, rel=rel or "index.html")
