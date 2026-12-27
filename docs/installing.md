# Putting Command Center on a Raspberry Pi 5

Status (Dec 2026): everything below is built and tried in an arm64 Debian 13 "trixie" container with systemd. It has
**not yet run on a real Pi**: the touchscreen's turn, touch, the USB speaker and the first-boot flow are the open
items, and `skywave-doctor` is how each one is checked on the day.

## For a family

The steps a grown-up follows live in `kit/software.yaml`. They are published as
[opencrates.org/skywave/guide/software.html](https://opencrates.org/skywave/guide/software.html) and copied into the
bundle as `START-HERE.txt`, so change them there, never here. In short: Raspberry Pi Imager writes Raspberry Pi OS
(64-bit, with the desktop) with hostname `skywave`, the Wi-Fi and SSH set; the `skywave-bundle` folder is copied onto
the card's `bootfs`; the Pi starts once; then over SSH `sudo bash /boot/firmware/skywave-bundle/install.sh` (current
Raspberry Pi OS asks for the user's password on `sudo`), and the Pi restarts into Command Center.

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

A browser that is open but shows nothing (the page loaded while an update was swapping files, or its renderer hung) is
handled twice. `index.html` carries its own dark "Command Center is starting" cover, which the script removes as soon as
it runs; after 8 seconds it says it is taking longer and offers **Reload**, and after 20 seconds it reloads itself and
keeps trying. If even the page itself never loaded, nothing in the page can help, so `skywave-session` also runs
`skywave_center.kiosk watch`: every running screen asks `/api/alive` every 30 seconds, and a browser that has been open
for 150 seconds, on a server that has been up that long, while no screen has checked in for 150 seconds, is stopped and
the session starts a fresh one (the log line is `no sign of life from the screen`). It is a safety net, not a promise:
a stuck screen can stay stuck for up to about three minutes, and this does not look at what the screen shows.

Checks the installer makes before it changes anything: exactly one release tarball; every file under `release/`,
`wheels/` and `data/` is listed in `SHA256SUMS`, and every listed file matches. (`SHA256SUMS` catches a damaged or
mixed-up copy; it does not defend against someone who can rewrite the whole folder.)

## Notes from a phone

Command Center's own server answers only the touchscreen (127.0.0.1:8080). A grown-up can also turn on **Grown-ups > Notes
from your phone**, which needs the PIN. That opens a second, much smaller server on port 8082 of the home network
(`skywave_center/phone.py`): one page that reads and writes the note shown when the alarm next rings, and says when that is.
Nothing else can be reached through it. It is off until it's turned on, and turning it off closes the port.

The QR code holds this Pi's address and a random key, and only a phone with the key gets an answer. **New code** stops
the phones that have the old one. The home network carries the note and the key unencrypted: someone already on it who can
watch its traffic could read or change the note, and nothing more. The PIN never goes over the network. If the router gives
the Pi a new address, scan the code again.

## Wi-Fi away from home

**Grown-ups > Wi-Fi** (behind the PIN) lists the networks the Pi can see and joins one: tap it, type its password on the
touchscreen's keyboard (or a plugged-in one), done. It is for a Command Center taken to a relative's house; at home nothing
about Wi-Fi needs it. Joining adds a network to the ones NetworkManager already remembers, so the home network stays and the Pi
goes back to it when it is in range (`skywave_center/wifi.py`). A try that fails removes the connection it made and brings the
network that was up back. A remembered network joins without a password; **New password for ...** replaces a stale one.

It runs `nmcli`, so it needs Raspberry Pi OS Bookworm or newer. NetworkManager only lets a person at an active desktop session
change connections without a password, and Command Center's service has none (the `netdev` group doesn't help it, as a real Pi 5
showed: `nmcli -t general permissions` said `auth`). So the installer writes a polkit rule,
`/etc/polkit-1/rules.d/50-skywave-wifi.rules` (from `deploy/polkit/`), that lets the install's login do just three things:
look for networks, change saved connections, bring one up or down. (Those actions cover every saved connection, wired and VPN too,
and every process of that login: it is for the Pi's one trusted login. Switching Wi-Fi or networking off is not allowed.) The updater runs
the installer, so an update to a newer build adds it; running the installer again does too.
`skywave-doctor` has a "wifi setup" check. Not supported, and said so on the screen: networks that need a user name as well as a
password (school and work), WEP, and sign-in web pages. The password goes to `nmcli` once and Command Center keeps no copy;
NetworkManager stores it as for any network. Demo mode uses a pretend Pi (`DemoHost`), never the real network.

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

Some speakers, like the ones from build-it-yourself kits, have no battery or switch and play only while on USB power; they pair by plugging in and choosing the name when the blue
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
a release that cannot start, installs a changed build under an old name, takes a signed update through the real updater
and rolls a broken one back, and uninstalls (keeping the data). CI runs it on every push. It cannot test the screen,
touch or sound.

## `skywave-doctor`

`ok` / `WARN` / `FAIL` for: the server, setup, the kiosk browser (and its sound flag), the touchscreen on the display
connector, a touch device, the default sound output and volume, the clock, the sky feeds, the power supply, heat, and room
on the card. `--beep` plays a chime, `--json` is for programs, and `--fix-sound` is what the desktop session runs at
login: the USB speaker becomes the default output, unmuted, between 30% and 60% volume (the kit notes a Pi that rebooted
when the speaker was loud). Nothing in its output names the ZIP code, the place or the home's internet address.

## Updates

The installer sets up `skywave-update` (`apps/center/skywave_center/update.py`). `skywave-update.timer` runs it about
1 PM and 4 PM (and at the next start, if the Pi was off). It does nothing while an alarm is going off or due within two
hours. Otherwise it asks GitHub for Skywave's releases and takes the newest one with a higher build number (the count of
commits) whose `update.json` is signed with the release key: the download must match the signed size and SHA-256, and
is installed by its own `install.sh`, which checks the new server answers and the release can update itself, and goes
back to the old one if not. A release that fails three times is left alone. It never goes below the newest build that
has worked on that Pi. If the power goes during an update, `skywave-recover` (at boot, before Command Center) goes back
to the last release that worked. An update leaves the desktop's kiosk settings as they are. The screen reloads itself from the home
screen once the new server is up. The speaker watcher and kiosk scripts pick up changes at the next restart. The family's
data in `~/.skywave` is not touched, and nothing about the family is sent: the Pi only downloads.

```bash
skywave-update --status      # what happened last time
skywave-update --request     # look now; no password, because it can only install a signed, newer release
sudo skywave-update --force  # look now even near an alarm, or after three failures
```

**Grown-ups > Updates** (behind the PIN) shows the build that is running and what the last look found, and its **Check for updates**
button does what `skywave-update --request` does: Command Center leaves the `update-now` file in its data folder and the update
service looks right away (`skywave_center/updates.py`). A newer release installs by itself; the screen waits up to three
minutes for the answer (a look counts as under way while the file is there or `skywave-update.service` is running), and the
home screen reloads itself once the new server is up. It never installs anything itself.

`/etc/skywave/channel` is `stable` (what families get) or `test` (pre-releases too): `sudo bash install.sh --channel test`
sets it for a bench Pi. Switch updates off with `sudo systemctl disable --now skywave-update.timer skywave-update.path`.

**Restarts and noise.** An update never reboots the Pi: it restarts Command Center only, so a connected speaker stays
connected. The installer reboots only when a grown-up runs it by hand (without `--no-reboot`). Raspberry Pi OS, as
installed, looks for system updates but does not install them by itself. A reboot or power cut does reconnect a
Bluetooth speaker, which may sound its own tone, so do planned restarts when the room is empty.

## Publishing a release

```bash
uv run python tools/publish_release.py                 # this commit, signed, as a pre-release: test Pis take it
uv run python tools/publish_release.py --promote 57    # build 57 has run on a test Pi: give it to everyone
```

It refuses uncommitted or unpushed work, and a commit CI has not passed. The private key is `~/.config/skywave-release/key` on the maintainer's
computer (never in the repo); its public half is `deploy/release-signers`. Keep a safe copy: without the key, a Pi takes
no more updates until someone installs one by hand. To change keys: list both public keys in `deploy/release-signers`,
publish that signed with the old key, sign later releases with the new one, and drop the old line afterwards.

## Not built yet

The one-line `curl` installer (the offline bundle does the same job).
