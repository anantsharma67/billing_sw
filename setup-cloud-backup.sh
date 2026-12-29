#!/bin/sh
# One-time setup of the automatic cloud backup. Safe to run again at any time.
cd "$(dirname "$0")" || exit 1
PY=python3
[ -x venv/bin/python ] && PY=venv/bin/python

echo
echo "  Clarion billing - automatic cloud backup"
echo "  ----------------------------------------"
echo "  Every bill and payment is copied to a free cloud drive within seconds."
echo "  If the internet is off, it waits and sends everything when it is back."
echo
echo "  Where should the backup be kept?"
echo "    1) Google Drive       (15 GB free, uses your Gmail account)"
echo "    2) Dropbox            (2 GB free)"
echo "    3) Microsoft OneDrive (5 GB free)"
echo "    4) A folder           (a USB drive, or the folder of a sync app such as Dropbox or MEGA)"
printf "  Type 1, 2, 3 or 4 and press Enter: "
read choice

case "$choice" in
  1) TYPE=drive;    NAME=clarion-gdrive ;;
  2) TYPE=dropbox;  NAME=clarion-dropbox ;;
  3) TYPE=onedrive; NAME=clarion-onedrive ;;
  4) TYPE=folder ;;
  *) echo "  Please run this again and type 1, 2, 3 or 4."; exit 1 ;;
esac

if [ "$TYPE" = folder ]; then
  printf "  Full path of the folder (for example /home/yourname/Dropbox/ClarionBilling): "
  read FOLDER
  mkdir -p "$FOLDER" || { echo "  Could not create that folder."; exit 1; }
  $PY cloud_sync.py set folder "$FOLDER" || exit 1
else
  if ! command -v rclone >/dev/null 2>&1; then
    echo
    echo "  Installing 'rclone' - a free, widely used program that talks to cloud drives."
    echo "  Your computer password may be asked."
    sudo apt-get update && sudo apt-get install -y rclone || {
      echo "  rclone could not be installed automatically. Install it from https://rclone.org/install/ and run this again."
      exit 1
    }
  fi
  if rclone listremotes | grep -qx "$NAME:"; then
    echo "  $NAME is already connected."
  else
    echo
    echo "  A browser window will open. Sign in to your account and press Allow."
    echo "  (If no window opens, press Ctrl+C and run:  rclone config  )"
    if [ "$TYPE" = drive ]; then
      rclone config create "$NAME" drive scope drive.file
    else
      rclone config create "$NAME" "$TYPE"
    fi || { echo "  Connecting did not finish. You can try again, or run:  rclone config"; exit 1; }
  fi
  $PY cloud_sync.py set rclone "$NAME:ClarionBilling" || exit 1
fi

echo
echo "  Testing the connection..."
$PY cloud_sync.py test || { echo "  The test failed. Fix the problem above and run this again."; exit 1; }
echo "  Sending the first full backup..."
$PY cloud_sync.py now
echo
echo "  Done. Open the billing software: the badge at the top right should say 'Backed up'."
echo
