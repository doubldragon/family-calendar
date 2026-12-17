#!/usr/bin/env bash
# Update the app from GitHub. Runs nightly at 3:00 am (family-calendar-update.timer);
# also fine to run by hand over SSH:  ~/family-calendar/deploy/update.sh
#
#  0. Save yesterday's missed chores to the chore history (record_chores.py). Done first,
#     so it happens even with no update or no internet. A failure doesn't stop the update.
#  1. Fetch main. Stop if there's nothing new.
#  2. Back up the database, fast-forward to the new commit, install Python packages if
#     requirements.txt changed, restart the app.
#  3. Health check: /healthz must answer within 60 s.
#  4. If it doesn't, roll back to the previous commit (and the database backup, if the
#     new code changed the database), restart, and don't retry that commit again.
# Every run adds a line to ~/family-calendar-data/update.log (shown on the admin page).
set -uo pipefail
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
DATA_DIR="${FAMCAL_DATA_DIR:-$HOME/family-calendar-data}"
LOG="$DATA_DIR/update.log"
SKIP="$DATA_DIR/update-skip"          # a commit that failed its health check
BRANCH="${FAMCAL_BRANCH:-main}"
HEALTH_URL="http://localhost:5000/healthz"

mkdir -p "$DATA_DIR"
log() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M')" "$*" | tee -a "$LOG"; }
short() { git rev-parse --short "$1"; }
schema() { sqlite3 "$DATA_DIR/app.db" "PRAGMA user_version" 2>/dev/null || echo "?"; }
restart() { sudo -n systemctl restart family-calendar; }
healthy() {
  for _ in $(seq 1 30); do
    curl -fs --max-time 3 "$HEALTH_URL" >/dev/null && return 0
    sleep 2
  done
  return 1
}
install_requirements() { "$APP_DIR/.venv/bin/pip" install --quiet -r "$APP_DIR/requirements.txt"; }

# Keep the log from growing forever.
if [ -f "$LOG" ] && [ "$(wc -l < "$LOG")" -gt 1000 ]; then
  tail -n 500 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"
fi

cd "$APP_DIR" || exit 1

if ! "$APP_DIR/.venv/bin/python" "$APP_DIR/deploy/record_chores.py"; then
  log "Couldn't record yesterday's chores. See: journalctl --user -u family-calendar-update -n 50"
fi

if ! git fetch --quiet origin "$BRANCH"; then
  log "Update check failed: couldn't reach GitHub."
  exit 1
fi
old="$(git rev-parse HEAD)"
new="$(git rev-parse "origin/$BRANCH")"

if git merge-base --is-ancestor "$new" "$old"; then
  log "Up to date ($(short "$old"))."
  exit 0
fi
if [ -f "$SKIP" ] && [ "$(cat "$SKIP")" = "$new" ]; then
  log "Skipped $(short "$new"): it failed its health check before. Push a fix to try again."
  exit 0
fi

backup="$("$APP_DIR/deploy/backup.sh" pre-update)" || { log "Update stopped: database backup failed."; exit 1; }
schema_before="$(schema)"

if ! git merge --ff-only --quiet "origin/$BRANCH"; then
  log "Update stopped: the Pi's copy has local changes (run 'git status' in $APP_DIR)."
  exit 1
fi
subject="$(git log -1 --format=%s)"

ok=1
if ! git diff --quiet "$old" "$new" -- requirements.txt; then
  install_requirements || ok=0
fi
[ "$ok" = 1 ] && restart && healthy || ok=0

if [ "$ok" = 1 ]; then
  rm -f "$SKIP"
  log "Updated $(short "$old") -> $(short "$new"): $subject"
  exit 0
fi

# --- Roll back ---
log "Update to $(short "$new") failed its health check; rolling back to $(short "$old")."
git reset --hard --quiet "$old"
git diff --quiet "$old" "$new" -- requirements.txt || install_requirements
if [ "$(schema)" != "$schema_before" ]; then
  # The new code changed the database; the old code may not understand it. Put back the
  # copy taken just before the update (anything changed in the last few minutes is lost).
  sudo -n systemctl stop family-calendar
  rm -f "$DATA_DIR/app.db-wal" "$DATA_DIR/app.db-shm"
  cp "$backup" "$DATA_DIR/app.db"
  log "Database restored from $(basename "$backup")."
fi
echo "$new" > "$SKIP"
if restart && healthy; then
  log "Rolled back to $(short "$old"); the app is running."
else
  log "Rolled back to $(short "$old"), but the app still isn't answering. See: journalctl -u family-calendar -n 50"
fi
exit 1
