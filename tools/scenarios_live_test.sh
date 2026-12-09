#!/usr/bin/env bash
# Σενάρια: διανομή και εκτέλεση· ίδια βήματα με Windows (loopback, --no-ear χωρίς ακρόαση).
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
QT_QPA_PLATFORM=offscreen "$PYTHON" -m unittest tests.test_scenarios_model tests.test_scenario_media tests.test_scenario_run -v
"$PYTHON" tools/scenarios_live_test.py "$@"
