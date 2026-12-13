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

## Command Center: the kiosk layer

Command Center (`apps/center/`) is the kid's touchscreen: a 7-inch Touch Display 2 on the Pi, used at arm's length
and glanced at from across the room. It is drawn on a 1280 x 720 stage (the app turns it a quarter for the portrait
panel), so **one stage pixel is about 0.12 mm**. It is part of Skywave's design system, not a separate one: the same
fonts and colors as the kid page (whose drawings of its screens use the same `--sw-screen-*` tokens), plus a kiosk
layer for what a wall-mounted touchscreen needs that a web page doesn't. Its tokens are the `--sw-kiosk-*` set in
`theme.json`, listed with what each is for on the [reference page](https://opencrates.org/skywave/design/).

**Touch.** A kid's fingertip is about 10 mm across.

| Token | Stage px | On the panel | For |
|---|---|---|---|
| `--sw-kiosk-target` | 64 | about 8 mm | the smallest control a kid taps: back buttons, top-bar buttons, chips, day and sound buttons, Close |
| `--sw-kiosk-target-key` | 72 | about 9 mm | number-pad keys and the alarm's main buttons |
| `--sw-kiosk-control` | 56 | about 7 mm | the smallest a control is drawn in a grid of others (days, sounds, picks, steppers, fields) |
| `--sw-kiosk-reach` | 4 | about 0.5 mm | how far such a control answers past its edge: half the 8px gap, so neighbours meet in the middle |
| `--sw-kiosk-gap` | 12 | about 1.5 mm | the usual space between tiles and panels; buttons in a row may sit 8 to 10px apart when each still answers a 64px touch |

The whole tile is the target, never just its label. A control that does something irreversible (Remove an alarm,
Restore) sits apart from the others and asks first.

**Type you can read from across the room.**

| Token | Stage px | Use |
|---|---|---|
| `--sw-kiosk-text-min` | 16 | the floor: nothing is smaller (about 2 mm tall) |
| `--sw-kiosk-text-label` | 16 | mono capital labels over panels |
| `--sw-kiosk-text-small` | 18 | dates, units, what a tile is |
| `--sw-kiosk-text-body`, `-button` | 20 | reading text, list rows, words on buttons |
| `--sw-kiosk-text-title` | 28 | a panel's main value |
| `--sw-kiosk-text-value` | 44 | a number read at a glance (the temperature) |
| `--sw-kiosk-text-heading` | 48 | a screen's title |
| `--sw-kiosk-text-glance` | 88 | the home screen's big line |
| `--sw-kiosk-text-clock` | 260 | the bedside clock |

What a kid needs from across the room (the time, the alarm, tonight's sky, the weather) is on the home screen at
glance size; details live one tap away. Labels are words, not codes, and never repeat what the screen already says.

**Motion: short, friendly, and earned.** The app's vocabulary, as tokens: a press settles (`--sw-kiosk-dur-press`,
120 ms); colors and switches change (`-state`, 200 ms; the switch's knob uses `--sw-kiosk-ease-switch`); a screen
slides in (`-screen`, 280 ms); tiles pop and rows rise in one after another (`-pop` 320 ms, `-rise` 350 ms,
`--sw-kiosk-ease-out`). **Unlock and reveal**: a newly woken power glows (`-fresh`, 1.2 s, six pulses), and earning
a star brings the cheer card springing in (`-cheer`, 450 ms, `--sw-kiosk-ease-spring`) with its star spinning in
(`-celebrate`, 700 ms). Ambient motion is slow and small (`-bob` 1.6 s, `-float` 3.5 s, `-glow` 5 s). With reduced
motion asked for, everything stops except what carries meaning: a fresh power gets a steady outline instead of the
glow, and the alarm's sunrise still brightens, because the sunrise is the alarm.

**Colors.** The `--sw-screen-*` tokens, dark in every mode: the screen stays a screen.

### How the app uses the tokens

The Pi may be offline and the app has no build step, so it gets one small static file: `tools/center_tokens.py`
writes `apps/center/ui/tokens.css` (every `--sw-screen-*` and `--sw-kiosk-*` token, and the three font stacks) from
`theme.json`, and `index.html` loads it before `style.css`. Change `theme.json`, run the tool, never edit
`tokens.css`; `test_command_center_draws_with_the_design_tokens` fails if the file is stale, if `style.css` names a
color of its own, or if it uses a token the file doesn't define.

`style.css` keeps short names as its handles on the tokens, so its rules stay readable:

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
| `--white` | `--sw-screen-white` | `#FFFFFF` | titles, big numbers |
| `--black` | `--sw-screen-black` | `#000000` | the screen's edge, the code display |
| `--deep` | `--sw-screen-deep` | `#10213A` | text on `--sun`; the cheer card, alarm ring and gear banner |
| `--picked` | `--sw-screen-picked` | `#0B2B3A` | a pressed or chosen button |
| `--on` | `--sw-screen-on` | `#0B3A3A` | a switch or slider that is on |
| `--photo` | `--sw-screen-photo` | `#050A18` | behind a photo while it loads |
| `--caption` | `--sw-screen-caption` | `#CFE0F5` | a caption's second line |
| `--piece` | `--sw-screen-piece` | `#15406A` | a piece flying in as a power unlocks |
| `--bedside` | `--sw-screen-bedside` | `#C0392B` | the bedside clock at night (3:1 on black, kind to sleepy eyes) |
| `--display`, `--body`, `--mono` | `--oc-font-display`, `--oc-font-body`, `--oc-font-mono` | Chakra Petch, Nunito, JetBrains Mono | bundled in `ui/fonts/` |

Sizes, radii and the motion vocabulary are used as `--sw-kiosk-*` tokens directly. Glows and shadows stay as
`rgba()` of these colors; the drawings `app.js` makes (the moon, the alarm ring) use the same values.

**Touch in practice.** Every button carries an invisible `::before` that makes the area it answers at least
`--sw-kiosk-target` across, so the look stays the same. Controls in a grid are drawn at least `--sw-kiosk-control`
and sit 8px apart, and each reaches `--sw-kiosk-reach` into the gap: neighbours meet in the middle and never take
each other's taps. A control that stands on its own (a top-bar button, Back, Close, Show me, a slot's little switch,
Mark done) is drawn smaller so the screen doesn't look like a keypad, and reaches as far as it needs; the home bar's
buttons reach up into the margin rather than down onto the mission card. Stacked Show me buttons sit 20px apart for
the same reason. The browser tests' layout check (`e2e/tidy.js`) walks out from the middle of every button on every
screen, pop-up and form, in both font sets, and fails if one answers less than 64px or answers on another's edge.

**Checking a change.** Run `npm run e2e`: it lays out every screen at 1280 x 720 and on the portrait panel both ways
up, with the app's fonts and with wide fallback fonts, and checks touch sizes, overlaps and cut-off words. Then look
at a new screen at the panel's size yourself.
