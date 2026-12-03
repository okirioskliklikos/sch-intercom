#!/usr/bin/env bash
# Καταγραφές υπολογιστών + κωδικός σε πλαίσιο: unit tests και 9 βήματα PASS/FAIL (loopback).
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
QT_QPA_PLATFORM=offscreen "$PYTHON" -m unittest tests.test_logs_computers tests.test_announcement_text tests.test_change_request_director tests.test_security_page tests.test_maintenance tests.test_ui_theme -v
"$PYTHON" tools/logs_computers_live_test.py "$@"
