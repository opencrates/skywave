"""Write Command Center's tokens (apps/center/ui/tokens.css) from Skywave's design system.

    uv run python tools/center_tokens.py            # write it
    uv run python tools/center_tokens.py --check    # exit 1 if it's out of date (the tests run this)

Command Center is part of Skywave's design system (design/README.md, "the kiosk layer"): its colors are the
--sw-screen-* tokens, its sizes, shapes and motion the --sw-kiosk-* tokens, and its fonts the Open Crates fonts. The
Pi may be offline and the app has no build step, so it gets a small static file instead of the web pages' CSS.
Change design/theme.json, never tokens.css.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from opencrate import design

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "apps" / "center" / "ui" / "tokens.css"


def render() -> str:
    theme = design.load(ROOT / "design" / "theme.json")
    if design.check(theme):
        raise SystemExit("design/theme.json has problems; run: uv run opencrate design check")
    light = design.resolved(theme, "light")
    own = [k for k in theme.own["static"] if k.startswith(("screen-", "kiosk-"))]
    lines = [f"  --{theme.prefix}-{k}: {light[f'{theme.prefix}-{k}']};" for k in own]
    lines += [f"  --oc-font-{k}: {v};" for k, v in theme.scales["font"].items()]
    return ("/* Command Center's tokens, written by tools/center_tokens.py from design/theme.json. Don't edit this file:\n"
            "   change the theme and run the tool. design/README.md (\"the kiosk layer\") says what each one is for. */\n"
            ":root {\n" + "\n".join(lines) + "\n}\n")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Write apps/center/ui/tokens.css from design/theme.json.")
    ap.add_argument("--check", action="store_true", help="only report whether tokens.css is up to date (exit 1 if not)")
    check = ap.parse_args(argv).check
    text = render()
    if check:
        if not OUT.exists() or OUT.read_text() != text:
            print("apps/center/ui/tokens.css is out of date; run: uv run python tools/center_tokens.py")
            return 1
        print("apps/center/ui/tokens.css is up to date")
        return 0
    OUT.write_text(text)
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
