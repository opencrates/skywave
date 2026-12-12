# Skywave's design system

Skywave's pages are built on the **Open Crates design system**: one foundation every crate shares (type, spacing,
shapes, motion, components, accessibility rules), with Skywave's colors on top. The foundation and its guide live in
the Open Crate format: [DESIGN.md](https://github.com/opencrates/format/blob/main/DESIGN.md).

- **Reference page:** https://opencrates.org/skywave/design/ shows every token in light and dark, every contrast pair
  with its ratio, each mission color, and the components, drawn with the same CSS as the pages. Its tokens, for
  Figma (Tokens Studio) or Style Dictionary: https://opencrates.org/skywave/design/tokens.json.
- **The theme:** [`theme.json`](theme.json). Change a color there, never in a page.
- **How pages get it:** `tools/theme.py` calls `opencrate.design.with_design` on every page `tools/build_site.py`
  writes. It puts the fonts, the tokens, the base styles and the components in the head, before the page's own
  `<style>`. A page's own styles use tokens only (`tests/test_tools.py` checks that no raw color or font is left).
- **Check:** `uv run opencrate design check` (CI runs it, and so do the tests). It fails if any color
  pair drops below WCAG AA in light or dark, or if a mission color can't carry its white badge number (3:1).

## The look

| Role | Light | Dark | Where |
|---|---|---|---|
| Page (`--oc-bg`) | `#EEF4FB` daytime sky | `#0B1626` night | every page |
| Text (`--oc-ink`, `--oc-ink-muted`) | `#10213A`, `#4E6180` | `#E6F0FA`, `#A3B8D0` | |
| Signal orange (`--oc-accent`) | `#F2581B` | `#F2581B` | the station, toy buttons, hot words: fills and large text only |
| Orange for small text (`--oc-accent-ink`) | `#B83E0C` | `#FF8A5C` | links, labels, stars, small buttons |
| Night band (`--oc-night`) | `#0B1626` | `#07101C` | the grown-ups' heroes and call-to-action bands |
| Radar teal (`--oc-glow`, `--sw-screen-glow`) | `#3FE0C5` | `#3FE0C5` | night-band accents and the screen |
| Sun (`--sw-sun`) | `#FFC23C` | `#FFC23C` | ranks, bonus flags, the final band |

Type, space, radius and motion are the foundation's, unchanged.

## Skywave's own pieces

These live in `site/templates/kid.html` (and the book's in `tools/build_site.py`), built from foundation
components and `--sw-*` tokens:

- **Toy buttons** (`oc-btn oc-btn--toy`): the kid page's chunky orange buttons, 19px black so white on orange
  passes as large text. Secondary ones are `oc-btn--toy oc-btn--secondary`; a small one (`oc-btn--sm`) switches to
  `--oc-accent-ink` so its 15px text still passes.
- **The station** (`.case`, `--sw-case`, `--sw-case-dark`, `--sw-case-shadow`, `--sw-antenna`): the orange case
  around Command Center's screen, tilted a degree, with a pinging antenna. It stays orange in both modes.
- **The screen system** (`.scr`, `--sw-screen-*`): every Command Center screen drawn at the real app's size and
  scaled to fit. Its colors are Command Center's own (below), so a drawing always matches the real screen.
- **Mission patches** (`.patch`, `--pc`): hexagons in each mission's kit color with a white icon; the jump list and
  mission cards use them. Each color passes 3:1 with white (Missions 3 and 7 were darkened to `#C9741F` and
  `#B3800F` for this).
- **The sky hero** (`--sw-sky-top`, `--sw-sky-bottom`, `--sw-cloud`): a daytime gradient with clouds that fade out
  in dark mode.
- **Big stats** (`--sw-stat-1` to `-4`, `--sw-on-sun`): four pastel cards with navy text in both modes.
- **Pills and the secret code** (`--sw-pill`, `--sw-on-pill`, `--sw-on-pill-muted`): navy in both modes.
- **The wake-up report** (`--sw-report-sub`, `--sw-report-card`): the alarm demo's report over the sunrise.
- **The mission book** (shared `mission-book` pattern): paper stays paper in dark mode, using the print tokens.

## Command Center

Command Center (`apps/center/ui/style.css`) is the kid's touchscreen on the Pi kiosk: a dark screen in both modes,
drawn on a 1280 x 720 stage that the app turns a quarter for the portrait Touch Display 2 (720 x 1280). Its palette
is the `--sw-screen-*` set in `theme.json`, one for one, and `test_screen_tokens_mirror_command_center` fails if the
two drift apart. If the app's colors change, change `theme.json` to match in the same commit.

| Command Center (`style.css`) | Skywave token | Value | Use |
|---|---|---|---|
| `--bg` | `--sw-screen-bg` | `#06101E` | the screen |
| `--panel` | `--sw-screen-panel` | `#0C1C30` | panels |
| `--tile` | `--sw-screen-tile` | `#11253D` | tiles |
| `--line` | `--sw-screen-line` | `#1B3452` | borders |
| `--ink` | `--sw-screen-ink` | `#D8EEFF` | text (16:1 on the screen) |
| `--dim` | `--sw-screen-dim` | `#9FC4E4` | secondary text (8.5:1 on a tile) |
| `--glow` | `--sw-screen-glow` | `#3FE0C5` | radar teal |
| `--sun` | `--sw-screen-sun` | `#FFC23C` | labels, the sun |
| `--moon` | `--sw-screen-moon` | `#F4ECD0` | the moon |
| `#fff` (titles, big numbers) | `--sw-screen-white` | `#FFFFFF` | |
| a locked tile (`opacity: .45`) | `--sw-screen-locked` | `#7A93B3` | a locked name at 4.9:1, instead of fading the whole tile |
| `--display`, `--body`, `--mono` | `--oc-font-display`, `--oc-font-body`, `--oc-font-mono` | Chakra Petch, Nunito, JetBrains Mono | bundled in `ui/fonts/` |

**Adopting the tokens in the app** is a later, separate change (it was left out while Mission 1 is finished for
Christmas). When it's done:

1. Replace the `:root` block in `style.css` with the `--sw-screen-*` and font tokens, written from `theme.json`
   (`uv run opencrate design css` prints the whole set; the app needs only the screen tokens, the fonts and the
   foundation's `--oc-duration-*`, `--oc-ease-*` and `--oc-radius-*`).
2. Keep the app's own `@font-face` rules: the Pi may be offline, so the fonts ship with it.
3. Touch targets on the kiosk are `--oc-target-kiosk` (64px) on the 1280 x 720 stage; the smallest today (the back
   pill, the code pad's keys) should be checked against it.
4. Reduced motion: the foundation's base turns animations off when the device asks; the app should do the same
   except for the alarm's sunrise, which is the alarm.
5. Run the center e2e suite at 1280 x 720 and 720 x 1280, both ways up.
