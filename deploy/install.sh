#!/usr/bin/env bash
# Skywave installer for Raspberry Pi OS (64-bit Desktop, Debian 13 "trixie") on a Raspberry Pi 5.
#
#   sudo bash install.sh                     from a skywave-bundle folder (on the card's boot partition, or anywhere)
#   sudo bash install.sh --user kid-pc       install for a different login than the one that ran sudo
#   sudo bash install.sh --no-reboot         do not restart at the end
#   sudo bash install.sh --no-kiosk          install the app only; leave the desktop alone
#   sudo bash install.sh --channel test      also take pre-releases when updating (a bench Pi); --channel stable undoes it
#   sudo bash install.sh --uninstall         stop and remove Skywave (the family's data in ~/.skywave stays)
#   --not-a-pi                               for tests on another arm64 Debian trixie computer: skip only the Pi 5 check
#
# What it does, in order. Each step is safe to run again.
#   1. checks it is looking at a Raspberry Pi 5 with Raspberry Pi OS (trixie), 64-bit, with the desktop;
#   2. checks the bundle's files against SHA256SUMS;
#   3. installs Chromium and Python's venv from the Raspberry Pi OS repositories (the only part that needs the internet);
#   4. unpacks the release under /opt/skywave/releases/<version> and builds its Python environment from the bundled
#      wheels, then switches /opt/skywave/current to it (the old release stays for a rollback);
#   5. puts the ephemeris and the ZIP table in ~/.skywave, owned by the login;
#   6. installs and starts the systemd service (Command Center on http://localhost:8080, restarted if it ever stops);
#   7. sets up the updater: each afternoon it installs a newer release signed with Skywave's release key;
#   8. makes the desktop log in by itself and start the full-screen kiosk, with no panel left to tap by accident.
set -euo pipefail
shopt -s nullglob

ROOT="${SKYWAVE_ROOT:-/opt/skywave}"
BUNDLE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_USER="${SUDO_USER:-}"
REBOOT=1 KIOSK=1 NOT_A_PI=0 UNINSTALL=0 APT=1 CHANNEL=""
ETC="${SKYWAVE_ETC:-/etc/skywave}"
STATE="${SKYWAVE_STATE:-/var/lib/skywave}"

say()  { printf '\n== %s\n' "$*"; }
note() { printf '   %s\n' "$*"; }
die()  { printf '\nCannot go on: %s\n' "$*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --user)      TARGET_USER="${2:?--user needs a login name}"; shift ;;
    --bundle)    BUNDLE="$(cd "${2:?--bundle needs a folder}" && pwd)"; shift ;;
    --no-reboot) REBOOT=0 ;;
    --no-kiosk)  KIOSK=0 ;;
    --no-apt)    APT=0 ;;                    # for tests: do not touch the package system
    --not-a-pi)  NOT_A_PI=1 ;;              # for tests on another arm64 Debian trixie machine: skip only the Pi 5 check
    --uninstall) UNINSTALL=1 ;;
    --channel)   CHANNEL="${2:?--channel needs stable or test}"; shift
                 case "$CHANNEL" in stable|test) ;; *) die "--channel is stable or test" ;; esac ;;
    -h|--help)   sed -n '2,21p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *)           die "unknown option $1 (try --help)" ;;
  esac
  shift
done

[ "$(id -u)" -eq 0 ] || die "run it with sudo:  sudo bash $0"
# root must never pick up anything from whatever folder this was started in (the login's own, usually)
cd /

# ---- who the kiosk belongs to ----
if [ -z "$TARGET_USER" ] || [ "$TARGET_USER" = root ]; then
  TARGET_USER="$(getent passwd 1000 | cut -d: -f1 || true)"
fi
if [ -z "$TARGET_USER" ] || ! id "$TARGET_USER" >/dev/null 2>&1; then die "which login should run Command Center? Re-run with  --user <login>"; fi
HOME_DIR="$(getent passwd "$TARGET_USER" | cut -d: -f6)"
DATA_DIR="$HOME_DIR/.skywave"
UNIT=/etc/systemd/system/skywave.service
AUTOSTART_NOTE="# Written by the Skywave installer: starts Command Center. Remove the next line to get the normal desktop back."
AUTOSTART_LINE="$ROOT/current/apps/center/bin/skywave-session &"

# ---- uninstall ----
if [ "$UNINSTALL" -eq 1 ]; then
  say "Removing Skywave (your family's data in $DATA_DIR stays)"
  systemctl disable --now skywave skywave-update.timer skywave-update.path skywave-recover 2>/dev/null || true
  rm -f "$UNIT" /usr/local/bin/skywave-doctor /usr/local/bin/skywave-kiosk /usr/local/bin/skywave-speaker /usr/local/bin/skywave-update
  rm -f /etc/systemd/system/skywave-update.{service,timer,path} /etc/systemd/system/skywave-recover.service
  rm -rf "$ETC" "$STATE" /usr/local/lib/skywave
  systemctl daemon-reload || true
  AUTOSTART="$HOME_DIR/.config/labwc/autostart"
  if [ -f "$AUTOSTART" ] && [ ! -L "$AUTOSTART" ]; then            # take out our lines only; keep anything else in it
    KEEP="$(runuser -u "$TARGET_USER" -- grep -v -x -F -e "$AUTOSTART_NOTE" -e "$AUTOSTART_LINE" "$AUTOSTART" || true)"
    if [ -n "$KEEP" ]; then printf '%s\n' "$KEEP" | runuser -u "$TARGET_USER" -- tee "$AUTOSTART" >/dev/null
    else rm -f "$AUTOSTART"; fi
  fi
  rm -f /etc/lightdm/lightdm.conf.d/50-skywave-autologin.conf "${SKYWAVE_POLKIT:-/etc/polkit-1/rules.d}/50-skywave-wifi.rules"
  rm -rf "$ROOT"
  note "Done. Restart to leave the kiosk. (Automatic desktop login stays on: turn it off in Raspberry Pi Configuration.)"
  exit 0
fi

# ---- 1. is this the right computer? ----
say "Checking this computer"
ARCH="$(uname -m)"
MODEL="$(tr -d '\0' </proc/device-tree/model 2>/dev/null || true)"
# shellcheck source=/dev/null
CODENAME="$(. /etc/os-release && echo "${VERSION_CODENAME:-unknown}")"
note "model: ${MODEL:-unknown}; cpu: $ARCH; Debian: $CODENAME; login: $TARGET_USER"
[ "$ARCH" = aarch64 ]    || die "this needs 64-bit Raspberry Pi OS (found $ARCH). In Raspberry Pi Imager choose 'Raspberry Pi OS (64-bit)'."
[ "$CODENAME" = trixie ] || die "this needs Raspberry Pi OS based on Debian 13 'trixie' (found $CODENAME). Write a current Raspberry Pi OS image."
if [ "$NOT_A_PI" -eq 0 ]; then
  case "$MODEL" in *"Raspberry Pi 5"*) ;; *) die "this is made for the Raspberry Pi 5 (found: ${MODEL:-unknown})." ;; esac
fi
if [ "$KIOSK" -eq 1 ] && ! command -v labwc >/dev/null 2>&1; then
  die "the desktop is missing (labwc not found). In Imager choose 'Raspberry Pi OS (64-bit)', the one with the desktop, not Lite."
fi
FREE_MB="$(df -Pm "$HOME_DIR" | awk 'NR==2 {print $4}')"
[ "${FREE_MB:-0}" -ge 1500 ] || die "only ${FREE_MB:-0} MB free on the memory card; need 1500 MB."

# ---- 2. is the bundle whole? ----
say "Checking the bundle"
[ -f "$BUNDLE/SHA256SUMS" ] || die "$BUNDLE has no SHA256SUMS: is this the whole skywave-bundle folder?"
( cd "$BUNDLE" && sha256sum --quiet -c SHA256SUMS ) || die "a file in the bundle is damaged or missing. Copy the skywave-bundle folder again."
TARS=("$BUNDLE"/release/skywave-*.tar.gz)
[ "${#TARS[@]}" -eq 1 ] || die "expected exactly one release/skywave-*.tar.gz in $BUNDLE but found ${#TARS[@]}. Delete the skywave-bundle folder and copy the new one whole, not over the old one."
RELEASE_TAR="${TARS[0]}"
# SHA256SUMS only vouches for the files it lists: nothing else in release/, wheels/ or data/ may be there to be picked up
for f in "$BUNDLE"/release/* "$BUNDLE"/wheels/* "$BUNDLE"/data/*; do
  [[ "$(basename "$f")" == .* ]] && continue                      # Finder's and Windows' droppings (.DS_Store, ._name)
  rel="${f#"$BUNDLE"/}"
  awk -v want="$rel" '{ sub(/^[0-9a-f]+  /, "") } $0 == want { found = 1 } END { exit !found }' "$BUNDLE/SHA256SUMS" \
    || die "$rel is in the bundle but not in SHA256SUMS. Delete the skywave-bundle folder and copy the new one whole."
done
BUNDLE_HASH="$(sha256sum "$BUNDLE/SHA256SUMS" | cut -d' ' -f1)"      # covers the tarball, wheels and data: any change is a new release
VERSION="$(basename "$RELEASE_TAR" .tar.gz)"; VERSION="${VERSION#skywave-}"
note "release $VERSION"

# ---- 3. packages ----
if [ "$APT" -eq 1 ]; then
  if command -v chromium >/dev/null 2>&1 && command -v curl >/dev/null 2>&1 && command -v ssh-keygen >/dev/null 2>&1 && command -v bluetoothctl >/dev/null 2>&1 && command -v rfkill >/dev/null 2>&1 \
     && dpkg -s libspa-0.2-bluetooth wireplumber >/dev/null 2>&1 && python3 -P -c 'import venv, ensurepip' 2>/dev/null; then
    note "Chromium and Python are already here: skipping the package step (so a second run works with no internet)"
  else
    say "Installing Chromium and Python from the Raspberry Pi OS repositories (needs the internet)"
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -y
    # bluez and libspa-0.2-bluetooth are what lets PipeWire play through a Bluetooth speaker; wireplumber has wpctl
    apt-get install -y --no-install-recommends chromium python3 python3-venv ca-certificates curl openssh-client bluez libspa-0.2-bluetooth wireplumber rfkill
  fi
  # emoji in a note from a grown-up's phone. Nice to have: with no internet the install goes on without it
  dpkg -s fonts-noto-color-emoji >/dev/null 2>&1 || DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends fonts-noto-color-emoji \
    || note "No emoji font yet (is the internet on?): emoji in wake-up notes will show as boxes until this is run again"
fi
command -v chromium >/dev/null 2>&1 || [ "$KIOSK" -eq 0 ] || die "chromium is not installed (is the internet on?)."

# ---- 4. the release ----
say "Installing release $VERSION"
REL="$ROOT/releases/$VERSION-${BUNDLE_HASH:0:8}"
mkdir -p "$ROOT/releases"
if [ "$(cat "$REL/.complete" 2>/dev/null || true)" != "$BUNDLE_HASH" ]; then   # a cut-off run: start again
  rm -rf "$REL"; mkdir -p "$REL"
  tar -xzf "$RELEASE_TAR" -C "$REL"
  python3 -P -m venv "$REL/venv"
  WHEELS=("$BUNDLE"/wheels/*.whl)
  if [ "${#WHEELS[@]}" -gt 0 ]; then
    "$REL/venv/bin/pip" install --quiet --no-index --find-links "$BUNDLE/wheels" pyyaml skyfield segno \
      || die "the bundled Python packages do not fit this Pi's Python ($(python3 --version)). Tell the maintainer."
  else
    note "no wheels in the bundle; fetching Python packages from the internet"
    "$REL/venv/bin/pip" install --quiet pyyaml skyfield segno
  fi
  "$REL/venv/bin/python" -P -c "import yaml, skyfield, segno" || die "the Python environment is broken"
  printf '%s\n' "$BUNDLE_HASH" > "$REL/.complete"
fi
PREV=""                                         # the release that works now, if there is one (readlink -f would invent a path)
if [ -L "$ROOT/current" ]; then PREV="$(readlink -f "$ROOT/current")"; fi
if [ ! -f "$PREV/.healthy" ]; then              # an earlier run was cut off: the last release seen working, if any
  # (find, not a glob: with nullglob a glob that matches nothing leaves a bare command that lists the current folder)
  PREV="$(find "$ROOT/releases" -mindepth 2 -maxdepth 2 -name .healthy -printf '%T@ %h\n' | sort -rn | sed -n '1s/^[^ ]* //p')"
fi
switch_to() { ln -sfn "$1" "$ROOT/current.new" && mv -T "$ROOT/current.new" "$ROOT/current"; }
switch_to "$REL"
if [ -n "$PREV" ] && [ "$PREV" != "$(readlink -f "$REL")" ]; then note "previous release kept: $PREV"; fi
ln -sfn "$ROOT/current/apps/center/bin/skywave-doctor" /usr/local/bin/skywave-doctor
ln -sfn "$ROOT/current/apps/center/bin/skywave-kiosk"  /usr/local/bin/skywave-kiosk
ln -sfn "$ROOT/current/apps/center/bin/skywave-speaker" /usr/local/bin/skywave-speaker

# the Bluetooth radio must be on and not blocked (a Bluetooth speaker is paired later, with skywave-speaker pair)
rfkill unblock bluetooth 2>/dev/null || true
systemctl enable --now bluetooth 2>/dev/null || true

# Changing Wi-Fi from the touchscreen (Grown-ups > Wi-Fi) needs NetworkManager's say-so. Command Center's service has no desktop
# login session, so by default NetworkManager would ask for a password nobody can type (the netdev group does not help: it
# only counts for a person at a session). This rule lets this one login look for networks, change saved connections and bring
# them up or down: that covers every saved connection (wired and VPN too), for every process of that login, so it is for the
# Pi's one trusted login. It does not let it switch Wi-Fi or networking off. A rule left by an earlier install for another
# login is removed whenever this run does not write a new one.
allow_wifi() {
  local dir="${SKYWAVE_POLKIT:-/etc/polkit-1/rules.d}" rule
  rule="$dir/50-skywave-wifi.rules"
  [ -d "$dir" ] && command -v nmcli >/dev/null 2>&1 || return 0          # no NetworkManager: nothing to allow
  case "$TARGET_USER" in
    ''|-*|*[!a-z0-9_-]*) rm -f "$rule" || true; note "the login name $TARGET_USER is unusual: the touchscreen will not be allowed to change Wi-Fi"; return 0 ;;
  esac
  if ! { sed -e "s|@USER@|$TARGET_USER|g" "$REL/deploy/polkit/50-skywave-wifi.rules" > "$rule.new" && chmod 644 "$rule.new" && mv "$rule.new" "$rule"; }; then
    rm -f "$rule.new" "$rule" || true; note "could not write $rule: the touchscreen will not be able to change Wi-Fi"
  fi
}
allow_wifi

# ---- 5. data ----
say "Putting the sky data in place"
# Everything in the login's own folder is done AS that login: a link planted there must never steer root anywhere.
# The bundle may be in a folder only root can read, so root reads and the login writes.
as_login() { runuser -u "$TARGET_USER" -- "$@"; }
as_login install -d -m 700 "$DATA_DIR" "$DATA_DIR/skyfield" || note "could not prepare $DATA_DIR"
for pair in "de421.bsp:$DATA_DIR/skyfield/de421.bsp" "zcta.txt:$DATA_DIR/zcta.txt"; do
  src="$BUNDLE/data/${pair%%:*}"; dst="${pair#*:}"
  if [ -f "$src" ]; then
    # shellcheck disable=SC2002
    if ! cat "$src" | as_login cmp -s - "$dst"; then
      # shellcheck disable=SC2002,SC2016
      cat "$src" | as_login sh -c 'umask 077; cat > "$1.new" && mv "$1.new" "$1"' _ "$dst" || note "could not copy ${pair%%:*}; Command Center will fetch it"
    fi
  else
    note "no ${pair%%:*} in the bundle; Command Center will fetch it when it first needs it"
  fi
done

# ---- 6. the service ----
say "Starting Command Center"
render_unit() {
  sed -e "s|@USER@|$TARGET_USER|g" -e "s|@ROOT@|$ROOT|g" -e "s|@DATA@|$DATA_DIR|g" "$1/deploy/systemd/skywave.service" > "$UNIT.new" \
    && mv "$UNIT.new" "$UNIT" && systemctl daemon-reload
}
wait_for_server() {              # up, and able to say what the alarms are doing (409: the family has not set it up yet)
  local status code
  for _ in $(seq 1 60); do
    status="$(curl -fsS -m 3 http://127.0.0.1:8080/api/status 2>/dev/null || true)"
    code="$(curl -s -o /dev/null -w '%{http_code}' -m 10 http://127.0.0.1:8080/api/alarm 2>/dev/null || true)"
    [[ "$status" == *'"ok": true'* && ( "$code" == 200 || "$code" == 409 ) ]] && return 0
    sleep 1
  done
  return 1
}
# a release that runs but could never update itself again would be a dead end, so that counts as not starting
updater_ready() { PYTHONPATH="$REL/apps/center" "$REL/venv/bin/python" -P -m skywave_center.update --selftest; }
# a unit file is replaced whole or not at all: a power cut must not leave an empty one
render() {   # render <release> <unit file name>
  [ -s "$1/deploy/systemd/$2" ] || return 1
  sed -e "s|@USER@|$TARGET_USER|g" -e "s|@ROOT@|$ROOT|g" -e "s|@DATA@|$DATA_DIR|g" "$1/deploy/systemd/$2" \
    > "/etc/systemd/system/$2.new" && mv "/etc/systemd/system/$2.new" "/etc/systemd/system/$2"
}
# the very command the update service will run, from the unit just written
updater_runs() {
  local unit=/etc/systemd/system/skywave-update.service cmd path
  cmd="$(sed -n 's/^ExecStart=//p' "$unit")"; path="$(sed -n 's/^Environment=PYTHONPATH=//p' "$unit")"
  [ -n "$cmd" ] || return 1
  # shellcheck disable=SC2086
  PYTHONPATH="$path" $cmd --selftest
}
setup_updates() {   # setup_updates <release>: the daily updater
  mkdir -p "$ETC" "$STATE" \
    && printf 'USER_NAME="%s"\nDATA_DIR="%s"\n' "$TARGET_USER" "$DATA_DIR" > "$ETC/install.env" \
    && { [ -z "$CHANNEL" ] && [ -f "$ETC/channel" ] || printf '%s\n' "${CHANNEL:-stable}" > "$ETC/channel"; } \
    && render "$1" skywave-update.service && render "$1" skywave-update.timer && render "$1" skywave-update.path \
    && systemctl daemon-reload && updater_runs \
    && systemctl enable skywave-update.timer skywave-update.path >/dev/null \
    && systemctl restart skywave-update.timer skywave-update.path \
    && systemctl is-active --quiet skywave-update.timer skywave-update.path
}
# The way back after a cut-off update lives outside the releases, and only a release that has proved itself replaces it.
setup_recovery() {  # setup_recovery <release>
  mkdir -p /usr/local/lib/skywave \
    && install -m 755 "$1/deploy/recover.sh" /usr/local/lib/skywave/recover.new \
    && mv /usr/local/lib/skywave/recover.new /usr/local/lib/skywave/recover \
    && render "$1" skywave-recover.service && systemctl daemon-reload \
    && systemctl enable skywave-recover.service >/dev/null
}
activate() { render_unit "$REL" && systemctl enable skywave >/dev/null \
  && { systemctl reset-failed skywave 2>/dev/null || true; } && systemctl restart skywave && wait_for_server \
  && updater_ready && setup_updates "$REL"; }
if ! activate; then
  journalctl -u skywave -n 30 --no-pager || true
  if [ -n "$PREV" ] && [ "$PREV" != "$(readlink -f "$REL")" ]; then
    note "the new release did not start: going back to the one that worked ($PREV)"
    switch_to "$PREV"; render_unit "$PREV" && { systemctl reset-failed skywave 2>/dev/null || true; } && systemctl restart skywave
    wait_for_server && note "the earlier release is running again"
    if [ -s "$PREV/deploy/systemd/skywave-update.timer" ]; then setup_updates "$PREV" || note "updates could not be set up again"; fi
  fi
  die "Command Center $VERSION did not start. The lines above say why."
fi
note "Command Center is answering on http://localhost:8080"
date +%s > "$REL/.healthy"                      # only a release that has started and answered counts as good
setup_recovery "$REL" || die "could not set up the way back after a cut-off update"
number_in() { local n; n="$(cat "$1" 2>/dev/null || true)"; case "$n" in ''|*[!0-9]*) n=0 ;; esac; echo "$n"; }
BUILD="$(number_in "$REL/BUILD")"                             # the updater never goes below the highest that worked
if [ "$BUILD" -gt "$(number_in "$STATE/highest")" ]; then
  printf '%s\n' "$BUILD" > "$STATE/highest.new" && mv "$STATE/highest.new" "$STATE/highest"
fi
# keep the two newest good releases (and the one that was live); delete the rest, and runs that were cut off
n=0
while read -r _ dir; do
  n=$((n + 1)); [ "$n" -le 2 ] && continue
  [ "$(readlink -f "$dir")" = "$(readlink -f "$ROOT/current")" ] && continue
  [ -n "$PREV" ] && [ "$(readlink -f "$dir")" = "$PREV" ] && continue
  rm -rf "$dir"
done < <(find "$ROOT/releases" -mindepth 2 -maxdepth 2 -name .healthy -printf '%T@ %h\n' | sort -rn)
for dir in "$ROOT"/releases/*/; do
  [ -f "${dir}.healthy" ] || [ "$(readlink -f "$dir")" = "$(readlink -f "$ROOT/current")" ] || rm -rf "$dir"
done

# ---- 7. updates ----
ln -sfn "$ROOT/current/apps/center/bin/skywave-update" /usr/local/bin/skywave-update
note "Updates: each afternoon, from the $(cat "$ETC/channel") channel"

# ---- 8. the kiosk ----
if [ "$KIOSK" -eq 1 ]; then
  say "Setting up the touchscreen to start Command Center by itself"
  CFG="$HOME_DIR/.config/labwc"
  AUTOSTART="$CFG/autostart"
  [ ! -L "$AUTOSTART" ] || die "$AUTOSTART is a link. Remove it, then run the installer again."
  # Raspberry Pi OS starts labwc with -m (merge), so the desktop's own autostart still runs and this adds to it.
  # Written as the login itself, keeping any lines it already has.
  OTHERS="$(runuser -u "$TARGET_USER" -- grep -v -x -F -e "$AUTOSTART_NOTE" -e "$AUTOSTART_LINE" "$AUTOSTART" 2>/dev/null || true)"
  # shellcheck disable=SC2016
  { printf '%s\n' "$AUTOSTART_NOTE" "$AUTOSTART_LINE"          # first, so a line like "exit 0" further down cannot stop it
    [ -z "$OTHERS" ] || printf '%s\n' "$OTHERS"
  } | runuser -u "$TARGET_USER" -- sh -c 'mkdir -p "$1" && cat > "$2"' _ "$CFG" "$AUTOSTART"
  if command -v raspi-config >/dev/null 2>&1; then
    SUDO_USER="$TARGET_USER" raspi-config nonint do_boot_behaviour B4 || note "raspi-config could not turn on automatic desktop login"
    if [ -f /etc/lightdm/lightdm.conf ] && ! grep -q "^autologin-user=$TARGET_USER\$" /etc/lightdm/lightdm.conf; then
      note "automatic login was not set for $TARGET_USER by raspi-config: setting it directly"
      if grep -q '^#\?autologin-user=' /etc/lightdm/lightdm.conf; then       # the main file wins over a drop-in, so edit it
        sed -i "s/^#\?autologin-user=.*/autologin-user=$TARGET_USER/" /etc/lightdm/lightdm.conf
      else
        mkdir -p /etc/lightdm/lightdm.conf.d
        printf '[Seat:*]\nautologin-user=%s\n' "$TARGET_USER" > /etc/lightdm/lightdm.conf.d/50-skywave-autologin.conf
      fi
    fi
  else
    note "raspi-config is not here; turn on automatic desktop login by hand"
  fi
fi

say "Done"
note "Release $VERSION is installed for $TARGET_USER."
note "After the restart the screen opens Command Center. Then run:  skywave-doctor"
note "A Bluetooth speaker: switch it on in pairing mode, then run:  skywave-speaker pair"
if [ "$REBOOT" -eq 1 ] && [ "$KIOSK" -eq 1 ]; then
  note "Restarting in 10 seconds (Ctrl+C to cancel)."
  sleep 10
  systemctl reboot
fi
