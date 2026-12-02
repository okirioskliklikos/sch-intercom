#!/usr/bin/env bash
# Δ: έλεγχος του εγκαταστάτη (install-check.ps1)· χρειάζεται pwsh, αλλιώς SKIP.
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
"$PYTHON" tools/install_check_live_test.py
