#!/usr/bin/env bash
# Μέτρηση player για σενάρια MP3/MP4 (ίδια βήματα με το .ps1). Σε Linux χωρίς γραφικό
# περιβάλλον ελέγχει μόνο ότι όλα δουλεύουν· οι αριθμοί μετράνε σε πραγματικό υπολογιστή.
# Χρήση: tools/player_bench.sh [--file video.mp4]
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
if [[ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then export QT_QPA_PLATFORM=offscreen; fi
"$PYTHON" -m unittest tests.test_player_bench -v
"$PYTHON" tools/player_bench.py "$@"
