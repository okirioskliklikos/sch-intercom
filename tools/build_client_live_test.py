"""Αυτόματη δοκιμή του build-release: ένα αρχείο για εγκατάσταση και ενημέρωση.

Στα Windows, με Inno Setup 7 ή 6 και internet. Τρέχει το πραγματικό build-release.cmd με
έκδοση δοκιμής 0.0.99 και ΚΛΕΙΔΙ ΔΟΚΙΜΗΣ (όχι το δικό σας· η αποθηκευμένη κατάσταση του
build-release δεν αλλάζει). Ελέγχει ότι:
  - ο εγκαταστάτης (Inno Setup) δέχεται τα δεδομένα στο τέλος του αρχείου,
  - το αρχείο περιέχει το υπογεγραμμένο πακέτο ενημέρωσης της ίδιας έκδοσης,
  - ο Manager το δέχεται στην «Εισαγωγή» και κρατά μόνο το πακέτο ενημέρωσης.
Η πλήρης εγκατάσταση γίνεται σε προσωρινό φάκελο και μόνο αν δεν υπάρχει πραγματική
εγκατάσταση του Client σε αυτόν τον χρήστη (αλλιώς SKIP). Στο τέλος όλα σβήνονται.

    powershell -ExecutionPolicy Bypass -File tools\\build_client_live_test.ps1

Στο Linux τρέχουν μόνο τα βήματα σύνταξης και run-manager· τα υπόλοιπα είναι SKIP.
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

from tools.build_client import NO_REMEMBER_ENV, output_name  # noqa: E402

TOTAL = 10
WINDOWS = os.name == "nt"
VERSION = "0.0.99"
RUN_NAME = "SchIntercomBuildClientTest"
PASS_ENV = "SCH_BUILD_RELEASE_TEST_PASSPHRASE"
PASSPHRASE = "build-release-test-passphrase"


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


class LiveTest:
    def __init__(self, base: Path, dist: Path):
        self.base = base
        self.dist = dist
        self.cert = base / "certs" / "manager-ca.pem"
        self.sign_key = base / "certs" / "release-test-key.pem"
        self.public = ""
        self.home = base / "app"
        self.data = base / "data"
        self.exe: Path | None = None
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
        """Η πραγματική εντολή: build-release.cmd στα Windows, tools/build_client.py αλλού."""
        if WINDOWS:
            command = ["cmd", "/c", str(ROOT / "build-release.cmd"), *args]
        else:
            command = [sys.executable, str(ROOT / "tools" / "build_client.py"), *args]
        env = dict(os.environ, **{NO_REMEMBER_ENV: "1", PASS_ENV: PASSPHRASE})
        return subprocess.run(command, capture_output=True, timeout=timeout, encoding="utf-8",
                               errors="replace", cwd=str(ROOT), env=env, stdin=subprocess.DEVNULL)

    def test_args(self) -> list[str]:
        return ["--passphrase-env", PASS_ENV,
                "--state-file", str(self.base / "state.json")]

    def rejected(self, *args: str, expect: str):
        process = self.build_client(*args, *self.test_args(), timeout=120)
        text = process.stdout + process.stderr
        ok = process.returncode == 2 and "build-release <κλειδί.pem> [έκδοση]" in text and expect in text
        first = next((line for line in text.splitlines() if line.startswith("ΣΦΑΛΜΑ")), "")
        return ok, f"κωδικός {process.returncode}: {first}"

    def run_setup(self, *args: str) -> tuple[int, str]:
        log = self.base / f"setup-{len(self.results) + 1:02d}.log"
        process = subprocess.run([str(self.exe), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                                  f"/DIR={self.home}", f"/DATADIR={self.data}",
                                  f"/RUNNAME={RUN_NAME}", f"/LOG={log}", *args],
                                 capture_output=True, timeout=600)
        text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
        return process.returncode, text

    def need_exe(self):
        if not WINDOWS:
            return "SKIP", "μόνο Windows"
        if self.exe is None:
            return "FAIL", "δεν φτιάχτηκε το αρχείο Client (βήμα 3)"
        return None

    def need_install(self):
        early = self.need_exe()
        if early:
            return early
        from tools.install_live_test import real_install_present
        if real_install_present() and not self.installed:
            return "SKIP", ("υπάρχει πραγματική εγκατάσταση του Client σε αυτόν τον χρήστη· "
                            "για πλήρη δοκιμή απεγκαταστήστε την πρώτα")
        return None

    # -------------------------------------------------------------- βήματα
    def network_profile(self):
        from shared.windows_network import query
        value = query()
        return not value.get('public'), 'Windows profiles: ' + str(value.get('profiles', []))

    def s01_bad_version(self):
        return self.rejected(str(self.sign_key), "1.0", expect="x.y.z")

    def s02_not_a_key(self):
        return self.rejected(str(self.cert), "1.0.1", expect="δεν είναι ιδιωτικό κλειδί")

    def s03_build(self):
        if not WINDOWS:
            return "SKIP", "το αρχείο Client φτιάχνεται μόνο στα Windows"
        process = self.build_client(str(self.sign_key), VERSION, *self.test_args())
        text = process.stdout + process.stderr
        print(text[-3000:], flush=True)
        exe = self.dist / output_name(VERSION)
        problems = []
        if process.returncode != 0:
            problems.append(f"κωδικός {process.returncode}")
        if "0 FAIL" not in text:
            problems.append("οι έλεγχοι του πακέτου δεν πέρασαν όλοι")
        if not exe.exists():
            problems.append(f"λείπει το {exe.name}")
        for part in (f"sch-intercom-client-{VERSION}-setup.exe", f"sch-intercom-client-{VERSION}.sicu"):
            if not (self.dist / "parts" / part).exists():
                problems.append(f"λείπει το parts/{part}")
        stamped = self.dist / "release" / VERSION / "app" / "shared" / "version.py"
        if not stamped.exists() or f'APP_VERSION = "{VERSION}"' not in stamped.read_text(encoding="utf-8"):
            problems.append("το shared/version.py του πακέτου δεν έχει την έκδοση")
        if problems:
            return False, "; ".join(problems)
        alone = self.base / "alone"
        alone.mkdir()
        self.exe = alone / exe.name
        shutil.copy2(exe, self.exe)
        return True, f"{exe} ({exe.stat().st_size / 1e6:.0f} MB)"

    def s04_contains_package(self):
        early = self.need_exe()
        if early:
            return early
        from shared.package import bundled_package_span, extract_bundled_package, verify_package
        span = bundled_package_span(self.exe)
        if span is None:
            return False, "δεν βρέθηκε πακέτο ενημέρωσης στο τέλος"
        package = self.base / "extracted.sicu"
        extract_bundled_package(self.exe, package)
        manifest = verify_package(package, trusted_keys=[self.public], updater_version=10**6)
        same = package.read_bytes() == (self.dist / "parts" / f"sch-intercom-client-{VERSION}.sicu").read_bytes()
        return manifest["version"] == VERSION and same, \
            f"έκδοση {manifest['version']}, υπογραφή έγκυρη, {span[1] / 1e6:.0f} MB, ίδιο με το parts/"

    def s05_inno_accepts(self):
        early = self.need_exe()
        if early:
            return early
        # Χωρίς αίθουσα: ο εγκαταστάτης ΞΕΚΙΝΑ (άρα δέχεται τα δεδομένα στο τέλος), φτάνει στον δικό
        # μας κώδικα και σταματά πριν αντιγράψει οτιδήποτε. Στο αθόρυβο σταματά ήδη στη σελίδα
        # στο PrepareToInstall (μήνυμα «Συμπληρώστε αίθουσα…» στο log), πριν από την αντιγραφή.
        # Ο κωδικός εξόδου δεν ελέγχεται ακριβώς (με Inno Setup 7 βγήκε 1 στη δοκιμή της 2/12/2026).
        code, log = self.run_setup()
        tail = [line.strip() for line in log.splitlines()
                if any(word in line for word in ("PrepareToInstall", "Συμπληρώστε",
                                                 "exit code", "Exit code", "Aborted", "Deinitializ"))]
        if tail:
            print("   log: " + "\n   log: ".join(tail[-8:]), flush=True)
        reached = "Συμπληρώστε αίθουσα" in log
        ok = code != 0 and reached and not self.home.exists()
        detail = f"κωδικός {code}" if log else f"κωδικός {code}, χωρίς log (ο εγκαταστάτης δεν ξεκίνησε;)"
        if log and not reached:
            detail += ", δεν έφτασε στον έλεγχο αίθουσας"
        elif reached:
            detail += ", σταμάτησε στον έλεγχο αίθουσας χωρίς να αντιγράψει αρχεία"
        if self.home.exists():
            detail += ", αντέγραψε αρχεία ενώ δεν έπρεπε"
        return ok, detail

    def s06_install(self):
        early = self.need_install()
        if early:
            return early
        code, log = self.run_setup("/NOENROLL", "/NOSTART", "/MANAGERHOST=127.0.0.1",
                                   f"/MANAGERCERT={self.cert}")
        self.installed = (self.home / "unins000.exe").exists()
        version_file = self.home / "versions" / VERSION / "VERSION"
        version_py = self.home / "versions" / VERSION / "app" / "shared" / "version.py"
        stamped = version_py.exists() and f'APP_VERSION = "{VERSION}"' in version_py.read_text(encoding="utf-8")
        cert = self.data / "manager-ca.pem"
        same_cert = cert.exists() and cert.read_bytes() == self.cert.read_bytes()
        ok = code == 0 and version_file.exists() and stamped and same_cert
        return ok, (f"κωδικός {code}, έκδοση στο πακέτο {'σωστή' if stamped else 'ΛΑΘΟΣ'}, "
                    f"manager-ca.pem {'σωστό' if same_cert else 'ΛΑΘΟΣ'}")

    def s07_manager_import(self):
        early = self.need_exe()
        if early:
            return early
        from director.updates import UpdateStore
        store = UpdateStore(self.base / "manager-updates", trusted_keys=[self.public])
        info = store.inspect_package(self.exe)
        if info.get("error"):
            return False, f"προεπισκόπηση: {info['error']}"
        entry = store.import_package(self.exe)
        stored = list((self.base / "manager-updates").glob("*"))
        names = sorted(path.name for path in stored if not path.name.endswith(".json"))
        ok = (entry["version"] == VERSION and names == [f"sch-intercom-client-{VERSION}.sicu"]
              and entry["size"] < self.exe.stat().st_size)
        return ok, f"έκδοση {entry['version']}, αποθηκεύτηκαν: {', '.join(names)} ({entry['size'] / 1e6:.0f} MB)"

    def s08_uninstall(self):
        early = self.need_install()
        if early:
            return early
        if not self.installed:
            return False, "χωρίς εγκατάσταση (βήμα 6)"
        from tools.install_live_test import wait_for
        subprocess.run([str(self.home / "unins000.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES",
                        "/NORESTART", "/PURGE"], capture_output=True, timeout=300)
        gone = bool(wait_for(lambda: not self.home.exists() and run_value_named() is None, 90))
        self.installed = not gone
        return gone, "φάκελος και HKCU\\Run καθαρά" if gone else "έμειναν υπολείμματα"

    def s09_run_manager(self):
        """Το run-manager ξεκινά τον Manager (εδώ μόνο --help, με δοσμένα αρχεία TLS)."""
        script = ["cmd", "/c", str(ROOT / "run-manager.cmd")] if WINDOWS else \
            ["sh", str(ROOT / "run-manager.sh")]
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
        for folder in (self.dist, self.dist / "parts"):
            for path in folder.glob(f"sch-intercom-client-{VERSION}*"):
                path.unlink(missing_ok=True)

    def run(self) -> int:
        from shared.package import generate_key, public_hex, save_private_key
        (self.base / "certs").mkdir(parents=True, exist_ok=True)
        make_certificate(self.cert, "sch-build-release-test")
        key = generate_key()
        save_private_key(key, self.sign_key, PASSPHRASE)
        self.public = public_hex(key)
        steps = [
            ("Λάθος έκδοση «1.0»: σταματά και δείχνει τη σύνταξη", self.s01_bad_version),
            ("Πιστοποιητικό αντί για κλειδί: σταματά", self.s02_not_a_key),
            (f"build-release {VERSION}: έλεγχοι πακέτου, υπογραφή, ένα αρχείο .exe", self.s03_build),
            ("Το .exe περιέχει το υπογεγραμμένο πακέτο ενημέρωσης της ίδιας έκδοσης", self.s04_contains_package),
            ("Ο εγκαταστάτης ξεκινά από το ενιαίο .exe (Inno Setup δέχεται τα δεδομένα στο τέλος)",
             self.s05_inno_accepts),
            ("Αθόρυβη εγκατάσταση από το ενιαίο .exe", self.s06_install),
            ("Προφίλ δικτύου μετά την εγκατάσταση", self.network_profile),
            ("Manager: «Εισαγωγή» του .exe κρατά μόνο το πακέτο ενημέρωσης", self.s07_manager_import),
            ("Απεγκατάσταση με /PURGE", self.s08_uninstall),
            ("run-manager: ξεκινά τον Manager από άλλο φάκελο (--help)", self.s09_run_manager),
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Δοκιμή build-release (ένα αρχείο Client)")
    parser.add_argument("--keep", action="store_true", help="Κράτα τον προσωρινό φάκελο")
    args = parser.parse_args(argv)
    base = Path(tempfile.mkdtemp(prefix="sch-build-release-test-"))
    try:
        return LiveTest(base, ROOT / "dist").run()
    finally:
        if not args.keep:
            shutil.rmtree(base, ignore_errors=True)
        else:
            print(f"Προσωρινός φάκελος: {base}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
