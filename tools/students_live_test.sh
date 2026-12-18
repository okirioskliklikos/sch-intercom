#!/usr/bin/env bash
# Αυτόματη πραγματική δοκιμή «Μηνύματα → Μαθητές και εισαγωγή .data/CSV» (ίδια 16 βήματα με
# το .ps1) στο Linux ανάπτυξης. Κύριο σενάριο: tools\students_live_test.ps1 σε Windows (DPAPI).
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
"$PYTHON" -m unittest tests.test_students tests.test_teachers tests.test_messages -v
"$PYTHON" tools/students_live_test.py
