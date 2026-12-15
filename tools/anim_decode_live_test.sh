#!/usr/bin/env bash
# Αυτόματη πραγματική δοκιμή αποκωδικοποίησης κινούμενων εικόνων (FFmpeg/PyAV), ίδια 13
# βήματα με το .ps1. Χρήση: tools/anim_decode_live_test.sh [--file bear.webm]
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
"$PYTHON" -m unittest tests.test_anim_decode -v
"$PYTHON" tools/anim_decode_live_test.py "$@"
