#!/usr/bin/env bash
# Αυτόματη πραγματική δοκιμή «Μηνύματα → ρόλοι εκπαιδευτικών» (ίδια 14 βήματα με το .ps1)
# στο Linux ανάπτυξης. Κύριο σενάριο: tools\roles_live_test.ps1 σε Windows (DPAPI).
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
"$PYTHON" -m unittest tests.test_teacher_roles tests.test_teachers tests.test_students -v
"$PYTHON" tools/roles_live_test.py
