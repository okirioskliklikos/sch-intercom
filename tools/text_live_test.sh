#!/usr/bin/env bash
# Ζωντανή ανακοίνωση Α4: κείμενο και «Καταγραφές»· ίδια βήματα με Windows (loopback).
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
QT_QPA_PLATFORM=offscreen "$PYTHON" -m unittest tests.test_announcement_text tests.test_chimes tests.test_backup tests.test_director_qt_gui tests.test_popup tests.test_client_tray -v
"$PYTHON" tools/text_live_test.py "$@"
