#!/usr/bin/env bash
# Διορθώσεις δοκιμής Win10/Win11: unit tests και 8 βήματα PASS/FAIL (loopback).
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
QT_QPA_PLATFORM=offscreen "$PYTHON" -m unittest tests.test_win_fixes tests.test_client_tray tests.test_announcement_text tests.test_popup tests.test_security_page tests.test_registry_sync tests.test_client_install -v
QT_QPA_PLATFORM=offscreen "$PYTHON" tools/win_fixes_live_test.py "$@"
