#!/usr/bin/env bash
# Διορθώσεις σεναρίων (review 10/12/2026): unit tests + πραγματική δοκιμή 9 βημάτων (loopback).
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
QT_QPA_PLATFORM=offscreen "$PYTHON" -m unittest tests.test_scenario_scheduler tests.test_scenario_run tests.test_scenario_media tests.test_scenarios_model tests.test_confirm tests.test_security_page tests.test_logs_computers
QT_QPA_PLATFORM=offscreen "$PYTHON" tools/scenario_fixes_live_test.py "$@"
