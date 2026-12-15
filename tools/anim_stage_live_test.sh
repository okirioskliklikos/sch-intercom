#!/usr/bin/env bash
# Αυτόματη πραγματική δοκιμή κινούμενων εικόνων στη σκηνή σεναρίου (ίδια 6 βήματα με το .ps1).
# Χρήση: tools/anim_stage_live_test.sh [--file bear.webm]
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
if [[ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then export QT_QPA_PLATFORM=offscreen; fi
"$PYTHON" -m unittest tests.test_anim_decode tests.test_scenario_window -v
"$PYTHON" tools/anim_stage_live_test.py "$@"
