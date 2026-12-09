#!/bin/sh
cd "$(dirname "$0")"
[ -d venv ] || { python3 -m venv venv && venv/bin/pip install -r requirements.txt; }
venv/bin/pip install -q -r requirements.txt >/dev/null 2>&1 || true   # picks up newly added components (e.g. PDF support); harmless if offline
venv/bin/python app.py
