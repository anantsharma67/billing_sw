#!/bin/sh
# Copies the shop data to another drive (USB pen drive, or a folder that syncs to Google Drive / OneDrive).
# Usage:  ./backup-now.sh /media/cryo/PENDRIVE
# Run it at least once a week, and after a busy day.
DEST="$1"
[ -n "$DEST" ] || { echo "Usage: ./backup-now.sh /path/to/pen-drive-or-cloud-folder"; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC="$HERE/data"
[ -d "$SRC" ] || { echo "No data folder yet - nothing to back up."; exit 1; }
mkdir -p "$DEST" 2>/dev/null || { echo "Cannot write to $DEST - is the drive plugged in?"; exit 1; }
OUT="$DEST/clarion-backup-$(date +%Y-%m-%d_%H%M)"
mkdir -p "$OUT" || { echo "Cannot create backup folder in $DEST"; exit 1; }
NEWEST=$(ls -t "$SRC"/snapshots/*.db 2>/dev/null | head -1)
[ -n "$NEWEST" ] && cp "$NEWEST" "$OUT/" || echo "WARNING: no database snapshot found yet"
for f in bill_copies deleted_copies; do [ -d "$SRC/$f" ] && cp -r "$SRC/$f" "$OUT/"; done
[ -f "$HERE/config.json" ] && cp "$HERE/config.json" "$OUT/"
echo "Backup saved to: $OUT"
