#!/bin/sh
# At boot, before Command Center starts: if the release "current" points at never proved it works (an update cut off by
# a power cut, say), go back to the newest release that did. The installer copies this outside the releases, so a bad
# release cannot take it along.
#     skywave-recover [/opt/skywave] [/etc/skywave] [the service file; the other units go beside it]
set -u
ROOT="${1:-/opt/skywave}"
ETC="${2:-/etc/skywave}"
UNIT="${3:-/etc/systemd/system/skywave.service}"

[ -e "$ROOT/current/.healthy" ] && exit 0
# shellcheck disable=SC2012
best="$(ls -t "$ROOT"/releases/*/.healthy 2>/dev/null | head -n 1)"      # the one that was last seen working
[ -n "$best" ] || exit 0
best="${best%/.healthy}"
ln -sfn "$best" "$ROOT/current" || exit 1
echo "skywave-recover: the last release never proved it works; back to $best"

# the unit files may be the unproved release's too
if [ -f "$ETC/install.env" ]; then
  # shellcheck source=/dev/null
  . "$ETC/install.env"                                                    # written by the installer: USER_NAME, DATA_DIR
  units="$(dirname "$UNIT")"
  for name in skywave.service skywave-update.service skywave-update.timer skywave-update.path; do
    [ -s "$best/deploy/systemd/$name" ] || continue
    sed -e "s|@USER@|$USER_NAME|g" -e "s|@ROOT@|$ROOT|g" -e "s|@DATA@|$DATA_DIR|g" "$best/deploy/systemd/$name" \
      > "$units/$name.new" && mv "$units/$name.new" "$units/$name"
  done
  systemctl daemon-reload
fi
exit 0
