#!/usr/bin/env bash
# One-time setup on the Raspberry Pi (safe to run again). Run as your normal user,
# from the cloned repo, over SSH or in a terminal on the Pi:
#   ~/family-calendar/deploy/install.sh
# It will ask for your password once (sudo) for the system-wide steps.
set -euo pipefail
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
USER_NAME="$(id -un)"
step() { printf '\n==> %s\n' "$*"; }

if [ "$(id -u)" -eq 0 ]; then
  echo "Run this as your normal user, not with sudo." >&2; exit 1
fi
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
  echo "Python 3.11 or newer is needed (Raspberry Pi OS Bookworm or later)." >&2; exit 1
fi

step "Installing system packages"
sudo apt-get update -qq
sudo apt-get install -y -qq python3-venv sqlite3 curl wlr-randr fonts-noto-color-emoji   # emoji: birthday 🎂
sudo apt-get install -y -qq wlopm 2>/dev/null || echo "(wlopm not available; using wlr-randr for the screen)"
command -v chromium >/dev/null || command -v chromium-browser >/dev/null || sudo apt-get install -y -qq chromium

step "Creating the Python environment"
[ -x "$APP_DIR/.venv/bin/python" ] || python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install --quiet --upgrade pip
"$APP_DIR/.venv/bin/pip" install --quiet -r "$APP_DIR/requirements.txt"

step "Preparing the data folder (~/family-calendar-data)"
(cd "$APP_DIR" && .venv/bin/python -c 'from app import config; d = config.data_dir(); config.load_settings(d); print(d)')

step "Installing the web app service"
sed -e "s|@USER@|$USER_NAME|g" -e "s|@APP_DIR@|$APP_DIR|g" "$APP_DIR/deploy/family-calendar.service" \
  | sudo tee /etc/systemd/system/family-calendar.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --quiet family-calendar
sudo systemctl restart family-calendar

step "Letting the updater restart the app and the screen switch the Pi's lights (no password for just those)"
SYSTEMCTL="$(command -v systemctl)"
LEDS=/usr/local/sbin/family-calendar-leds
sudo install -o root -g root -m 0755 "$APP_DIR/deploy/leds.sh" "$LEDS"
SUDOERS_TMP="$(mktemp)"
cat > "$SUDOERS_TMP" <<SUDOERS
# Installed by family-calendar/deploy/install.sh: lets deploy/update.sh restart the app,
# and deploy/screen.sh turn the Pi's lights off while the display is showing.
$USER_NAME ALL=(root) NOPASSWD: $SYSTEMCTL restart family-calendar, $SYSTEMCTL stop family-calendar, $LEDS on, $LEDS off
SUDOERS
sudo visudo -cqf "$SUDOERS_TMP"
sudo install -m 0440 "$SUDOERS_TMP" /etc/sudoers.d/family-calendar
rm -f "$SUDOERS_TMP"

step "Desktop: log in automatically, no screen blanking"
if command -v raspi-config >/dev/null; then
  sudo raspi-config nonint do_boot_behaviour B4   # desktop, auto-login as this user
  sudo raspi-config nonint do_blanking 1          # never blank the screen
else
  echo "raspi-config not found: set desktop auto-login and disable screen blanking by hand."
fi

step "Monitor: ignore its unplug/replug blips when it goes to sleep"
# Many HDMI monitors look briefly unplugged when they go to sleep (while scanning their
# inputs). The desktop then treats them as a new screen and wakes them seconds later.
# vc4.force_hotplug makes the Pi treat the port as always connected. Takes effect on reboot.
CMDLINE=/boot/firmware/cmdline.txt
[ -f "$CMDLINE" ] || CMDLINE=/boot/cmdline.txt
if [ -f "$CMDLINE" ] && ! grep -q "vc4.force_hotplug" "$CMDLINE"; then
  port_mask=1                                   # HDMI 0, next to the power socket
  for status in /sys/class/drm/card*-HDMI-A-2/status; do
    [ -f "$status" ] && [ "$(cat "$status")" = connected ] && port_mask=2
  done
  sudo cp "$CMDLINE" "$CMDLINE.bak"
  sudo sed -i "1 s/\$/ vc4.force_hotplug=$port_mask/" "$CMDLINE"
  echo "Added vc4.force_hotplug=$port_mask to $CMDLINE (backup: $CMDLINE.bak)."
fi

step "Wi-Fi: turn off power saving (keeps $(hostname).local reachable)"
# NetworkManager turns Wi-Fi power saving on by default. While the radio dozes, the Pi can
# stop answering mDNS lookups, so <hostname>.local stops resolving. Takes effect on reboot.
if [ -d /etc/NetworkManager/conf.d ]; then
  printf '[connection]\nwifi.powersave = 2\n' \
    | sudo tee /etc/NetworkManager/conf.d/family-calendar-wifi-powersave.conf >/dev/null
  sudo iw dev wlan0 set power_save off 2>/dev/null || true   # also now, without dropping SSH
else
  echo "NetworkManager not found: turn off Wi-Fi power saving by hand if .local stops resolving."
fi

step "Kiosk: open the display full screen at login"
mkdir -p "$HOME/.config/autostart"
cat > "$HOME/.config/autostart/family-calendar-kiosk.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Family Calendar kiosk
Exec=$APP_DIR/deploy/kiosk.sh
X-GNOME-Autostart-enabled=true
DESKTOP

step "Screen schedule: check every minute (times from settings.toml)"
mkdir -p "$HOME/.config/systemd/user"
cat > "$HOME/.config/systemd/user/family-calendar-screen.service" <<UNIT
[Unit]
Description=Family Calendar: turn the monitor on/off on schedule

[Service]
Type=oneshot
ExecStart=$APP_DIR/deploy/screen.sh auto
UNIT
cat > "$HOME/.config/systemd/user/family-calendar-screen.timer" <<UNIT
[Unit]
Description=Family Calendar: check the screen schedule every minute

[Timer]
OnCalendar=*-*-* *:*:00
AccuracySec=1s

[Install]
WantedBy=timers.target
UNIT

step "Nightly database backup (2:30 am) and app update from GitHub (3:00 am)"
# name, description, command, time, catch up after being off?
add_nightly() {
  cat > "$HOME/.config/systemd/user/family-calendar-$1.service" <<UNIT
[Unit]
Description=Family Calendar: $2
After=network-online.target

[Service]
Type=oneshot
ExecStart=$3
UNIT
  cat > "$HOME/.config/systemd/user/family-calendar-$1.timer" <<UNIT
[Unit]
Description=Family Calendar: $2 (nightly)

[Timer]
OnCalendar=*-*-* $4
Persistent=$5

[Install]
WantedBy=timers.target
UNIT
}
add_nightly backup "back up the database" "$APP_DIR/deploy/backup.sh" "02:30:00" true
add_nightly update "update from GitHub"   "$APP_DIR/deploy/update.sh" "03:00:00" false

sudo loginctl enable-linger "$USER_NAME"     # keep user timers running
systemctl --user daemon-reload
for timer in screen backup update; do
  systemctl --user enable --now --quiet "family-calendar-$timer.timer"
done

step "Checking the app"
for _ in $(seq 1 30); do
  curl -fs http://localhost:5000/healthz >/dev/null && break
  sleep 1
done
if curl -fs http://localhost:5000/healthz >/dev/null; then
  echo "The app is running."
else
  echo "The app didn't answer. See: journalctl -u family-calendar -n 50" >&2
  exit 1
fi

HOST="$(hostname)"
cat <<DONE

All set. Reboot to start the kiosk:  sudo reboot

  Admin page (from any computer at home):  http://$HOST.local:5000/admin
  Display:                                  http://$HOST.local:5000/display
  Settings file:  ~/family-calendar-data/settings.toml
                  (then: sudo systemctl restart family-calendar)
  App log:        journalctl -u family-calendar -f
  Update log:     ~/family-calendar-data/update.log  (updates nightly at 3:00 am)
  Backups:        ~/family-calendar-data/backups/
DONE
