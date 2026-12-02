"""Αυτόματη δοκιμή της εντολής build-client (setup.exe με το πιστοποιητικό Manager μέσα).

Στα Windows, με Inno Setup 7 ή 6 και internet. Τρέχει το πραγματικό build-client.cmd με
ένα δοκιμαστικό πιστοποιητικό και έκδοση δοκιμής 0.0.99 (δεν πειράζει τα δικά σας setup.exe).
Μετά ελέγχει ότι το setup.exe, χωρίς manager-ca.pem δίπλα του, χρησιμοποιεί το ενσωματωμένο.
Η πλήρης εγκατάσταση γίνεται σε προσωρινό φάκελο και μόνο αν δεν υπάρχει πραγματική
εγκατάσταση του Client σε αυτόν τον χρήστη (αλλιώς SKIP, για να μην την πειράξει).

    powershell -ExecutionPolicy Bypass -File tools\\build_client_live_test.ps1

Στο Linux τρέχουν μόνο τα βήματα σύνταξης/πιστοποιητικού· τα υπόλοιπα είναι SKIP.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.build_client import NO_REMEMBER_ENV, check_manager_cert  # noqa: E402

TOTAL = 10
WINDOWS = os.name == "nt"
VERSION = "0.0.99"
RUN_NAME = "SchIntercomBuildClientTest"


def make_certificate(path: Path, name: str, *, with_key: bool = False) -> None:
    from datetime import datetime, timedelta, timezone
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key = ec.generate_private_key(ec.SECP256R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=30))
            .sign(key, hashes.SHA256()))
    data = cert.public_bytes(serialization.Encoding.PEM)
    if with_key:
        data += key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption())
    path.write_bytes(data)


class LiveTest:
    def __init__(self, base: Path, dist: Path):
        self.base = base
        self.dist = dist
        self.cert = base / "certs" / "manager-ca.pem"
        self.other = base / "certs" / "other-ca.pem"
        self.with_key = base / "certs" / "with-key.pem"
        self.home = base / "app"
        self.data = base / "data"
        self.setup: Path | None = None
        self.results: list[tuple[str, str, str]] = []
        self.installed = False

    def result(self, name: str, word: str, detail: str = "") -> None:
        self.results.append((name, word, detail))
        text = f"{word} {len(self.results):02d}/{TOTAL}: {name}"
        print(f"\n=== {text}" + (f" — {detail}" if detail else "") + "\n", flush=True)

    def step(self, name: str, action) -> None:
        try:
            outcome = action()
            word, detail = outcome if isinstance(outcome, tuple) else (outcome, "")
            if word is True or word is False:
                word = "PASS" if word else "FAIL"
        except Exception as exc:  # η δοκιμή αναφέρει, δεν κρύβει
            word, detail = "FAIL", f"{type(exc).__name__}: {exc}"
        self.result(name, word, detail)

    # -------------------------------------------------------------- βοηθητικά
    def build_client(self, *args: str, timeout: float = 3600) -> subprocess.CompletedProcess:
        """Η πραγματική εντολή: build-client.cmd στα Windows, tools/build_client.py αλλού."""
        if WINDOWS:
            command = ["cmd", "/c", str(ROOT / "build-client.cmd"), *args]
        else:
            command = [sys.executable, str(ROOT / "tools" / "build_client.py"), *args]
        env = dict(os.environ, **{NO_REMEMBER_ENV: "1"})   # η δοκιμή δεν αλλάζει την τελευταία έκδοση
        return subprocess.run(command, capture_output=True, timeout=timeout, encoding="utf-8",
                               errors="replace", cwd=str(ROOT), env=env)

    def rejected(self, *args: str, expect: str):
        process = self.build_client(*args, timeout=120)
        text = process.stdout + process.stderr
        ok = process.returncode == 2 and "build-client <manager-ca.pem> [έκδοση]" in text \
            and expect in text
        return ok, f"κωδικός {process.returncode}: {text.strip().splitlines()[0] if text.strip() else ''}"

    def run_setup(self, setup: Path, *args: str) -> tuple[int, str]:
        log = self.base / f"setup-{len(self.results) + 1:02d}.log"
        process = subprocess.run([str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                                  f"/DIR={self.home}", f"/DATADIR={self.data}",
                                  f"/RUNNAME={RUN_NAME}", f"/LOG={log}", *args],
                                 capture_output=True, timeout=600)
        text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
        return process.returncode, text

    def need_windows(self):
        if not WINDOWS:
            return "SKIP", "μόνο Windows"
        if self.setup is None:
            return "FAIL", "δεν φτιάχτηκε setup.exe (βήμα 5)"
        return None

    def need_install(self):
        early = self.need_windows()
        if early:
            return early
        from tools.install_live_test import real_install_present
        if real_install_present() and not self.installed:
            return "SKIP", ("υπάρχει πραγματική εγκατάσταση του Client σε αυτόν τον χρήστη· "
                            "για πλήρη δοκιμή απεγκαταστήστε την πρώτα")
        return None

    # -------------------------------------------------------------- βήματα
    def s01_no_args(self):
        return self.rejected(expect="Δώστε το αρχείο pem")

    def s02_bad_version(self):
        return self.rejected(str(self.cert), "1.0", expect="x.y.z")

    def s03_swapped(self):
        return self.rejected(VERSION, str(self.cert), expect="Πρώτα το αρχείο pem")

    def s04_private_key(self):
        return self.rejected(str(self.with_key), VERSION, expect="ΙΔΙΩΤΙΚΟ ΚΛΕΙΔΙ")

    def s05_build(self):
        if not WINDOWS:
            return "SKIP", "το setup.exe φτιάχνεται μόνο στα Windows"
        fingerprint = check_manager_cert(self.cert)
        process = self.build_client(str(self.cert), VERSION)
        text = process.stdout + process.stderr
        print(text[-3000:], flush=True)
        setup = self.dist / f"sch-intercom-client-{VERSION}-setup.exe"
        problems = []
        if process.returncode != 0:
            problems.append(f"κωδικός {process.returncode}")
        if fingerprint.split(":")[0] not in text or fingerprint.split(":")[-1] not in text:
            problems.append("δεν τυπώθηκε το αποτύπωμα")
        if "0 FAIL" not in text:
            problems.append("οι έλεγχοι του πακέτου δεν πέρασαν όλοι")
        if not setup.exists():
            problems.append("λείπει το setup.exe")
        stamped = self.dist / "release" / VERSION / "app" / "shared" / "version.py"
        if f'APP_VERSION = "{VERSION}"' not in stamped.read_text(encoding="utf-8"):
            problems.append("το shared/version.py του πακέτου δεν έχει την έκδοση")
        if problems:
            return False, "; ".join(problems)
        # Σε άλλο φάκελο, χωρίς manager-ca.pem δίπλα.
        alone = self.base / "alone"
        alone.mkdir()
        self.setup = alone / setup.name
        shutil.copy2(setup, self.setup)
        return True, f"{setup} ({setup.stat().st_size / 1e6:.0f} MB)"

    def s06_embedded_without_install(self):
        early = self.need_windows()
        if early:
            return early
        # Χωρίς αίθουσα: ο εγκαταστάτης σταματά πριν αντιγράψει οτιδήποτε (κωδικός 7), αλλά
        # ΜΕΤΑ τον έλεγχο του πιστοποιητικού· άρα δεν αγγίζει καμία εγκατάσταση.
        code, log = self.run_setup(self.setup)
        ok = code == 7 and "ManagerCert=embedded" in log and not self.home.exists()
        return ok, f"κωδικός {code}, πηγή: " + ("ενσωματωμένο" if "ManagerCert=embedded" in log
                                               else "όχι ενσωματωμένο")

    def s07_install(self):
        early = self.need_install()
        if early:
            return early
        code, log = self.run_setup(self.setup, "/NOENROLL", "/NOSTART", "/MANAGERHOST=127.0.0.1")
        self.installed = (self.home / "unins000.exe").exists()
        installed = self.data / "manager-ca.pem"
        same = installed.exists() and installed.read_bytes() == self.cert.read_bytes()
        version_py = self.home / "versions" / VERSION / "app" / "shared" / "version.py"
        stamped = version_py.exists() and f'APP_VERSION = "{VERSION}"' in version_py.read_text(
            encoding="utf-8")
        return code == 0 and same and stamped and "ManagerCert=embedded" in log, \
            (f"κωδικός {code}, manager-ca.pem {'ίδιο με το δοκιμαστικό' if same else 'ΔΙΑΦΟΡΕΤΙΚΟ/λείπει'}, "
             f"έκδοση στο πακέτο {'σωστή' if stamped else 'ΛΑΘΟΣ'}")

    def s08_param_wins(self):
        early = self.need_install()
        if early:
            return early
        if not self.installed:
            return False, "χωρίς εγκατάσταση (βήμα 7)"
        code, log = self.run_setup(self.setup, "/NOENROLL", "/NOSTART", f"/MANAGERCERT={self.other}")
        installed = self.data / "manager-ca.pem"
        same = installed.exists() and installed.read_bytes() == self.other.read_bytes()
        return code == 0 and same and "ManagerCert=param" in log, \
            f"κωδικός {code}, /MANAGERCERT {'υπερίσχυσε' if same else 'ΔΕΝ υπερίσχυσε'}"

    def s09_uninstall(self):
        early = self.need_install()
        if early:
            return early
        if not self.installed:
            return False, "χωρίς εγκατάσταση (βήμα 7)"
        from tools.install_live_test import wait_for
        uninstaller = self.home / "unins000.exe"
        subprocess.run([str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/PURGE"],
                       capture_output=True, timeout=300)
        gone = bool(wait_for(lambda: not self.home.exists() and run_value_named() is None, 90))
        self.installed = not gone
        return gone, "φάκελος και HKCU\\Run καθαρά" if gone else "έμειναν υπολείμματα"

    def s10_run_director(self):
        """Το run-director ξεκινά τον Director (εδώ μόνο --help, με δοσμένα αρχεία TLS)."""
        script = ["cmd", "/c", str(ROOT / "run-director.cmd")] if WINDOWS else \
            ["sh", str(ROOT / "run-director.sh")]
        process = subprocess.run([*script, "--tls-cert", str(self.cert), "--tls-key", str(self.cert),
                                  "--help"], capture_output=True, timeout=120, encoding="utf-8",
                                 errors="replace", cwd=str(self.base))
        ok = process.returncode == 0 and "--tls-cert" in process.stdout and "--gui" in process.stdout
        return ok, f"κωδικός {process.returncode}" + ("" if ok else ": " + (process.stderr or "")[-300:])

    def cleanup(self) -> None:
        if self.installed:
            uninstaller = self.home / "unins000.exe"
            if uninstaller.exists():
                subprocess.run([str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/PURGE"],
                               capture_output=True, timeout=300)
        if WINDOWS:
            delete_run_value_named()
        shutil.rmtree(self.dist / "release" / VERSION, ignore_errors=True)
        for path in self.dist.glob(f"sch-intercom-client-{VERSION}*"):
            path.unlink(missing_ok=True)

    def run(self) -> int:
        (self.base / "certs").mkdir(parents=True, exist_ok=True)
        make_certificate(self.cert, "sch-build-client-test")
        make_certificate(self.other, "sch-build-client-other")
        make_certificate(self.with_key, "sch-build-client-key", with_key=True)
        steps = [
            ("Χωρίς παραμέτρους: δείχνει τη σύνταξη", self.s01_no_args),
            ("Λάθος έκδοση «1.0»: σταματά", self.s02_bad_version),
            ("Ανάποδη σειρά (έκδοση πρώτα): σταματά", self.s03_swapped),
            ("pem με ιδιωτικό κλειδί: σταματά, δεν μπαίνει ποτέ σε setup.exe", self.s04_private_key),
            (f"build-client <pem> {VERSION}: έλεγχοι πακέτου, αποτύπωμα, setup.exe", self.s05_build),
            ("setup.exe χωρίς manager-ca.pem δίπλα: βρίσκει το ενσωματωμένο", self.s06_embedded_without_install),
            ("Αθόρυβη εγκατάσταση: ενσωματωμένο manager-ca.pem, σωστή έκδοση στο πακέτο", self.s07_install),
            ("Επανεγκατάσταση με /MANAGERCERT=: υπερισχύει", self.s08_param_wins),
            ("Απεγκατάσταση με /PURGE", self.s09_uninstall),
            ("run-director: ξεκινά τον Director από άλλο φάκελο (--help)", self.s10_run_director),
        ]
        try:
            for name, action in steps:
                self.step(name, action)
        finally:
            self.cleanup()
        passed = sum(1 for _, word, _ in self.results if word == "PASS")
        skipped = sum(1 for _, word, _ in self.results if word == "SKIP")
        failed = TOTAL - passed - skipped
        print(f"\nΣΥΝΟΛΟ: {passed}/{TOTAL} PASS, {skipped} SKIP, {failed} FAIL", flush=True)
        return 0 if failed == 0 else 1


def run_value_named() -> str | None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
            return winreg.QueryValueEx(key, RUN_NAME)[0]
    except FileNotFoundError:
        return None


def delete_run_value_named() -> None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run",
                            0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, RUN_NAME)
    except FileNotFoundError:
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Δοκιμή build-client (setup.exe με πιστοποιητικό)")
    parser.add_argument("--keep", action="store_true", help="Κράτα τον προσωρινό φάκελο")
    args = parser.parse_args(argv)
    base = Path(tempfile.mkdtemp(prefix="sch-build-client-test-"))
    try:
        return LiveTest(base, ROOT / "dist").run()
    finally:
        if not args.keep:
            shutil.rmtree(base, ignore_errors=True)
        else:
            print(f"Προσωρινός φάκελος: {base}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
