#!/bin/sh
# Double-click launcher for the shop. Starts the software if it is not already running, then opens it in the browser.
cd "$(dirname "$0")" || exit 1
URL=http://127.0.0.1:5000
if ! curl -s -o /dev/null "$URL"; then
  if [ ! -d venv ]; then
    python3 -m venv venv && venv/bin/pip install -q -r requirements.txt || {
      notify-send "Clarion Billing" "First-time setup failed. Please call Anant." 2>/dev/null; exit 1; }
  fi
  venv/bin/pip install -q -r requirements.txt >/dev/null 2>&1 || true   # picks up newly added components (e.g. PDF support)
  mkdir -p data
  nohup venv/bin/python app.py >> data/server.log 2>&1 &
  for i in 1 2 3 4 5 6 7 8 9 10; do
    sleep 1
    curl -s -o /dev/null "$URL" && break
  done
fi
xdg-open "$URL" >/dev/null 2>&1
