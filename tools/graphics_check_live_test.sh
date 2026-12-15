#!/usr/bin/env bash
# Έλεγχος γραφικών του Client (#125): ίδια βήματα με Windows (loopback). Θέλει οθόνη (OpenGL):
# χωρίς $DISPLAY ανοίγει Xvfb (Mesa llvmpipe) και τότε το OpenGL λογισμικού μετρά κανονικά
# (--allow-software-gl), αλλιώς δεν θα υπήρχε μέτρηση.
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
RUN=()
EXTRA=()
if [[ -z "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" ]]; then
    RUN=(xvfb-run -a -s "-screen 0 1920x1080x24")
    EXTRA=(--allow-software-gl)
fi
"${RUN[@]}" "$PYTHON" -m unittest tests.test_graphics_check tests.test_popup tests.test_client_install -v
"${RUN[@]}" "$PYTHON" tools/graphics_check_live_test.py "${EXTRA[@]}" "$@"
