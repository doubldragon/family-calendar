#!/bin/sh
# Turn the Pi's power (red) and activity (green) lights off, or back to normal.
#   leds.sh off   while the display is showing (screen.sh, when the screen turns on)
#   leds.sh on    normal behaviour: at boot, and while the screen sleeps at night
#
# Needs root. install.sh copies it to /usr/local/sbin/family-calendar-leds (owned by root,
# so the copy in the repo can't be edited into something else) and lets screen.sh run it
# with sudo. Changes here reach the Pi when install.sh is run again.
set -eu
SAVE=/run/family-calendar-leds      # each light's normal trigger; cleared on reboot

case "${1:-}" in
  on|off) ;;
  *) echo "usage: $0 on|off" >&2; exit 2 ;;
esac
mkdir -p "$SAVE"

# PWR/ACT on current Raspberry Pi OS; led1/led0 on older releases.
for led in PWR ACT led0 led1; do
  dir="/sys/class/leds/$led"
  [ -w "$dir/trigger" ] || continue
  if [ "$1" = off ]; then
    # Remember the normal trigger (the [selected] one) the first time, so "on" can restore it.
    [ -s "$SAVE/$led" ] || sed -n 's/.*\[\([^]]*\)\].*/\1/p' "$dir/trigger" > "$SAVE/$led"
    echo none > "$dir/trigger"
    echo 0 > "$dir/brightness"
  elif [ -s "$SAVE/$led" ]; then
    cat "$SAVE/$led" > "$dir/trigger"
  fi
done
