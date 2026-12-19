#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
"$PYTHON" -m unittest tests.test_accounts tests.test_account_protocol tests.test_teaching_hours tests.test_qt_account
"$PYTHON" tools/teacher_login_live_test.py "$@"
