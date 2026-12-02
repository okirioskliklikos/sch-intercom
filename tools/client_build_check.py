"""Παραγωγή setup.exe του Client με έλεγχο του πακέτου, PASS/FAIL ανά βήμα.

Τρέχει στα Windows του συντηρητή (internet για την ενσωματωμένη Python και τα wheels, Inno
Setup 7 ή 6). Φτιάχνει το δέντρο έκδοσης όπως το ``tools/build_release.py`` και, πριν
βγάλει το setup.exe, ελέγχει με την **Python του πακέτου** (όχι του .venv) ότι φορτώνουν
όλες οι εξαρτήσεις (miniaudio, numpy, sounddevice/PortAudio, PySide6 με OpenGL, pycaw,
winrt) και όλα τα modules του Client. Έτσι μια ξεχασμένη εξάρτηση φαίνεται εδώ και όχι στον
υπολογιστή του σχολείου.

    python tools/client_build_check.py [--version 1.0.0] [--manager-cert <manager-ca.pem>]
                                       [--sign <κλειδί.pem>]

Με --manager-cert το πιστοποιητικό του Manager μπαίνει μέσα στο setup.exe (tools/build_client.py,
εντολή build-client).

Αποτέλεσμα: dist/sch-intercom-client-<έκδοση>-setup.exe (και .sicu με --sign).
Στο Linux φτιάχνεται μόνο το δέντρο· τα βήματα που χρειάζονται Windows είναι SKIP.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shared.version import APP_VERSION, parse_version  # noqa: E402
from tools import build_release  # noqa: E402

TOTAL = 9
WINDOWS = os.name == "nt"

#: Εξαρτήσεις που φορτώνει ο Client (βλ. build_release.REQUIREMENTS)· (module, τι κάνει).
DEPENDENCIES = (
    ("sounddevice", "ήχος (PortAudio)"),
    ("miniaudio", "ήχοι έναρξης/λήξης"),
    ("numpy", "παράθυρο ανακοίνωσης"),
    ("cryptography", "TLS/ταυτότητα"),
    ("psutil", "CPU του παραθύρου"),
    ("comtypes", "COM"),
    ("pycaw.pycaw", "ένταση Windows"),
    ("winrt.windows.media.control", "παύση εφαρμογών media"),
)
QT_MODULES = ("PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "PySide6.QtSvg",
              "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets")
#: Αρχεία Qt που δεν φαίνονται με import αλλά χρειάζονται στα Windows.
QT_FILES = ("PySide6/plugins/platforms/qwindows.dll", "PySide6/opengl32sw.dll")

#: Τρέχει μέσα στην Python του πακέτου: import λίστας modules, JSON {module: σφάλμα ή ""}.
IMPORT_PROBE = r"""
import importlib, json, sys, traceback
sys.path.insert(0, sys.argv[1])
result = {}
for name in sys.argv[2:]:
    try:
        importlib.import_module(name)
        result[name] = ""
    except BaseException as exc:
        result[name] = (type(exc).__name__ + ": " + str(exc)).strip()[:300]
print("JSON:" + json.dumps(result))
"""

#: OpenGL του υπολογιστή που κάνει το build, μόνο για πληροφορία (όπως ο Client στην εκκίνηση).
GL_PROBE = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from PySide6.QtGui import QGuiApplication
app = QGuiApplication([])
from client.qt_spectrum_gl import gl_info
print("JSON:" + json.dumps(gl_info()))
"""


def app_modules(tree: Path) -> list[str]:
    """Όλα τα modules του client/ και shared/ του δέντρου (π.χ. client.qt_popup)."""
    app = tree / "app"
    names = []
    for path in sorted(app.rglob("*.py")):
        parts = list(path.relative_to(app).with_suffix("").parts)
        if parts[-1] == "__main__":
            continue
        if parts[-1] == "__init__":
            parts = parts[:-1]
        if parts:
            names.append(".".join(parts))
    return names


def package_python(tree: Path) -> Path:
    return tree / "python" / ("python.exe" if WINDOWS else "python")


def run_probe(python: Path, script: str, tree: Path, *args: str, timeout: float = 120):
    """Τρέχει ένα probe στην Python του πακέτου· (JSON αποτέλεσμα ή None, έξοδος)."""
    process = subprocess.run([str(python), "-c", script, str(tree / "app"), *args],
                             capture_output=True, timeout=timeout, encoding="utf-8",
                             errors="replace", cwd=str(tree))
    output = (process.stdout or "") + (process.stderr or "")
    for line in (process.stdout or "").splitlines():
        if line.startswith("JSON:"):
            return json.loads(line[5:]), output
    return None, output


def failed_imports(result: dict | None, output: str) -> str:
    if result is None:
        return "η Python του πακέτου δεν έτρεξε: " + output.strip()[-300:]
    bad = [f"{name} ({error})" for name, error in result.items() if error]
    return "; ".join(bad)


class Check:
    def __init__(self, args):
        self.args = args
        self.out: Path = args.out
        self.version: str = args.version
        self.tree: Path | None = None
        self.python: Path | None = args.probe_python.absolute() if args.probe_python else None
        self.iscc: Path | None = None
        self.setup: Path | None = None
        self.results: list[tuple[str, str, str]] = []

    def result(self, name: str, word: str, detail: str = "") -> None:
        self.results.append((name, word, detail))
        text = f"{word} {len(self.results):02d}/{TOTAL}: {name}"
        print(f"\n=== {text}" + (f" — {detail}" if detail else "") + "\n", flush=True)

    def step(self, name: str, action) -> None:
        try:
            outcome = action()
            word, detail = outcome if isinstance(outcome, tuple) else (
                "PASS" if outcome else "FAIL", "")
            if word is True or word is False:
                word = "PASS" if word else "FAIL"
        except Exception as exc:  # η δοκιμή αναφέρει, δεν κρύβει
            word, detail = "FAIL", f"{type(exc).__name__}: {exc}"
        self.result(name, word, detail)

    def can_probe(self) -> bool:
        return self.tree is not None and self.python is not None and self.python.exists()

    # -------------------------------------------------------------- βήματα
    def s00_cert(self):
        if self.args.manager_cert is None:
            return "SKIP", "χωρίς --manager-cert: το setup.exe θα θέλει manager-ca.pem δίπλα του"
        from tools.build_client import check_manager_cert
        fingerprint = check_manager_cert(self.args.manager_cert)
        return True, f"θα μπει μέσα στο setup.exe· αποτύπωμα {fingerprint}"

    def s01_iscc(self):
        if self.args.no_setup:
            return "SKIP", "--no-setup"
        if not WINDOWS and self.args.iscc is None:
            return "SKIP", "όχι Windows"
        self.iscc = build_release.find_iscc(self.args.iscc)
        if self.iscc is None:
            return False, ("δεν βρέθηκε το Inno Setup 7 ή 6 (ISCC.exe)· εγκαταστήστε το από "
                           "https://jrsoftware.org/isdl.php")
        return True, str(self.iscc)

    def s02_tree(self):
        self.tree = build_release.build_tree(self.out, self.version,
                                             python_version=self.args.python_version,
                                             embed_zip=self.args.embed_zip)
        if self.python is None:
            self.python = package_python(self.tree)
        files = sum(1 for path in self.tree.rglob("*") if path.is_file())
        size = sum(path.stat().st_size for path in self.tree.rglob("*") if path.is_file())
        return True, f"{self.tree} ({files} αρχεία, {size / 1e6:.0f} MB)"

    def s03_dependencies(self):
        if not self.can_probe():
            return "SKIP", "η Python του πακέτου τρέχει μόνο στα Windows"
        result, output = run_probe(self.python, IMPORT_PROBE, self.tree,
                                   *(name for name, _ in DEPENDENCIES))
        bad = failed_imports(result, output)
        if bad:
            return False, bad
        return True, ", ".join(name.split(".")[0] for name, _ in DEPENDENCIES)

    def s04_qt(self):
        if not self.can_probe():
            return "SKIP", "η Python του πακέτου τρέχει μόνο στα Windows"
        result, output = run_probe(self.python, IMPORT_PROBE, self.tree, *QT_MODULES)
        bad = failed_imports(result, output)
        if WINDOWS and self.args.probe_python is None:
            site = self.tree / "python" / "Lib" / "site-packages"
            missing = [name for name in QT_FILES if not (site / name).exists()]
            if missing:
                bad = "; ".join(filter(None, [bad, "λείπουν: " + ", ".join(missing)]))
        if bad:
            return False, bad
        try:
            info, _ = run_probe(self.python, GL_PROBE, self.tree, timeout=60)
        except subprocess.TimeoutExpired:
            info = None
        if info:
            gl = f"OpenGL εδώ: {info.get('renderer')} ({info.get('version')})"
        else:
            gl = "OpenGL εδώ: δεν υπάρχει → ο Client θα δείχνει «Απλό»"
        return True, f"QtWidgets, QtOpenGL, QtOpenGLWidgets OK· {gl}"

    def s05_modules(self):
        if not self.can_probe():
            return "SKIP", "η Python του πακέτου τρέχει μόνο στα Windows"
        names = app_modules(self.tree)
        result, output = run_probe(self.python, IMPORT_PROBE, self.tree, *names)
        bad = failed_imports(result, output)
        if bad:
            return False, bad
        return True, f"{len(names)} modules"

    def s06_help(self):
        if not self.can_probe():
            return "SKIP", "η Python του πακέτου τρέχει μόνο στα Windows"
        env = dict(os.environ, PYTHONPATH=str(self.tree / "app"), PYTHONIOENCODING="utf-8")
        process = subprocess.run([str(self.python), "-m", "client.main", "--help"],
                                 capture_output=True, timeout=60, encoding="utf-8",
                                 errors="replace", cwd=str(self.tree / "app"), env=env)
        if process.returncode != 0 or "usage" not in process.stdout.lower():
            return False, f"κωδικός {process.returncode}: {(process.stderr or '').strip()[-300:]}"
        return True, "client.main --help"

    def s07_setup(self):
        if self.args.no_setup:
            return "SKIP", "--no-setup"
        if self.iscc is None:
            return ("SKIP", "όχι Windows") if not WINDOWS else (False, "χωρίς Inno Setup")
        if any(word == "FAIL" for _, word, _ in self.results):
            return False, "δεν φτιάχτηκε: απέτυχε προηγούμενος έλεγχος"
        process = subprocess.run(build_release.iscc_command(self.iscc, self.tree, self.version,
                                                            self.out, self.args.manager_cert),
                                 capture_output=True, encoding="utf-8", errors="replace")
        self.setup = Path(self.out) / f"sch-intercom-client-{self.version}-setup.exe"
        if process.returncode != 0 or not self.setup.exists():
            self.setup = None
            return False, f"ISCC κωδικός {process.returncode}: {process.stdout.strip()[-400:]}"
        return True, f"{self.setup.resolve()} ({self.setup.stat().st_size / 1e6:.0f} MB)"

    def s08_sign(self):
        if self.args.sign is None:
            return "SKIP", "χωρίς -Sign (δεν χρειάζεται για νέα εγκατάσταση)"
        if any(word == "FAIL" for _, word, _ in self.results):
            return False, "δεν φτιάχτηκε: απέτυχε προηγούμενο βήμα"
        from tools import release_sign
        release_sign.sign_tree(self.tree, self.args.sign, self.out, passphrase=self.passphrase,
                               version=self.version)
        package = Path(self.out) / f"sch-intercom-client-{self.version}.sicu"
        return package.exists(), str(package.resolve())

    def run(self) -> int:
        self.passphrase = None
        if self.args.sign is not None:
            from tools import release_sign
            self.passphrase = release_sign.ask_passphrase(self.args.passphrase_env)
        steps = [
            ("Πιστοποιητικό Manager", self.s00_cert),
            ("Inno Setup (ISCC.exe)", self.s01_iscc),
            (f"Δέντρο έκδοσης {self.version}: ενσωματωμένη Python, wheels, κώδικας Client",
             self.s02_tree),
            ("Εξαρτήσεις στην Python του πακέτου", self.s03_dependencies),
            ("PySide6 με OpenGL στην Python του πακέτου", self.s04_qt),
            ("Όλα τα modules client/ και shared/ φορτώνουν", self.s05_modules),
            ("Ο Client ξεκινά από το πακέτο (--help)", self.s06_help),
            ("setup.exe", self.s07_setup),
            ("Υπογεγραμμένη ενημέρωση .sicu", self.s08_sign),
        ]
        for index, (name, action) in enumerate(steps):
            if index == 3 and self.tree is None:
                for later, _ in steps[3:]:
                    self.result(later, "FAIL", "χωρίς δέντρο έκδοσης")
                break
            self.step(name, action)
        passed = sum(1 for _, word, _ in self.results if word == "PASS")
        skipped = sum(1 for _, word, _ in self.results if word == "SKIP")
        failed = TOTAL - passed - skipped
        print(f"\nΣΥΝΟΛΟ: {passed}/{TOTAL} PASS, {skipped} SKIP, {failed} FAIL", flush=True)
        if self.setup is not None and failed == 0:
            print(f"\nΈτοιμο για εγκατάσταση: {self.setup.resolve()}\n"
                  "Αντιγράψτε το στον υπολογιστή και τρέξτε το (χωρίς δικαιώματα διαχειριστή).",
                  flush=True)
            if self.args.manager_cert is not None:
                print("Το πιστοποιητικό του Manager είναι μέσα· δεν χρειάζεται manager-ca.pem δίπλα.",
                      flush=True)
        return 0 if failed == 0 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="setup.exe του Client με έλεγχο του πακέτου")
    parser.add_argument("--version", default=APP_VERSION, help=f"Έκδοση (προεπιλογή {APP_VERSION})")
    parser.add_argument("--python-version", default=platform.python_version())
    parser.add_argument("--embed-zip", type=Path, help="Τοπικό python-3.x.y-embed-amd64.zip")
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--iscc", default=None, help="Διαδρομή ISCC.exe (Inno Setup 7 ή 6)")
    parser.add_argument("--no-setup", action="store_true", help="Μόνο δέντρο και έλεγχοι")
    parser.add_argument("--sign", type=Path, default=None, metavar="ΚΛΕΙΔΙ.pem",
                        help="Και υπογεγραμμένο πακέτο ενημέρωσης .sicu")
    parser.add_argument("--manager-cert", type=Path, default=None, metavar="manager-ca.pem",
                        help="Πιστοποιητικό Manager μέσα στο setup.exe")
    parser.add_argument("--passphrase-env", default=None, help=argparse.SUPPRESS)
    #: Μόνο δοκιμές (Linux): άλλη Python για τα probes αντί για του πακέτου.
    parser.add_argument("--probe-python", type=Path, default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        parse_version(args.version)
    except ValueError as exc:
        parser.error(str(exc))
    if args.sign is not None and not args.sign.exists():
        parser.error(f"Δεν βρέθηκε το κλειδί: {args.sign}")
    return Check(args).run()


if __name__ == "__main__":
    sys.exit(main())
