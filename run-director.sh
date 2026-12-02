#!/bin/sh
# Director (Manager) με GUI από τη ρίζα του repository: ./run-director.sh [επιπλέον παράμετροι]
cd "$(dirname "$0")" || exit 1
if [ -x .venv/bin/python ]; then PY=.venv/bin/python; else PY=python3; fi
exec "$PY" tools/run_director.py "$@"
