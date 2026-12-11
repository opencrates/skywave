# Putting Command Center on a Raspberry Pi 5

Status (Dec 2026): everything below is built and tried in an arm64 Debian 13 "trixie" container with systemd. It has
**not yet run on a real Pi**: the touchscreen's turn, touch, the USB speaker and the first-boot flow are the open
items, and `skywave-doctor` is how each one is checked on the day.

## For a family

1. Write **Raspberry Pi OS (64-bit), the one with the desktop** to the memory card with Raspberry Pi Imager
   (2.x). In its settings: a hostname, a user and password, the Wi-Fi, SSH on, and the time zone.
2. Copy the `skywave-bundle` folder onto the card's boot partition (it shows up as `bootfs`).
3. Put the card in the Pi and power on. From another computer on the same Wi-Fi:

   ```bash
   ssh <your user>@skywave.local
   sudo bash /boot/firmware/skywave-bundle/install.sh
   ```

4. The Pi restarts into Command Center. A grown-up types the ZIP code and a PIN. Then:

   ```bash
   skywave-doctor
   ```

   Every line should say `ok`. A line that says `WARN` or `FAIL` ends with the command that fixes it.

Raspberry Pi OS no longer includes Chromium, so the installer fetches it from the Raspberry Pi OS repositories: the Pi
needs the internet once. Everything else is in the bundle.

## What the installer puts where

| Where | What |
|---|---|
| `/opt/skywave/releases/<version>/` | the app, the kit, the service file and a Python environment built from the bundled wheels; the last two releases are kept. A release is finished only when its `.complete` file holds the tarball's checksum, so a cut-off run or a different build under the same name is done again |
| `/opt/skywave/current` | a link to the release in use. If a new release does not start, the installer points it back at the one that worked and says so |
| `/etc/systemd/system/skywave.service` | Command Center's server on `127.0.0.1:8080`, restarted if it stops, started at boot with no wait for Wi-Fi or the clock |
| `~/.skywave/` | everything the family owns: settings, the logbook (`skywave.db`), caches, the ephemeris and ZIP table. Mode 700. The installer never deletes it |
| `~/.config/labwc/autostart` | one line (plus a comment) that starts `skywave-session`: the speaker fix, then the kiosk, again after any exit. Written as the login, keeping any lines already there. Raspberry Pi OS starts labwc with `-m` (`/usr/bin/labwc-pi`), so this adds to the desktop's own autostart (panel, wallpaper, USB mounting) instead of replacing it; the container test starts labwc the same way and checks both ran |
| desktop auto-login | `raspi-config nonint do_boot_behaviour B4`, so the Pi powers on straight into the kiosk |
| `/usr/local/bin/skywave-doctor`, `skywave-kiosk`, `skywave-speaker` | links to the scripts in `apps/center/bin/` |

The kiosk is Chromium with `--kiosk --autoplay-policy=no-user-gesture-required` (without that flag the alarm is silent
on a screen nobody has touched; `tools/check.py` enforces it), with pinch zoom and swipe-back off. It opens no window
until the server answers (an error page would sit there for good) and only one kiosk runs at a time (a lock; a second
exits with code 75). Before each start `skywave_center.kiosk prep` marks the last session as ended cleanly, removes
stale profile locks and clears Chromium's saved copies of the screen, so a power cut never shows "restore pages" or a
"profile in use" error and an update is never hidden behind a cached page. Five quick exits in a row set the browser's
profile aside and start a fresh one.

Checks the installer makes before it changes anything: exactly one release tarball; every file under `release/`,
`wheels/` and `data/` is listed in `SHA256SUMS`, and every listed file matches. (`SHA256SUMS` catches a damaged or
mixed-up copy; it does not defend against someone who can rewrite the whole folder.)

## The portrait panel

The Touch Display 2 is 720x1280. Rather than rotate the desktop and calibrate touch (which cannot be tested without the
panel), Command Center turns its own picture: in a window taller than wide the 1280x720 stage turns a quarter, and the
browser maps touches through the turn. **Turn screen around** (on the first-start setup screen and on the grown-up
screen) adds a half turn for a panel that ended up the other way up. It is saved on the device, needs no PIN, and is
tested at 720x1280 in both turns (`e2e/`, "portrait panel").

## The speaker

A USB speaker needs nothing: `skywave-doctor` finds it and the login makes it the default sound output at 30 to 60%
volume (the kit notes a Pi that rebooted when a USB speaker was loud).

A **Bluetooth speaker** is paired once, over SSH, because the desktop's own Bluetooth icon is hidden behind the kiosk
and the app has no pairing screen. Put the speaker in pairing mode, then:

```bash
skywave-speaker pair --name <words in its name>      # or: skywave-speaker pair   (lists what it sees), or --mac AA:BB:..
skywave-doctor --beep
```

That scans for 12 seconds, pairs and trusts it through `bluetoothctl` (a pairing agent that asks for no PIN), connects,
remembers it in `~/.skywave/speaker.json`, writes a WirePlumber rule that keeps the speaker's output awake (so the
alarm's first notes are not lost; `skywave-speaker keep-awake off` removes it), and makes it the default output. Then,
for as long as the desktop session runs, `skywave-speaker watch` reconnects it whenever it is switched on or drops
(looking again after 15, 30, 60, then every 120 seconds while it is off), and makes it the default output again.
`skywave-doctor` gets a `bluetooth` line only once a speaker has been paired. `skywave-doctor --alarm-test` rings the real
alarm in about two minutes (through the page, Chromium, PipeWire and the speaker, the whole path) and then puts the
family's alarms back exactly as they were. Also: `skywave-speaker status`, `connect`
and `forget`.

The browser opens its audio output once; a speaker that comes up later is only used by audio opened afterwards. So the
first sound after two quiet minutes (a new alarm) opens fresh audio.

**Not yet confirmed on real hardware** (the research found no sources): whether BlueZ reconnects a trusted speaker by
itself after a reboot or a power cut (the watcher does not depend on it), the exact `wpctl status` name of the speaker's
output (the doctor asks `wpctl inspect` for `bluez_output.` instead of trusting names), whether WirePlumber accepts the
keep-awake rule as written, and whether Chromium follows a default-output change on its own. The first real Pi is where
these are settled; `deploy/test/run.sh` cannot.

The KiwiCo speaker kits (Silly Speaker "KiwiCo Speaker", Kinetic Light-Up Speaker "DW-CT14+", Laser Speaker "BT-Audio")
have no battery or switch and play only while on USB power; they pair by plugging in and choosing the name when the blue
light blinks, and a solid blue light seems to mean another device already holds the connection.

## Rebuilding the bundle

```bash
uv run python tools/make_bundle.py                    # dist/skywave-bundle
uv run python tools/make_bundle.py --out /Volumes/bootfs/skywave-bundle
```

The bundle is: the installer, `SHA256SUMS` (checked before anything changes), the release tarball (git's own file
list, so `.data/` and `.private-words` can never be in it, and a file git does not track yet or a symbolic link stops
the build; the tarball is reproducible and every file carries the commit's date, so a browser that asks "changed since?"
sees a newer release as newer), the Python wheels for aarch64 / Python 3.13 pinned by `uv.lock`, `de421.bsp` (one of two
pinned SHA-256s: both are the same DE421 data) and `zcta.txt`. A build with uncommitted changes is named `-dirty<hash>`.
The build goes into `<out>.partial` and replaces `<out>` only when whole, and refuses an `--out` that exists and is not
a bundle (so `--out /Volumes/bootfs` cannot empty a drive). Wheels are fetched with `pip download --platform ...` on the
build computer: environment markers are read on that computer, which is harmless for the packages pinned today.

## Trying the installer without a Pi

```bash
deploy/test/run.sh        # needs Docker; builds the bundle, then in an arm64 trixie container with systemd:
```

installs, checks the service and files, sets up with a ZIP code and works out the sky from the bundled data, reads the
doctor's answers, starts the kiosk under a headless `labwc -m` beside a system autostart, kills Chromium and sees it come
back with a clean profile, runs the installer a second time (keeping the login's own autostart lines, no internet
needed), refuses a damaged, a merged and a stray-file bundle, upgrades twice (keeping the last two releases), rolls back
a release that cannot start, installs a changed build under an old name, and uninstalls (keeping the data). It cannot
test the screen, touch or sound.

## `skywave-doctor`

`ok` / `WARN` / `FAIL` for: the server, setup, the kiosk browser (and its sound flag), the touchscreen on the display
connector, a touch device, the default sound output and volume, the clock, the sky feeds, the power supply, heat, and room
on the card. `--beep` plays a chime, `--json` is for programs, and `--fix-sound` is what the desktop session runs at
login: the USB speaker becomes the default output, unmuted, between 30% and 60% volume (the kit notes a Pi that rebooted
when the speaker was loud). Nothing in its output names the ZIP code, the place or the home's internet address.

## Not built yet

The one-line `curl` installer, signed releases and the daily updater with a health check and rollback (the plan is in
the handoff notes). They need a published release; the offline bundle does not.
