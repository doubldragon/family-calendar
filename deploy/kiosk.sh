#!/usr/bin/env bash
# Started by the desktop at login (~/.config/autostart/family-calendar-kiosk.desktop).
# Waits for the app, then shows the display full screen in Chromium, restarting it if it exits.
set -uo pipefail
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
URL="http://localhost:5000/display"
PROFILE="$HOME/.local/share/family-calendar/chromium"   # separate from any normal browsing

for _ in $(seq 1 90); do                      # wait up to ~3 min for the service after boot
  curl -fs http://localhost:5000/healthz >/dev/null && break
  sleep 2
done

CHROMIUM="$(command -v chromium || command -v chromium-browser)"
mkdir -p "$PROFILE"
while true; do
  # After a power cut Chromium thinks it crashed and shows a "Restore pages?" bar; clear that.
  prefs="$PROFILE/Default/Preferences"
  if [ -f "$prefs" ]; then
    sed -i 's/"exited_cleanly":false/"exited_cleanly":true/; s/"exit_type":"[^"]*"/"exit_type":"Normal"/' "$prefs"
  fi
  # Chromium needs the monitor awake to open full screen: wake it and pause the schedule,
  # then let the schedule take over again once Chromium is up (night: dark within a minute).
  "$APP_DIR/deploy/screen.sh" hold
  (sleep 30; "$APP_DIR/deploy/screen.sh" release) &
  "$CHROMIUM" --kiosk "$URL" \
    --user-data-dir="$PROFILE" \
    --noerrdialogs --disable-infobars --no-first-run \
    --disable-session-crashed-bubble --disable-features=Translate,TranslateUI \
    --overscroll-history-navigation=0 --password-store=basic \
    --check-for-update-interval=31536000
  sleep 5                                     # crashed or closed: start it again
done
