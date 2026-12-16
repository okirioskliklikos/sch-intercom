#!/usr/bin/env bash
# Βήμα 6: μετρήσεις γραφικών (ίδια βήματα με Windows, loopback). Θέλει οθόνη (OpenGL): χωρίς
# $DISPLAY ανοίγει Xvfb (Mesa llvmpipe) και τότε το OpenGL λογισμικού μετρά κανονικά
# (--allow-software-gl). Στο σχολικό PC τρέχει από το φορητό zip (run-grafika.bat).
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
RUN=()
EXTRA=()
if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
    RUN=(xvfb-run -a -s "-screen 0 1920x1080x24")
    EXTRA=(--allow-software-gl --no-eye)
fi
"${RUN[@]}" "$PYTHON" -m unittest tests.test_school_graphics -v
"${RUN[@]}" "$PYTHON" tools/school_graphics_test.py "${EXTRA[@]}" "$@"
