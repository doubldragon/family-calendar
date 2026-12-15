#!/usr/bin/env bash
# Turn the monitor on or off.
#   screen.sh auto   switch to what the schedule in settings.toml says (run every minute
#                    by the family-calendar-screen user timer; does nothing if no change)
#   screen.sh on     turn on now (the schedule takes over again at the next change)
#   screen.sh off    turn off now
#   screen.sh hold     wake the screen and pause the schedule (kiosk.sh, before starting Chromium)
#   screen.sh release  let the schedule run again (kiosk.sh, once Chromium is full screen)
#
# Why hold: Chromium started while the monitor is asleep opens in a normal window instead
# of full screen. So after a night-time boot (or a Chromium restart) the screen stays on
# until Chromium is up, then the schedule turns it off within a minute.
#
# Works with the Wayland desktop (labwc, current Raspberry Pi OS) and the older X11 one.
# The monitor is put to sleep (DPMS) where possible, so the kiosk keeps running and is
# up to date the moment it wakes.
set -uo pipefail
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
# Last state the *schedule* applied. Manual on/off doesn't change it, so a manual switch
# lasts until the schedule's next change. Cleared on reboot, so boot re-applies.
STATE_FILE="$XDG_RUNTIME_DIR/family-calendar-screen"
READY_FILE="$XDG_RUNTIME_DIR/family-calendar-kiosk-ready"   # absent while held

log() { echo "screen: $*"; }

# The Pi's lights are the opposite of the screen: off while the display is showing, on
# (normal) while it sleeps, and on during boot until the kiosk wakes the screen.
# Skipped quietly if install.sh hasn't installed the helper yet.
LEDS=/usr/local/sbin/family-calendar-leds
lights() {   # $1 = screen state on|off
  [ -x "$LEDS" ] || return 0
  if [ "$1" = on ]; then sudo -n "$LEDS" off; else sudo -n "$LEDS" on; fi 2>/dev/null || true
}

find_wayland() {
  if [ -z "${WAYLAND_DISPLAY:-}" ]; then
    for sock in "$XDG_RUNTIME_DIR"/wayland-*; do
      case "$sock" in *.lock) continue ;; esac
      [ -S "$sock" ] && export WAYLAND_DISPLAY="${sock##*/}" && break
    done
  fi
  [ -n "${WAYLAND_DISPLAY:-}" ] && [ -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" ]
}

apply() {   # $1 = on|off. Returns non-zero if there's no desktop to talk to yet.
  switch_screen "$1" && lights "$1"
}

switch_screen() {
  local want="$1"
  if find_wayland; then
    if command -v wlopm >/dev/null; then
      wlopm --"$want" '*' && return 0
    fi
    if command -v wlr-randr >/dev/null; then
      local ok=1 output
      for output in $(wlr-randr | grep -E '^[^ ]' | awk '{print $1}'); do
        wlr-randr --output "$output" --"$want" && ok=0
      done
      return $ok
    fi
    log "no wlopm or wlr-randr installed"; return 1
  fi
  export DISPLAY="${DISPLAY:-:0}"
  if command -v xset >/dev/null && xset q >/dev/null 2>&1; then
    xset dpms force "$want" && return 0
  fi
  return 1   # desktop not running (yet)
}

case "${1:-}" in
  on|off)
    apply "$1" && log "turned $1 (until the schedule's next change)" ;;
  hold)
    rm -f "$READY_FILE" "$STATE_FILE"      # no state: the schedule re-applies after release
    apply on || true ;;
  release)
    touch "$READY_FILE" ;;
  auto)
    [ -f "$READY_FILE" ] || exit 0         # kiosk still starting
    want="$(cd "$APP_DIR" && .venv/bin/python -m app.screen)" || exit 1
    have="$(cat "$STATE_FILE" 2>/dev/null || true)"
    [ "$want" = "$have" ] && exit 0
    apply "$want" && echo "$want" > "$STATE_FILE" && log "schedule: turned $want" ;;
  *)
    echo "usage: $0 on|off|auto|hold|release" >&2; exit 2 ;;
esac
