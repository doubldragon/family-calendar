#!/usr/bin/env bash
# Copy the database into ~/family-calendar-data/backups/, safely while the app is running.
#   backup.sh              nightly backup (timer at 2:30 am); keeps the newest 14
#   backup.sh pre-update   taken by update.sh before updating; keeps the newest 5
# Prints the backup's path. Restore: stop the app, copy a backup over app.db, start it.
set -euo pipefail
DATA_DIR="${FAMCAL_DATA_DIR:-$HOME/family-calendar-data}"
DB="$DATA_DIR/app.db"
DEST="$DATA_DIR/backups"
KIND="${1:-nightly}"
case "$KIND" in
  nightly)    KEEP=14 ;;
  pre-update) KEEP=5 ;;
  *) echo "Usage: $0 [nightly|pre-update]" >&2; exit 2 ;;
esac

[ -f "$DB" ] || { echo "No database at $DB" >&2; exit 1; }
mkdir -p "$DEST"
file="$DEST/app-$(date +%Y-%m-%d-%H%M%S)-$KIND.db"
sqlite3 "$DB" ".backup '$file'"          # SQLite's online backup: consistent even mid-write
sqlite3 "$file" "PRAGMA quick_check" | grep -qx ok || { echo "Backup $file failed its check" >&2; exit 1; }

# Remove the oldest of this kind beyond KEEP (names sort by date).
ls -1 "$DEST"/app-*-"$KIND".db 2>/dev/null | sort -r | tail -n +$((KEEP + 1)) | while read -r old; do
  rm -f -- "$old"
done
echo "$file"
