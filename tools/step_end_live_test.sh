#!/usr/bin/env bash
# «Τέλος βήματος» στα σενάρια (PR 136): unit tests + πραγματική δοκιμή 7 βημάτων (loopback).
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
QT_QPA_PLATFORM=offscreen "$PYTHON" -m unittest tests.test_scenarios_model tests.test_scenario_run tests.test_scenario_viewer tests.test_scenarios_page
QT_QPA_PLATFORM=offscreen "$PYTHON" tools/step_end_live_test.py "$@"
