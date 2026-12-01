#!/usr/bin/env bash
# Ζωντανή ανακοίνωση Α3: παράθυρο ανακοίνωσης στον Client· ίδια βήματα με Windows (loopback).
# Το «Φάσμα» θέλει OpenGL, άρα οθόνη: χωρίς $DISPLAY ανοίγει Xvfb (xvfb-run, Mesa llvmpipe).
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
RUN=()
if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then RUN=(xvfb-run -a); fi
"${RUN[@]}" "$PYTHON" -m unittest tests.test_popup tests.test_client_tray tests.test_chimes tests.test_client_install -v
"${RUN[@]}" "$PYTHON" tools/popup_live_test.py "$@"
