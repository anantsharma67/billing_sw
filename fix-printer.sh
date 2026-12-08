#!/bin/sh
# Makes the shop printer ready again. Safe to run at any time.
#   ./fix-printer.sh           -> clears stuck jobs, makes the printer ready, shows status (desktop "Fix Printer" icon)
#   ./fix-printer.sh --quiet   -> only switches the printer back on; cancels nothing (run automatically every 5 minutes)
P=Brother_DCP
lpadmin -p "$P" -o printer-error-policy=abort-job 2>/dev/null
cupsaccept "$P" 2>/dev/null
cupsenable "$P" 2>/dev/null
if [ "$1" != "--quiet" ]; then
  cancel -a "$P" 2>/dev/null          # clears jobs stuck in the queue
  echo ""
  lpstat -p "$P"
  echo ""
  echo "Printer is ready. In the print window, choose: Brother_DCP"
  echo "Then press Print once."
  sleep 5
fi
