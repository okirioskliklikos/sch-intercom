#!/usr/bin/env bash
# Σειρά αιθουσών: unit tests και 13 βήματα PASS/FAIL (loopback).
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
QT_QPA_PLATFORM=offscreen "$PYTHON" -m unittest tests.test_room_order tests.test_security_page tests.test_logs_computers tests.test_scenarios_page tests.test_backup tests.test_ui_theme -v
QT_QPA_PLATFORM=offscreen "$PYTHON" tools/room_order_live_test.py "$@"
