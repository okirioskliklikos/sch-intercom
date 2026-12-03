#!/usr/bin/env bash
# Σελίδα «Αίθουσες» + καρτέλα «Αιτήσεις»: unit tests και 10 βήματα PASS/FAIL (loopback).
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
QT_QPA_PLATFORM=offscreen "$PYTHON" -m unittest tests.test_security_page tests.test_capacity_notices tests.test_logs_computers tests.test_new_identity tests.test_manager_role_gui tests.test_maintenance tests.test_ui_theme -v
QT_QPA_PLATFORM=offscreen "$PYTHON" tools/rooms_live_test.py "$@"
