#!/usr/bin/env bash
# Αυτόματη πραγματική δοκιμή εισαγωγής αρχείων σεναρίων (ίδια 10 βήματα με το .ps1).
# Χρήση: tools/media_import_live_test.sh [--file bear.webm]
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
export QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-offscreen}"
"$PYTHON" -m unittest tests.test_scenarios_model tests.test_scenario_window
"$PYTHON" tools/media_import_live_test.py "$@"
