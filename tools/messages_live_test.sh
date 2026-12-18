#!/usr/bin/env bash
# Αυτόματη πραγματική δοκιμή «Μηνύματα» 1ο κομμάτι (ίδια 15 βήματα με το .ps1) στο
# Linux ανάπτυξης. Κύριο σενάριο: tools\messages_live_test.ps1 σε Windows (DPAPI).
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
"$PYTHON" -m unittest tests.test_messages -v
"$PYTHON" tools/messages_live_test.py
