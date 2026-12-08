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
cat > "$DESK/Fix Printer.desktop" <<EOT
[Desktop Entry]
Type=Application
Name=Fix Printer
Comment=Make the shop printer ready again
Exec=sh "$DIR/fix-printer.sh"
Path=$DIR
Icon=printer
Terminal=true
Categories=Office;
EOT
chmod +x "$DESK/Fix Printer.desktop"
chmod +x "$DIR/fix-printer.sh"
echo "Done. Double-click 'Clarion Billing' on the Desktop. Use 'Fix Printer' if a bill will not print."
echo "If it asks, right-click the icon and choose 'Allow Launching'."
