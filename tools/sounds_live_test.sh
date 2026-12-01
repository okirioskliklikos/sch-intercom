#!/usr/bin/env bash
# Ζωντανή ανακοίνωση Α1: ήχοι ανακοινώσεων· ίδια 13 βήματα με Windows (loopback, --no-ear χωρίς ακρόαση).
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
QT_QPA_PLATFORM=offscreen "$PYTHON" -m unittest tests.test_sounds tests.test_sounds_page tests.test_updates tests.test_updates_page tests.test_backup tests.test_maintenance -v
"$PYTHON" tools/sounds_live_test.py "$@"
