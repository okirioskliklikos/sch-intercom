#!/usr/bin/env bash
# Αυτόματη πραγματική δοκιμή «Πληροφορίες» και εικονίδιο ανακοίνωσης (ίδια 11 βήματα με το .ps1)
# στο Linux ανάπτυξης. Κύριο σενάριο: tools\about_live_test.ps1 σε Windows.
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
"$PYTHON" -m unittest tests.test_third_party -v
"$PYTHON" tools/about_live_test.py "$@"
