#!/bin/sh
# Run this ONCE (by Anant). It puts a "Clarion Billing" icon on the Desktop.
DIR="$(cd "$(dirname "$0")" && pwd)"
DESK="$(xdg-user-dir DESKTOP 2>/dev/null)"
[ -n "$DESK" ] || DESK="$HOME/Desktop"
mkdir -p "$DESK"
cat > "$DESK/Clarion Billing.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Clarion Billing
Comment=Open the shop billing software
Exec=sh "$DIR/open-billing.sh"
Path=$DIR
Icon=accessories-calculator
Terminal=false
Categories=Office;
EOF
chmod +x "$DESK/Clarion Billing.desktop"
chmod +x "$DIR/open-billing.sh"
echo "Done. Double-click 'Clarion Billing' on the Desktop."
echo "If it asks, right-click the icon and choose 'Allow Launching'."
