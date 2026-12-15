#!/usr/bin/env bash
# Αυτόματη πραγματική δοκιμή του Εφέ φάσματος ως βίντεο του Manager (ίδια 10 βήματα με το .ps1).
# Χρήση: tools/spectrum_video_live_test.sh
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
if [[ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then export QT_QPA_PLATFORM=offscreen; fi
"$PYTHON" -m unittest tests.test_spectrum_video tests.test_scenario_window -v
"$PYTHON" tools/spectrum_video_live_test.py "$@"
