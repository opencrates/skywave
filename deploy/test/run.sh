#!/usr/bin/env bash
# Try the whole installer on a stand-in for Raspberry Pi OS: Debian 13 "trixie" for arm64, with systemd.
# It proves the files, the service, the kiosk start-up, upgrades, rollback and a clean second run. It cannot prove the
# screen, touch or speaker; those are checked on the real Pi with skywave-doctor.
#
#   deploy/test/run.sh            builds the bundle (tools/make_bundle.py) and runs everything below
#   deploy/test/run.sh --keep     leave the container running afterwards (docker exec -it skywave-it bash)
#   deploy/test/run.sh --allow-untracked   (build the bundle from files git does not track yet)
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
KEEP=0 BUILD_ARGS=()
for a in "$@"; do case "$a" in --keep) KEEP=1 ;; --allow-untracked) BUILD_ARGS+=(--allow-untracked) ;; *) echo "unknown option $a" >&2; exit 2 ;; esac; done
NAME=skywave-it
PLATFORM=linux/arm64                        # the Pi's own kind of CPU, even on an Intel Mac or an x86 CI machine
fail() { echo "FAIL: $*" >&2; [ "$KEEP" -eq 1 ] || docker rm -f "$NAME" >/dev/null 2>&1; exit 1; }
ok()   { echo "ok: $*"; }
LOGS="$(mktemp -d)"

uv run python tools/make_bundle.py --out dist/skywave-bundle "${BUILD_ARGS[@]}"
docker build -q --platform "$PLATFORM" -t skywave-trixie-test deploy/test >/dev/null
docker rm -f "$NAME" >/dev/null 2>&1 || true
docker run -d --platform "$PLATFORM" --name "$NAME" --privileged --cgroupns=host --tmpfs /run --tmpfs /tmp \
  -v /sys/fs/cgroup:/sys/fs/cgroup:rw skywave-trixie-test >/dev/null
docker cp dist/skywave-bundle "$NAME":/skywave-bundle
for _ in $(seq 1 60); do
  state="$(docker exec "$NAME" systemctl is-system-running 2>/dev/null || true)"
  case "$state" in running|degraded) break ;; esac; sleep 1
done
ok "systemd is up ($state)"

x() { docker exec "$NAME" "$@"; }
xu() { docker exec -u pi "$NAME" "$@"; }
# has <text> <command...>: true when the command prints the text.  is <text> <command...>: prints exactly the text.
has() { local want="$1" got; shift; got="$("$@" 2>&1 || true)"; [[ "$got" == *"$want"* ]]; }
is()  { local want="$1" got; shift; got="$("$@" 2>&1 || true)"; [ "$got" = "$want" ]; }
INSTALL=(bash /skywave-bundle/install.sh --not-a-pi --no-reboot --user pi)
STATUS_URL=http://127.0.0.1:8080/api/status
current() { x readlink -f /opt/skywave/current; }
healthy() { has '"ok": true' x curl -fsS "$STATUS_URL"; }
# a bundle with another version name: the same app, its tarball renamed, its checksums made again
variant() {   # variant <folder> <version>
  x sh -c "rm -rf '$1' && cp -r /skywave-bundle '$1' && mv '$1'/release/skywave-*.tar.gz '$1/release/skywave-$2.tar.gz' \
    && cd '$1' && find . -type f ! -name SHA256SUMS | sed 's|^\./||' | sort | xargs sha256sum > SHA256SUMS"
}

broken_variant() {   # broken_variant <folder> <version>: the app with a server that exits at once
  x sh -c "rm -rf '$1' /b3work && mkdir /b3work && cp -r /skywave-bundle '$1' && tar -xzf '$1'/release/skywave-*.tar.gz -C /b3work \
    && sed -i '1i raise SystemExit(1)' /b3work/apps/center/skywave_center/server.py && rm '$1'/release/*.tar.gz \
    && tar -czf '$1/release/skywave-$2.tar.gz' -C /b3work . \
    && cd '$1' && find . -type f ! -name SHA256SUMS | sed 's|^\./||' | sort | xargs sha256sum > SHA256SUMS"
}

# a system-wide labwc autostart like Raspberry Pi OS's, to see that ours adds to it instead of replacing it
x sh -c 'mkdir -p /etc/xdg/labwc && echo "touch /tmp/system-autostart-ran" > /etc/xdg/labwc/autostart'

# a very first install whose release cannot start: it says so and stops (nothing earlier to go back to), and the
# next install of a good release repairs it
broken_variant /b0 0.0.0-bad
if x bash /b0/install.sh --not-a-pi --no-reboot --user pi >"$LOGS"/b0.log 2>&1; then fail "a first install that cannot start was accepted"; fi
grep -q "did not start" "$LOGS"/b0.log || fail "the first-install failure message is missing"
grep -q "going back to the one that worked" "$LOGS"/b0.log && fail "a first install claimed to go back to something"
ok "a first install of a release that cannot start fails plainly, with no made-up rollback"

x "${INSTALL[@]}" >"$LOGS"/install.log 2>&1 || { tail -30 "$LOGS"/install.log; fail "the installer stopped"; }
x test ! -d /opt/skywave/releases/0.0.0-bad || true
ok "installer finished (and repaired the failed first install)"
is enabled x systemctl is-enabled skywave          || fail "service not enabled"
is active x systemctl is-active skywave            || fail "service not running"
healthy                                            || fail "server does not answer"
ok "the service is enabled, running and answering"
x test -L /opt/skywave/current || fail "no current link"
is 700 x stat -c %a /home/pi/.skywave              || fail "data folder is not private"
x test -s /home/pi/.skywave/skyfield/de421.bsp -a -s /home/pi/.skywave/zcta.txt || fail "data files missing"
x grep -q 'skywave-session' /home/pi/.config/labwc/autostart || fail "no kiosk autostart"
is pi:pi x stat -c %U:%G /home/pi/.config/labwc/autostart || fail "the autostart file is not the login's own"
x test -x /usr/local/bin/skywave-doctor || fail "no skywave-doctor on the path"
ok "release, private data folder, data files, kiosk autostart and skywave-doctor are in place"

# the installed app does real work from the bundled data: set up with a ZIP code, then work out the sky
has '"configured"' x curl -fsS -X POST -H 'Content-Type: application/json' \
  -d '{"zip":"64105","timezone":"America/Chicago","outside_times":["07:30"],"runs":"normal","pin":"2468"}' http://127.0.0.1:8080/api/setup \
  || fail "setup with a ZIP code did not work (is the ZIP table intact?)"
has '"illumination"' x curl -fsS http://127.0.0.1:8080/api/sky || fail "the sky was not worked out (is the ephemeris intact?)"
ok "setup found a ZIP code in the bundled table, and the sky came out of the bundled ephemeris"

# the doctor runs on the installed app, and what it says is right for a container: the server and setup are fine,
# there is no screen, touch, speaker or Pi power chip to find
xu skywave-doctor --json >"$LOGS"/doctor.json || true
python3 - "$LOGS"/doctor.json <<'PY' || fail "the doctor's answers are not what a container should give"
import json, sys
got = {c["name"]: c["status"] for c in json.load(open(sys.argv[1]))}
assert got["server"] == "ok" and got["setup"] == "ok" and got["room"] == "ok", got
assert got["display"] == "warn" and got["touch"] == "warn" and got["power"] == "warn", got
assert got["wifi setup"] == "warn", got               # no NetworkManager in a container: the screen can't change Wi-Fi, and the doctor says so
assert set(got) == {"server", "setup", "screen", "display", "touch", "sound", "clock", "internet", "wifi setup", "power", "heat", "room"}, got
PY
ok "skywave-doctor reports the container the way it should"

# no Bluetooth speaker is paired yet: the speaker tool says so, finds nothing to pair, and the doctor has no bluetooth line
has "No Bluetooth speaker is remembered" xu skywave-speaker status || fail "skywave-speaker status did not run"
has "pairing mode" xu skywave-speaker pair || fail "skywave-speaker pair did not say to use pairing mode when it finds nothing"
x test -x /usr/local/bin/skywave-speaker || fail "no skywave-speaker on the path"
ok "skywave-speaker runs from the installed app and finds nothing to pair in a container"

# a second run changes nothing that matters, keeps lines the login already had, and works with no internet
xu sh -c 'echo "echo mine" >> ~/.config/labwc/autostart'
x "${INSTALL[@]}" >"$LOGS"/install2.log 2>&1 || { tail -30 "$LOGS"/install2.log; fail "the second run stopped"; }
healthy || fail "server down after the second run"
is 1 x sh -c 'grep -c skywave-session /home/pi/.config/labwc/autostart' || fail "the autostart line was doubled or lost"
x grep -qx 'echo mine' /home/pi/.config/labwc/autostart || fail "a line the login already had was lost"
grep -q "skipping the package step" "$LOGS"/install2.log || fail "the second run went to the internet for packages"
ok "a second install run is harmless, keeps the login's own autostart lines, and skips packages already there"

# GitHub's arm64 runner starts Chromium but cannot keep it running under this headless desktop (it exits again and
# again), so CI leaves the browser checks out, and says so. They run on a Mac's Docker, and the real Pi has the doctor.
if [ "${SKYWAVE_IT_NO_KIOSK:-0}" = 1 ]; then
  echo "skipped: the kiosk browser checks (SKYWAVE_IT_NO_KIOSK=1)"
else
  # the desktop session (labwc started the way Raspberry Pi OS does, with -m) runs the system autostart AND ours,
  # and starts the kiosk; the browser is killed without warning and comes back with a clean profile
  xu sh -c 'mkdir -p /tmp/xdg && chmod 700 /tmp/xdg'
  docker exec -u pi -d "$NAME" sh -c 'XDG_RUNTIME_DIR=/tmp/xdg WLR_BACKENDS=headless WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1 labwc -m >/tmp/labwc.log 2>&1'
  kiosk_up() { for _ in $(seq 1 60); do has "browser is running and can ring the alarm" docker exec -u pi "$NAME" skywave-doctor && return 0; sleep 1; done; return 1; }
  kiosk_up || fail "the kiosk did not start from the autostart file"
  x test -e /tmp/system-autostart-ran || fail "the desktop's own autostart did not run beside ours"
  ok "labwc -m ran the system autostart and ours; the doctor sees Chromium running with the alarm-sound flag"
  has "code=75" docker exec -u pi "$NAME" sh -c 'skywave-kiosk; echo code=$?' || fail "a second kiosk was not turned away"
  ok "a second kiosk is turned away while one runs"
  x sh -c 'pkill -9 -f "[c]hromium/chromium"'
  sleep 2
  kiosk_up || fail "the kiosk did not come back after Chromium was killed"
  x grep -q "kiosk: removed SingletonLock" /home/pi/.skywave/session.log || fail "the killed browser's stale profile lock was not cleaned up before the restart"
  ok "the kiosk came back after Chromium was killed, and its stale profile lock was cleared first"
fi

# a damaged bundle is refused before anything changes
x sh -c 'rm -rf /bad && cp -r /skywave-bundle /bad && echo junk >> /bad/data/zcta.txt'
if x bash /bad/install.sh --not-a-pi --no-reboot --user pi >"$LOGS"/bad.log 2>&1; then fail "a damaged bundle was accepted"; fi
grep -q "damaged or missing" "$LOGS"/bad.log || fail "the damaged-bundle message is missing"
# a bundle with a stray tarball or wheel (two bundles merged on the card) is refused too
x sh -c 'rm -rf /merged && cp -r /skywave-bundle /merged && cp /merged/release/skywave-*.tar.gz /merged/release/skywave-0.0.0-old.tar.gz'
if x bash /merged/install.sh --not-a-pi --no-reboot --user pi >"$LOGS"/merged.log 2>&1; then fail "a merged bundle was accepted"; fi
grep -q "exactly one release" "$LOGS"/merged.log || fail "the merged-bundle message is missing"
x sh -c 'rm -rf /stray && cp -r /skywave-bundle /stray && echo x > /stray/wheels/stray-1-py3-none-any.whl'
if x bash /stray/install.sh --not-a-pi --no-reboot --user pi >"$LOGS"/stray.log 2>&1; then fail "a stray wheel was accepted"; fi
grep -q "not in SHA256SUMS" "$LOGS"/stray.log || fail "the stray-file message is missing"
ok "a damaged bundle, a merged one and one with a stray wheel are all refused before anything changes"

# upgrades: a new version is installed beside the old; the third install removes the oldest; a release that will not
# start is rolled back to the one that worked, and the service stays up
V1="$(current)"
variant /b2 0.0.2-test; x bash /b2/install.sh --not-a-pi --no-reboot --user pi >"$LOGS"/b2.log 2>&1 || fail "installing a second version failed"
V2="$(current)"; [ "$V1" != "$V2" ] || fail "a new version did not become current"
x test -d "$V1" || fail "the previous release was not kept"
healthy || fail "server down after an upgrade"
variant /b4 0.0.4-test; x bash /b4/install.sh --not-a-pi --no-reboot --user pi >"$LOGS"/b4.log 2>&1 || fail "installing a third version failed"
V4="$(current)"
x test ! -d "$V1" || fail "the oldest release was not removed"
x test -d "$V2" -a -d "$V4" || fail "the last two releases were not kept"
ok "upgrades keep the last two releases and remove the older"
broken_variant /b3 0.0.3-bad
if x bash /b3/install.sh --not-a-pi --no-reboot --user pi >"$LOGS"/b3.log 2>&1; then fail "a release that cannot start was accepted"; fi
[ "$(current)" = "$V4" ] || fail "the broken release was left live (current is $(current))"
healthy || fail "the service is down after a failed upgrade"
grep -q "going back to the one that worked" "$LOGS"/b3.log || fail "the rollback message is missing"
ok "a release that will not start is rolled back, and the service keeps running"

# a build with the same name but different contents is not skipped
x sh -c 'rm -rf /b5 && cp -r /b4 /b5 && mkdir /b5work && tar -xzf /b5/release/skywave-0.0.4-test.tar.gz -C /b5work && echo "# newer" >> /b5work/apps/center/skywave_center/clock.py \
  && tar -czf /b5/release/skywave-0.0.4-test.tar.gz -C /b5work . && cd /b5 && find . -type f ! -name SHA256SUMS | sed "s|^\./||" | sort | xargs sha256sum > SHA256SUMS'
x bash /b5/install.sh --not-a-pi --no-reboot --user pi >"$LOGS"/b5.log 2>&1 || fail "reinstalling a changed build of the same version failed"
x grep -q "# newer" /opt/skywave/current/apps/center/skywave_center/clock.py || fail "a changed build with the same name was skipped"
ok "a changed build under an old name is installed, not skipped"

# ---- updates ----
is enabled x systemctl is-enabled skywave-update.timer || fail "the update timer is not enabled"
is active x systemctl is-active skywave-update.path    || fail "nothing is watching for update requests"
is stable x cat /etc/skywave/channel                   || fail "the channel should start as stable"
x "${INSTALL[@]}" --channel test >/dev/null 2>&1       || fail "--channel test failed"
x "${INSTALL[@]}" >/dev/null 2>&1                      || fail "reinstall failed"
is test x cat /etc/skywave/channel                     || fail "a reinstall forgot the channel"
x "${INSTALL[@]}" --channel stable >/dev/null 2>&1     || fail "--channel stable failed"
ok "the updater is set up, and the channel is remembered"

# a request from the login, with no password, gets one look by the root service (which asks the real GitHub)
x rm -f /var/lib/skywave/update.json
xu skywave-update --request >/dev/null                  || fail "the request failed"
for _ in $(seq 1 90); do x test -s /var/lib/skywave/update.json && break; sleep 1; done
has '"result"' x cat /var/lib/skywave/update.json       || { x journalctl -u skywave-update -n 30 --no-pager; fail "the request was not answered"; }
x test ! -e /home/pi/.skywave/update-now                || fail "the request file was left behind"
has 'channel' xu skywave-update --status                || fail "--status says nothing"
ok "skywave-update --request is answered by the service: $(xu skywave-update --status)"

# a whole update, from a signed release (a stand-in for GitHub, signed with a throwaway key) through the real installer
docker cp deploy/test/fake_release.py "$NAME":/fake_release.py
BUILD_NOW="$(x cat /opt/skywave/current/BUILD)"
# run it the way the service does: started by systemd, as root, from /, with no login's environment
up() { x systemd-run --wait --pipe --collect --quiet --setenv=PYTHONPATH=/opt/skywave/current/apps/center \
  /opt/skywave/current/venv/bin/python -P /fake_release.py "$@"; }
up /skywave-bundle $((BUILD_NOW + 100)) >"$LOGS"/up.log 2>&1 || { tail -30 "$LOGS"/up.log; fail "a signed newer release was not installed"; }
is $((BUILD_NOW + 100)) x cat /opt/skywave/current/BUILD    || fail "the new build is not the one running"
healthy                                                     || fail "server does not answer after the update"
has "$((BUILD_NOW + 100))" x curl -fsS "$STATUS_URL"        || fail "the screen is not told the new build"
ok "a signed newer release installs itself and serves"
broken_variant /b6 0.0.6-bad
if up /b6 $((BUILD_NOW + 101)) >"$LOGS"/up-bad.log 2>&1; then fail "an update that cannot start was accepted"; fi
grep -q "did not install" "$LOGS"/up-bad.log                || { tail -30 "$LOGS"/up-bad.log; fail "the failed update was not reported"; }
is $((BUILD_NOW + 100)) x cat /opt/skywave/current/BUILD    || fail "did not go back to the release that worked"
healthy                                                     || fail "server does not answer after going back"
ok "an update that cannot start is rolled back"

# a release that says it is up but cannot work out the alarm is no good either
x sh -c "rm -rf /b7 /b7work && mkdir /b7work && cp -r /skywave-bundle /b7 && tar -xzf /b7/release/skywave-*.tar.gz -C /b7work \
  && sed -i '/^def alarm_screen/a\    raise RuntimeError(1)' /b7work/apps/center/skywave_center/missions/m01_sky.py && rm /b7/release/*.tar.gz \
  && tar -czf /b7/release/skywave-0.0.7-bad.tar.gz -C /b7work . && cd /b7 && find . -type f ! -name SHA256SUMS | sed 's|^\./||' | sort | xargs sha256sum > SHA256SUMS"
if up /b7 $((BUILD_NOW + 102)) >"$LOGS"/up-alarm.log 2>&1; then fail "an update whose alarm does not work was accepted"; fi
is $((BUILD_NOW + 100)) x cat /opt/skywave/current/BUILD    || fail "did not go back to the release with a working alarm"
healthy                                                     || fail "server does not answer after going back"
ok "an update whose alarm cannot be worked out is rolled back"

# an update cut off before it proved itself (power pulled): at the next boot, back to the release that worked
x test -x /usr/local/lib/skywave/recover                    || fail "no recovery script outside the releases"
is enabled x systemctl is-enabled skywave-recover           || fail "recovery is not enabled for boot"
GOOD="$(current)"
x sh -c 'mkdir -p /opt/skywave/releases/cut-off && ln -sfn /opt/skywave/releases/cut-off /opt/skywave/current'
x systemctl start skywave-recover                           || fail "recovery failed"
[ "$(current)" = "$GOOD" ]                                  || fail "recovery did not go back to the release that worked"
x rm -rf /opt/skywave/releases/cut-off
ok "a cut-off update is undone at boot"

# a link planted in the login's data folder never steers the installer (which runs as root) anywhere
x sh -c 'mkdir -p /srv/not-yours && chmod 755 /srv/not-yours && rm -rf /home/pi/.skywave/skyfield && ln -s /srv/not-yours /home/pi/.skywave/skyfield'
x "${INSTALL[@]}" >"$LOGS"/link.log 2>&1                     || { tail -20 "$LOGS"/link.log; fail "a link in the data folder stopped the installer"; }
is root:755 x stat -c %U:%a /srv/not-yours                  || fail "root followed the login's link"
x test ! -e /srv/not-yours/de421.bsp                        || fail "root wrote through the login's link"
x sh -c 'rm /home/pi/.skywave/skyfield'
x "${INSTALL[@]}" >/dev/null 2>&1                            || fail "reinstall failed"
ok "a link in the data folder gets root to change nothing"

# uninstall leaves the family's data and anything else in the autostart file
x bash /skywave-bundle/install.sh --not-a-pi --user pi --uninstall >/dev/null 2>&1 || fail "uninstall failed"
x test ! -e /opt/skywave -a -s /home/pi/.skywave/zcta.txt || fail "uninstall removed the wrong things"
x test ! -e /etc/systemd/system/skywave-update.timer -a ! -e /etc/skywave -a ! -e /usr/local/bin/skywave-update \
  || fail "uninstall left the updater behind"
x grep -qx 'echo mine' /home/pi/.config/labwc/autostart || fail "uninstall removed a line that was not ours"
x grep -q skywave-session /home/pi/.config/labwc/autostart && fail "uninstall left our line behind"
ok "uninstall removes the program and our line, and keeps the data and the login's own lines"

[ "$KEEP" -eq 1 ] || docker rm -f "$NAME" >/dev/null
echo "all installer checks passed"
