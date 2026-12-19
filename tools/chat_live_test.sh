#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=python3
if [[ -x .venv/bin/python ]]; then PYTHON=.venv/bin/python; fi
"$PYTHON" -m unittest tests.test_chats tests.test_chat_protocol tests.test_qt_chat
"$PYTHON" tools/chat_live_test.py "$@"
