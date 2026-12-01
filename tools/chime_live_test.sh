#!/usr/bin/env bash
# Ζωντανή ανακοίνωση Α2: ήχοι έναρξης/λήξης· ίδια βήματα με Windows (loopback, --no-ear χωρίς ακρόαση).
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
QT_QPA_PLATFORM=offscreen "$PYTHON" -m unittest tests.test_chimes tests.test_sounds tests.test_sounds_page tests.test_director_microphone tests.test_director_qt_gui tests.test_announcement_volume -v
"$PYTHON" tools/chime_live_test.py "$@"
