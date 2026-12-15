#!/usr/bin/env bash
# Αυτόματη πραγματική δοκιμή μικρότερων αντιγράφων κινούμενων εικόνων (ίδια 8 βήματα με το .ps1).
# Χρήση: tools/anim_derive_live_test.sh [--file bear.webm]
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
if [[ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then export QT_QPA_PLATFORM=offscreen; fi
"$PYTHON" -m unittest tests.test_anim_derive tests.test_scenario_media
"$PYTHON" tools/anim_derive_live_test.py "$@"
