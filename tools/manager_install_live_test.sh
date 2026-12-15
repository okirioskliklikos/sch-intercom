#!/usr/bin/env bash
set -u
cd "$(dirname "$0")/.." || exit 1
python_cmd=python
if [ -x .venv/bin/python ]; then python_cmd=.venv/bin/python; fi
QT_QPA_PLATFORM=offscreen "$python_cmd" -m pytest -q tests/test_manager_installer.py tests/test_manager_installed_qt.py
result=$?
if [ "$result" -eq 0 ]; then
  echo 'PASS: κοινή λογική Manager/Client και κανονικός τερματισμός'
  echo 'ΣΥΝΟΛΟ 1/1 PASS (χωρίς Windows setup/Firewall)'
else
  echo 'FAIL: κοινή λογική Manager/Client'
  echo 'ΣΥΝΟΛΟ 0/1 PASS'
fi
exit "$result"
