#!/usr/bin/env bash
# Επιβεβαίωση ακρόασης: unit tests + πραγματική δοκιμή Manager ↔ 3 Clients (loopback).
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
QT_QPA_PLATFORM=offscreen "$PYTHON" -m unittest tests.test_confirm tests.test_announcement_text tests.test_director_qt_gui tests.test_client_tray tests.test_change_request tests.test_heartbeat -v
"$PYTHON" tools/confirm_live_test.py "$@"
