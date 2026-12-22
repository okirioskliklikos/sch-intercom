"""Εκκίνηση από checkout με Python 3.10+."""

import importlib.util
import subprocess
import sys
import venv
from pathlib import Path


def main():
    root = Path(__file__).resolve().parent
    python = Path(sys.executable)
    if not all(importlib.util.find_spec(m) for m in ("PySide6", "numpy")):
        env = root / ".venv-editor"
        python = env / (
            "Scripts/python.exe" if sys.platform == "win32" else "bin/python"
        )
        if not python.exists():
            venv.create(env, with_pip=True)
        if subprocess.call(
            [
                str(python),
                "-c",
                "import importlib.util,sys;sys.exit(not all(importlib.util.find_spec(m) for m in ('PySide6','numpy')))",
            ]
        ):
            subprocess.check_call(
                [
                    str(python),
                    "-m",
                    "pip",
                    "install",
                    "PySide6-Essentials>=6.6,<7",
                    "numpy>=1.24",
                ]
            )
    return subprocess.call([str(python), "-m", "editor"], cwd=root)


if __name__ == "__main__":
    sys.exit(main())
