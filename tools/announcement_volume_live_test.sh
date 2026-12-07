#!/usr/bin/env bash
# Ένταση ανακοινώσεων από τις Ρυθμίσεις → Ήχοι: ίδια βήματα με Windows (loopback· οι μετρήσεις
# έντασης γίνονται μόνο στα Windows, εδώ γράφουν SKIP).
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
QT_QPA_PLATFORM=offscreen "$PYTHON" -m unittest tests.test_announcement_volume_setting tests.test_announcement_volume tests.test_audio_policy_worker tests.test_sounds tests.test_sounds_page tests.test_security_page -v
"$PYTHON" tools/announcement_volume_live_test.py "$@"
