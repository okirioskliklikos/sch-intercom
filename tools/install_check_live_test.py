"""Δ: πραγματική δοκιμή του ελέγχου του εγκαταστάτη (installer/install-check.ps1).

Ο εγκαταστάτης ελέγχει τον Manager (βήμα 1) και τον κωδικό εγκατάστασης (βήμα 2) με
PowerShell, πριν υπάρξει Python. Εδώ το ίδιο script τρέχει απέναντι σε πραγματικό
``director.main`` (loopback, θύρες 516xx, προσωρινός φάκελος) και σε ψεύτικο Manager
που δεν ξέρει τον κωδικό. Δεν χρειάζεται Inno Setup και δεν αγγίζει εγκατάσταση.

    Windows:  powershell -ExecutionPolicy Bypass -File tools\\install_check_live_test.ps1
    Linux:    tools/install_check_live_test.sh   (χρειάζεται pwsh· αλλιώς SKIP)
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.install_code_support import TEST_CODE  # noqa: E402
from tools.manager_role_live_test import TestMachine  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "installer" / "install-check.ps1"
TOTAL = 12
PORT, DISCOVERY, ENROLL, WATCH, EXTRA = 51655, 51656, 51659, 51658, 51668
FAKE_PORT = 51669
CLOSED_PORT = 51699


def powershell() -> str | None:
    if os.name == "nt":
        system = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        path = system / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        return str(path) if path.exists() else shutil.which("powershell")
    return shutil.which("pwsh")


class FakeManager:
    """TLS με άλλο πιστοποιητικό· απαντά σαν Manager αλλά δεν ξέρει τον κωδικό.

    Καταγράφει αν ο εγκαταστάτης έστειλε δική του απόδειξη (δεν πρέπει)."""

    def __init__(self, folder: Path):
        from director.tls_identity import create_director_identity
        from shared.transport_security import server_context
        cert, key = folder / "fake.crt", folder / "fake.key"
        create_director_identity(cert, key)
        self.context = server_context(cert, key)
        self.listener = socket.create_server(("127.0.0.1", FAKE_PORT))
        self.listener.settimeout(0.2)
        self.stop = threading.Event()
        self.hello: dict | None = None
        self.second: dict | None = None
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self) -> None:
        import base64
        import secrets
        from shared.enrollment import read_message, send_message
        while not self.stop.is_set():
            try:
                raw, _ = self.listener.accept()
            except (socket.timeout, OSError):
                continue
            try:
                with self.context.wrap_socket(raw, server_side=True) as stream:
                    stream.settimeout(5)
                    self.hello = read_message(stream)
                    send_message(stream, {
                        "type": "manager", "salt": base64.b64encode(secrets.token_bytes(16)).decode(),
                        "iterations": 10_000,
                        "manager_nonce": base64.b64encode(secrets.token_bytes(32)).decode(),
                        "proof": base64.b64encode(secrets.token_bytes(32)).decode()})
                    try:
                        self.second = read_message(stream)
                    except (EOFError, OSError, ValueError):
                        pass
            except (OSError, ssl.SSLError, ValueError, EOFError):
                pass

    def close(self) -> None:
        self.stop.set()
        self.listener.close()


class LiveTest:
    def __init__(self, root: Path):
        self.root = root
        self.m = TestMachine(root, "manager", PORT, DISCOVERY, ENROLL, WATCH, EXTRA)
        self.shell = powershell()
        self.fake: FakeManager | None = None
        self.results: list[tuple[str, str, str]] = []
        self.new_code = ""

    def check(self, action: str, *, host: str = "", code: str = "", port: int = ENROLL,
              ) -> tuple[int, dict]:
        out = self.root / "check.txt"
        out.unlink(missing_ok=True)
        args = [self.shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-File", str(SCRIPT), "-Action", action, "-Out", str(out),
                "-Port", str(port), "-DiscoveryPort", str(DISCOVERY)]
        if host:
            args += ["-ManagerHost", host]
        if code:
            args += ["-Code", code]
        started = time.monotonic()
        done = subprocess.run(args, capture_output=True, text=True, timeout=120)
        values = {}
        if out.exists():
            for line in out.read_text(encoding="ascii").splitlines():
                key, _, value = line.partition("=")
                values[key] = value
        values["seconds"] = f"{time.monotonic() - started:.1f}"
        print(f"    [install-check {action}] κωδικός {done.returncode} {values}", flush=True)
        if done.stderr.strip():
            print("    [install-check stderr] " + done.stderr.strip()[:400], flush=True)
        return done.returncode, values

    def cert_fp(self) -> str:
        der = ssl.PEM_cert_to_DER_cert(self.m.cert.read_text(encoding="ascii"))
        return hashlib.sha256(der).hexdigest()

    def registry_clients(self) -> int:
        data = json.loads(self.m.registry.read_text(encoding="utf-8"))
        return len(data["registry"]["clients"])

    def uses(self) -> int:
        from shared.install_code import InstallCodeStore, store_path
        return InstallCodeStore(store_path(self.m.registry)).info()["uses"]

    # ------------------------------------------------------------------ βήματα
    def s01(self):
        ok = self.m.create_identity()
        director = self.m.start()
        opened = director.wait_for("[Εγγραφή] Ενεργή TLS θύρα", timeout=10)
        return ok and opened is not None, "Manager με κωδικό δοκιμής, θύρα εγγραφής ανοιχτή"

    def s02(self):
        code, values = self.check("find", host="127.0.0.1")
        return code == 0 and values.get("status") == "ok" and values.get("host") == "127.0.0.1", \
            f"κωδικός {code}"

    def s03(self):
        code, values = self.check("find")
        return code == 0 and values.get("host") == "127.0.0.1", \
            f"κωδικός {code}, βρέθηκε {values.get('host')} σε {values['seconds']} s"

    def s04(self):
        code, values = self.check("find", host="127.0.0.1", port=CLOSED_PORT)
        return code == 1 and values.get("status") == "noanswer", f"κωδικός {code}"

    def s05(self):
        mark = self.m.director.mark()
        before = self.registry_clients()
        code, values = self.check("check", host="127.0.0.1", code=TEST_CODE)
        logged = self.m.director.wait_for("Σωστός κωδικός εγκατάστασης από 127.0.0.1 (έλεγχος)",
                                          since=mark, timeout=5)
        same_fp = values.get("fingerprint") == self.cert_fp()
        nothing = self.registry_clients() == before and self.uses() == 0
        return (code == 0 and same_fp and logged is not None and nothing,
                f"κωδικός {code}, αποτύπωμα {'ίδιο' if same_fp else 'ΔΙΑΦΟΡΕΤΙΚΟ'}, "
                f"χωρίς εγγραφή {nothing}, {values['seconds']} s")

    def s06(self):
        typed = TEST_CODE.lower().replace("-", " ")
        mark = self.m.director.mark()
        code, _ = self.check("check", host="127.0.0.1", code=typed)
        # Η γραμμή του Manager γράφεται μετά την απάντηση· να μη μετρήσει στο επόμενο βήμα.
        logged = self.m.director.wait_for("Σωστός κωδικός", since=mark, timeout=5)
        return code == 0 and logged is not None, f"«{typed}»: κωδικός {code}"

    def s07(self):
        mark = self.m.director.mark()
        code, values = self.check("check", host="127.0.0.1", code="AAAA-BBBB-CCCC")
        time.sleep(0.5)
        accepted = self.m.director.seen("Σωστός κωδικός", since=mark)
        return code == 2 and values.get("status") == "wrong" and not accepted, f"κωδικός {code}"

    def s08(self):
        mark = self.m.director.mark()
        code, values = self.check("check", host="127.0.0.1", code="ABC-123")
        time.sleep(0.5)
        connected = self.m.director.seen("[Εγγραφή]", since=mark)
        return (code == 2 and values.get("reason") == "format" and not connected,
                f"κωδικός {code}, χωρίς σύνδεση στον Manager {not connected}")

    def s09(self):
        self.fake = FakeManager(self.root)
        code, values = self.check("check", host="127.0.0.1", code=TEST_CODE, port=FAKE_PORT)
        hello = self.fake.hello or {}
        ok = (code == 2 and hello.get("type") == "hello" and hello.get("version") == 3
              and self.fake.second is None)
        return ok, (f"κωδικός {code}, hello {hello.get('type')}/v{hello.get('version')}, "
                    f"απόδειξη προς τον ψεύτικο: {'ΝΑΙ' if self.fake.second else 'όχι'}")

    def s10(self):
        mark = self.m.director.mark()
        self.m.director.send("install-code new confirm")
        line = self.m.director.wait_for("Κωδικός εγκατάστασης:", since=mark, timeout=10)
        self.new_code = line.split("Κωδικός εγκατάστασης:")[1].split("|")[0].strip() if line else ""
        old, _ = self.check("check", host="127.0.0.1", code=TEST_CODE)
        new, _ = self.check("check", host="127.0.0.1", code=self.new_code)
        return old == 2 and new == 0, f"παλιός {old}, νέος {new}"

    def s11(self):
        # Ο έλεγχος δέχεται ό,τι δέχεται και ο Client: εγγραφή με τον ίδιο κωδικό.
        from tools.backup_live_test import Device
        from tools.install_code_support import client_id
        device = Device(self.root, "Board1")
        args = device.args(self.root / "unused.pem")
        for option, value in (("--port", PORT), ("--enrollment-port", ENROLL)):
            args[args.index(option) + 1] = str(value)
        from tools.install_code_support import install
        from tools.mtls_live_test import Process
        rc, _ = install(Process, args, device.dir, room="C2627-Γ1", name="Board1",
                        code=self.new_code)
        approved = self.m.director.wait_for("Εγκρίθηκε αυτόματα", "Board1", timeout=10)
        return rc == 0 and approved is not None and client_id(device.dir / "client.json"), \
            f"client.main --install-code: κωδικός {rc}"

    def s12(self):
        self.m.stop()
        code, values = self.check("find")
        return code == 1 and values.get("status") == "none", \
            f"κωδικός {code} σε {values['seconds']} s"

    def run(self) -> int:
        steps = [
            ("Manager δοκιμής με κωδικό εγκατάστασης", self.s01),
            ("Βήμα 1 με IP: ο Manager απαντά", self.s02),
            ("Βήμα 1 χωρίς IP: αυτόματος εντοπισμός (UDP)", self.s03),
            ("Βήμα 1: IP χωρίς Manager → «Δεν απαντά»", self.s04),
            ("Βήμα 2: σωστός κωδικός, ίδιο αποτύπωμα, καμία εγγραφή", self.s05),
            ("Βήμα 2: πεζά και κενά γίνονται δεκτά", self.s06),
            ("Βήμα 2: λάθος κωδικός → «δεν έγινε δεκτός»", self.s07),
            ("Βήμα 2: λάθος μορφή, χωρίς σύνδεση", self.s08),
            ("Ψεύτικος Manager: λάθος, χωρίς απόδειξη του εγκαταστάτη", self.s09),
            ("Νέος κωδικός στον Manager: ο παλιός απορρίπτεται", self.s10),
            ("Ο ίδιος κωδικός εγγράφει τον Client (αυτόματη έγκριση)", self.s11),
            ("Manager κλειστός: «Δεν βρέθηκε Manager»", self.s12),
        ]
        assert len(steps) == TOTAL
        for index, (title, step) in enumerate(steps, 1):
            if self.shell is None:
                status, detail = "SKIP", "χωρίς PowerShell (Windows ή pwsh)"
            else:
                try:
                    ok, detail = step()
                    status = "PASS" if ok else "FAIL"
                except Exception as exc:   # η δοκιμή αναφέρει, δεν κρύβει
                    status, detail = "FAIL", f"{type(exc).__name__}: {exc}"
            self.results.append((title, status, detail))
            print(f"\n{status} {index:02d}/{TOTAL}: {title}" + (f" — {detail}" if detail else ""),
                  flush=True)
        self.m.stop()
        if self.fake is not None:
            self.fake.close()
        passed = sum(status == "PASS" for _, status, _ in self.results)
        skipped = sum(status == "SKIP" for _, status, _ in self.results)
        print("\n" + "\n".join(f"{status}  {title}" for title, status, _ in self.results))
        print(f"ΣΥΝΟΛΟ: {passed}/{TOTAL} PASS" + (f" · {skipped} SKIP" if skipped else ""),
              flush=True)
        return 0 if passed + skipped == TOTAL else 1


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="sch-install-check-") as folder:
        print(f"Φάκελος δοκιμής (διαγράφεται στο τέλος): {folder}", flush=True)
        return LiveTest(Path(folder)).run()


if __name__ == "__main__":
    sys.exit(main())
