"""Αυτόματη πραγματική δοκιμή 4.2A1/4.2A2 (mTLS, έγκριση, ανάκληση, νέο κλειδί, κωδικός εγκατάστασης) σε δύο υπολογιστές.

Ο Director (Linux) οδηγεί τη δοκιμή και ο Client (Windows) εκτελεί όσα του ζητούνται.
Τρέχουν τα πραγματικά ``director.main`` και ``client.main`` ως διεργασίες, με
προσωρινά κλειδιά/μητρώο σε φάκελο δοκιμής: η κανονική εγκατάσταση δεν αγγίζεται.

ΜΟΝΟ ΓΙΑ ΔΟΚΙΜΕΣ: το κανάλι συντονισμού (TCP 50557, UDP beacon 50558) είναι χωρίς
κρυπτογράφηση και μεταφέρει μόνο δημόσια πιστοποιητικά και εντολές δοκιμής. Δεν είναι
μηχανισμός εγγραφής· η πραγματική εγγραφή με κωδικό εγκατάστασης (TCP 50559) ελέγχεται
στα βήματα 11–17 με νέες, ξεχωριστές συσκευές δοκιμής (αυτόματη έγκριση).

    Linux:    tools/mtls_live_test.sh
    Windows:  powershell -ExecutionPolicy Bypass -File tools\\mtls_live_test.ps1
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.install_code_support import (TEST_CODE, client_id, install,  # noqa: E402
                                        manager_args, wait_approved)

ROOT = Path(__file__).resolve().parents[1]
CONTROL_PORT = 50557
BEACON_PORT = 50558
ROOM = "C2627-Γ1"
OTHER_ROOM = "C2627-Γ2"
# «αποσυνδέθηκε» περιέχει το «συνδέθηκε»: ελέγχουμε το «(αίθουσα) συνδέθηκε».
JOINED = ") συνδέθηκε"
NEW_NAME = "Board1"
RENAMED = "Board 2"
WRONG_CODE = "AAAA-BBBB-CCCC"
NO_EXPIRY = datetime.datetime(9999, 12, 31, 23, 59, 59, tzinfo=datetime.timezone.utc)


def child_env() -> dict:
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    # 5C1: οι δοκιμές τρέχουν τον Client χωρίς tray/παράθυρο (όπως πριν)· η δοκιμή του tray
    # (client_tray_live_test) το αφαιρεί ρητά.
    env["SCH_INTERCOM_NO_TRAY"] = "1"
    return env


class Process:
    """Διεργασία με συλλογή εξόδου, για αναζήτηση μηνυμάτων με timeout."""

    def __init__(self, args: list[str], *, label: str, show: bool = True,
                 env: dict | None = None):
        self.label = label
        self.show = show
        self.lines: list[str] = []
        self.closed = False
        self._cond = threading.Condition()
        self.proc = subprocess.Popen(
            [sys.executable, *args], cwd=ROOT, env=env or child_env(),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace", bufsize=1)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for line in self.proc.stdout:
            line = line.rstrip("\n")
            if self.show:
                print(f"    [{self.label}] {line}", flush=True)
            with self._cond:
                self.lines.append(line)
                self._cond.notify_all()
        with self._cond:
            self.closed = True
            self._cond.notify_all()

    def mark(self) -> int:
        with self._cond:
            return len(self.lines)

    def wait_for(self, *texts: str, since: int = 0, timeout: float = 20.0) -> str | None:
        """Πρώτη γραμμή μετά το since που περιέχει όλα τα texts."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                for line in self.lines[since:]:
                    if all(text in line for text in texts):
                        return line
                remaining = deadline - time.monotonic()
                if remaining <= 0 or self.closed:  # η διεργασία τερμάτισε
                    return None
                self._cond.wait(remaining)

    def seen(self, *texts: str, since: int = 0) -> bool:
        with self._cond:
            return any(all(t in line for t in texts) for line in self.lines[since:])

    def send(self, line: str) -> None:
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()

    def stop(self, *, quit_command: str | None = None) -> None:
        if self.proc.poll() is None and quit_command:
            try:
                self.send(quit_command)
                self.proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)


class Channel:
    """JSON ανά γραμμή πάνω σε TCP."""

    def __init__(self, sock: socket.socket):
        self.sock = sock
        self.file = sock.makefile("rw", encoding="utf-8", newline="\n")

    def send(self, **message) -> None:
        self.file.write(json.dumps(message, ensure_ascii=False) + "\n")
        self.file.flush()

    def receive(self) -> dict:
        line = self.file.readline()
        if not line:
            raise ConnectionError("Το κανάλι δοκιμής έκλεισε")
        return json.loads(line)


# ---------------------------------------------------------------- Director

class DirectorRun:
    def __init__(self, work: Path):
        from director.tls_identity import create_director_identity
        self.work = work
        self.cert = work / "director-tls.crt"
        self.key = work / "director-tls.key"
        self.registry = work / "clients-registry.json"
        self.director_id = work / "director.id"
        create_director_identity(self.cert, self.key)
        self.results: list[tuple[str, bool, str]] = []
        self.channel: Channel | None = None
        self.director: Process | None = None

    def tls(self) -> list[str]:
        return ["--tls-cert", str(self.cert), "--tls-key", str(self.key),
                "--registry-file", str(self.registry)]

    def result(self, name: str, ok: bool, detail: str = "") -> None:
        self.results.append((name, ok, detail))
        text = f"{'PASS' if ok else 'FAIL'}  {name}" + (f" — {detail}" if detail else "")
        print(f"\n=== {text}\n", flush=True)
        if self.channel is not None:
            self.channel.send(cmd="report", text=text)

    def ask_client(self, cmd: str, **args) -> dict:
        self.channel.send(cmd=cmd, **args)
        reply = self.channel.receive()
        if reply.get("error"):
            raise RuntimeError(f"Client: {reply['error']}")
        return reply

    def start_director(self, *extra: str) -> Process:
        from shared.install_code import store_path
        # Γνωστός κωδικός μόνο την πρώτη φορά· μετά μένει όποιος ισχύει (βήματα 13, 17).
        code = [] if store_path(self.registry).exists() else manager_args()
        self.director = Process(["-m", "director.main", *self.tls(), *code,
                                 "--director-id-file", str(self.director_id), *extra],
                                label="Manager")
        if self.director.wait_for("Manager ακούει", timeout=15) is None:
            raise RuntimeError("Ο Manager δεν ξεκίνησε (θύρα 50555 κατειλημμένη;)")
        return self.director

    def stop_director(self) -> None:
        if self.director is not None:
            self.director.stop(quit_command="quit")
            self.director = None

    def cli(self, *args: str) -> tuple[int, str]:
        done = subprocess.run([sys.executable, "-m", "director.main", *self.tls(), *args],
                              cwd=ROOT, env=child_env(), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60)
        output = (done.stdout + done.stderr).strip()
        for line in output.splitlines():
            print(f"    [CLI] {line}", flush=True)
        return done.returncode, output

    def wait_client(self) -> None:
        from shared.discovery import announce
        stop = threading.Event()
        threading.Thread(target=announce, args=(stop, str(uuid.uuid4()), CONTROL_PORT),
                         kwargs={"udp_port": BEACON_PORT, "interval": 1.0},
                         daemon=True).start()
        with socket.socket() as server:
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            server.bind(("0.0.0.0", CONTROL_PORT))
            server.listen(1)
            print("Αναμονή για τον Client δοκιμής. Στα Windows τρέξτε:\n"
                  "    powershell -ExecutionPolicy Bypass -File tools\\mtls_live_test.ps1\n"
                  f"(Αν δεν βρεθεί αυτόματα: ... -DirectorHost <IP αυτού του υπολογιστή>.\n"
                  f" Χρειάζονται ανοιχτές οι θύρες TCP 50555, 50559, {CONTROL_PORT} και UDP 50556, {BEACON_PORT}.)",
                  flush=True)
            connection, address = server.accept()
        stop.set()
        print(f"Ο Client δοκιμής συνδέθηκε από {address[0]}", flush=True)
        self.channel = Channel(connection)
        self.channel.send(cmd="hello", director_cert=self.cert.read_text(encoding="ascii"))
        self.channel.receive()

    def run(self) -> int:
        from cryptography import x509
        from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
        from shared.client_registry import public_key_fingerprint

        self.wait_client()
        try:
            # 1. Δημιουργία κλειδιού Client
            reply = self.ask_client("start_client", room=ROOM, new_key=False)
            client_id, old_pem = reply["client_id"], reply["cert_pem"].encode("ascii")
            old_file = self.work / "client-old.pem"
            old_file.write_bytes(old_pem)
            cert = x509.load_pem_x509_certificate(old_pem)
            cn = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value
            eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
            self.result("1. Κλειδί Client (CN=UUID, χωρίς λήξη, clientAuth)",
                        cn == client_id and cert.not_valid_after_utc == NO_EXPIRY
                        and ExtendedKeyUsageOID.CLIENT_AUTH in eku,
                        f"UUID {client_id}")

            # 2. Μη εγκεκριμένος Client απορρίπτεται στο TLS
            director = self.start_director()
            mark = director.mark()
            rejected = director.wait_for("CERTIFICATE_VERIFY_FAILED", since=mark, timeout=30)
            self.result("2. Μη εγκεκριμένος Client απορρίπτεται",
                        rejected is not None and not director.seen(JOINED, since=mark))
            self.stop_director()

            # 3. Έγκριση από το CLI
            code, output = self.cli("--approve-client-cert", str(old_file), "--approve-room", ROOM)
            self.result("3. Έγκριση Client από το CLI",
                        code == 0 and f"Εγκρίθηκε Client {client_id} (v2)" in output)

            # 4. Σύνδεση εγκεκριμένου Client
            director = self.start_director()
            joined = director.wait_for(client_id, JOINED, timeout=40)
            mark = director.mark()
            director.send("status")
            online = director.wait_for(client_id, "Online", since=mark, timeout=5)
            self.result("4. Ο εγκεκριμένος Client συνδέεται (status: Online)",
                        joined is not None and online is not None)

            # 5. Ήχος (ερώτηση στον χρήστη στα Windows)
            director.send("all")
            print("\n>>> Μιλήστε στο μικρόφωνο του Manager. Η απάντηση δίνεται στα Windows.\n",
                  flush=True)
            heard = self.ask_client("ask", text="Μιλήστε στο μικρόφωνο του Manager. "
                                    "Ακούγεται η φωνή από τα ηχεία των Windows;")["yes"]
            self.result("5. Ήχος Manager → Client", heard)

            # 6. Ανάκληση εν λειτουργία
            mark = director.mark()
            director.send(f"revoke {client_id}")
            revoked = director.wait_for(f"Ανακλήθηκε ο Client {client_id}", since=mark, timeout=5)
            dropped = director.wait_for(client_id, "αποσυνδέθηκε", since=mark, timeout=5)
            retry = director.wait_for("CERTIFICATE_VERIFY_FAILED", since=mark, timeout=30)
            mark2 = director.mark()
            director.send("status")
            time.sleep(1)
            still = director.seen(client_id, "Online", since=mark2)
            self.result("6. Ανάκληση: άμεση αποσύνδεση και απόρριψη νέας σύνδεσης",
                        bool(revoked and dropped and retry) and not still
                        and not director.seen(client_id, JOINED, since=mark))
            self.stop_director()
            self.ask_client("stop_client")

            # 7. Νέο κλειδί για τον ίδιο UUID
            reply = self.ask_client("start_client", room=ROOM, new_key=True)
            new_pem = reply["cert_pem"].encode("ascii")
            new_file = self.work / "client-new.pem"
            new_file.write_bytes(new_pem)
            self.result("7. --new-client-key: ίδιο UUID, νέο κλειδί",
                        reply["client_id"] == client_id and reply["new_key_message"]
                        and public_key_fingerprint(new_pem) != public_key_fingerprint(old_pem))

            # 8. Το παλιό κλειδί απορρίπτεται, το νέο εγκρίνεται
            code_old, out_old = self.cli("--approve-client-cert", str(old_file),
                                         "--approve-room", ROOM)
            code_new, out_new = self.cli("--approve-client-cert", str(new_file),
                                         "--approve-room", ROOM)
            _, listing = self.cli("--list-clients")
            rows = [line for line in listing.splitlines() if client_id in line]
            self.result("8. Παλιό κλειδί απορρίπτεται, νέο εγκρίνεται (v4)",
                        code_old == 2 and "Key already used" in out_old
                        and code_new == 0 and "(v4)" in out_new
                        and len(rows) == 1 and rows[0].endswith("approved"))

            # 9. Σύνδεση με το νέο κλειδί
            director = self.start_director()
            joined = director.wait_for(client_id, JOINED, timeout=40)
            self.result("9. Σύνδεση με το νέο κλειδί", joined is not None)

            # 10. Από v6 η αίθουσα είναι στοιχείο Manager, όχι αυθεντικοποίηση.
            self.ask_client("stop_client")
            mark = director.mark()
            self.ask_client("start_client", room=OTHER_ROOM, new_key=False)
            reason = director.wait_for(client_id, f"δηλώνει {OTHER_ROOM}", since=mark,
                                       timeout=40)
            joined = director.wait_for(client_id, f"({ROOM}) συνδέθηκε",
                                       since=mark, timeout=10)
            self.result("10. Διαφορετική δήλωση αίθουσας: υπερισχύει ο Manager",
                        reason is not None and joined is not None)
            self.ask_client("stop_client")

            # 11. Λάθος κωδικός εγκατάστασης: ο Client τερματίζει με 3, καμία εγγραφή.
            # Η θύρα εγγραφής είναι ανοιχτή από την εκκίνηση (χωρίς enroll on).
            opened = director.wait_for("[Εγγραφή] Ενεργή TLS θύρα", timeout=10)
            mark = director.mark()
            reply = self.ask_client("install", profile="board", room=ROOM, name=NEW_NAME,
                                    code=WRONG_CODE)
            # Ο Manager αποδεικνύει πρώτος ότι ξέρει τον κωδικό· με λάθος κωδικό ο Client
            # κλείνει χωρίς να στείλει τίποτα, οπότε ο Manager βλέπει μόνο απόρριψη.
            refused = director.wait_for("[Εγγραφή] Απόρριψη", since=mark, timeout=10)
            _, listing = self.cli("--list-clients")
            self.result("11. Λάθος κωδικός εγκατάστασης: απόρριψη, καμία εγγραφή",
                        opened is not None and reply["rc"] == 3 and reply["wrong"]
                        and refused is not None and reply["client_id"] not in listing,
                        f"rc {reply['rc']}")

            # 12. Σωστός κωδικός: αυτόματη έγκριση, ο Client κλείνει αμέσως,
            # ο Manager δεν γράφει ποτέ τον κωδικό στην έξοδο.
            mark = director.mark()
            reply = self.ask_client("install", profile="board", room=ROOM, name=NEW_NAME,
                                    code=TEST_CODE)
            board_id = reply["client_id"]
            line = wait_approved(director, ROOM, NEW_NAME, since=mark)
            _, listing = self.cli("--list-clients")
            rows = [row for row in listing.splitlines() if board_id in row]
            self.result("12. Σωστός κωδικός: αυτόματη έγκριση, ο Client κλείνει αμέσως",
                        reply["rc"] == 0 and reply["seconds"] < 15 and line is not None
                        and "(κωδικός εγκατάστασης)" in line
                        and len(rows) == 1 and rows[0].endswith("approved")
                        and not director.seen(TEST_CODE),
                        f"Client έκλεισε σε {reply['seconds']:.1f}s")

            # 13. Νέος κωδικός από την κονσόλα, επανεκκίνηση Manager: ο παλιός
            # απορρίπτεται, ο νέος εγκρίνει (και ο μετρητής χρήσεων μετρά).
            mark = director.mark()
            director.send("install-code")
            usage = director.wait_for("Κωδικός εγκατάστασης:", "χρήσεις: 1", NEW_NAME,
                                      since=mark, timeout=10)
            mark = director.mark()
            director.send("install-code new confirm")
            shown = director.wait_for("Κωδικός εγκατάστασης:", since=mark, timeout=10)
            new_code = shown.split("Κωδικός εγκατάστασης:")[1].split("|")[0].strip() \
                if shown else ""
            self.stop_director()
            director = self.start_director()
            old = self.ask_client("install", profile="late1", room=ROOM, name="Late1",
                                  code=TEST_CODE)
            mark = director.mark()
            fresh = self.ask_client("install", profile="late1", room=ROOM, name="Late1",
                                    code=new_code)
            line = wait_approved(director, ROOM, "Late1", since=mark)
            self.result("13. Νέος κωδικός: ο παλιός απορρίπτεται, ο νέος εγκρίνει "
                        "(και μετά από επανεκκίνηση)",
                        usage is not None and new_code not in ("", TEST_CODE)
                        and old["rc"] == 3 and fresh["rc"] == 0 and line is not None,
                        f"παλιός rc {old['rc']}, νέος rc {fresh['rc']}")

            # 14. Η νέα συσκευή συνδέεται μόνη της
            mark = director.mark()
            self.ask_client("start_client", room=ROOM, new_key=False, profile="board")
            joined = director.wait_for(board_id, f"({ROOM}) συνδέθηκε", since=mark, timeout=40)
            self.result("14. Η εγκεκριμένη συσκευή συνδέεται", joined is not None)

            # 15. Αλλαγή αίθουσας από τον Manager, χωρίς νέο κλειδί
            mark = director.mark()
            director.send(f"set-room {board_id} {OTHER_ROOM}")
            changed = director.wait_for(f"Ενημερώθηκε αίθουσα: {OTHER_ROOM}", since=mark,
                                        timeout=10)
            director.send("status")
            online = director.wait_for(board_id, OTHER_ROOM, "Online", since=mark, timeout=5)
            hints = self.ask_client("read_hints", profile="board", room=OTHER_ROOM)["hints"]
            self.result("15. set-room: νέα αίθουσα στον Manager και στον Client",
                        changed is not None and online is not None
                        and hints.get("room") == OTHER_ROOM, f"hints {hints}")

            # 16. Αλλαγή ονόματος από τον Manager
            mark = director.mark()
            director.send(f"set-name {board_id} {RENAMED}")
            changed = director.wait_for(f"Ενημερώθηκε όνομα: {RENAMED}", since=mark, timeout=10)
            hints = self.ask_client("read_hints", profile="board", name=RENAMED)["hints"]
            self.result("16. set-name: νέο όνομα στον Manager και στον Client",
                        changed is not None and hints.get("name") == RENAMED,
                        f"hints {hints}")

            # 17. Ανάκληση με νέο κωδικό: αποσυνδέεται μόνο αυτός ο υπολογιστής και
            # ο κωδικός του βήματος 13 παύει να ισχύει.
            mark = director.mark()
            director.send(f"revoke {board_id} new-code")
            shown = director.wait_for("Νέος κωδικός εγκατάστασης:", since=mark, timeout=10)
            revoked_code = shown.split(":", 1)[1].strip() if shown else ""
            left = director.wait_for(board_id, "αποσυνδέθηκε", since=mark, timeout=10)
            self.ask_client("stop_client")
            old = self.ask_client("install", profile="late2", room=ROOM, name="Late2",
                                  code=new_code)
            mark = director.mark()
            fresh = self.ask_client("install", profile="late2", room=ROOM, name="Late2",
                                    code=revoked_code)
            line = wait_approved(director, ROOM, "Late2", since=mark)
            _, listing = self.cli("--list-clients")
            rows = [row for row in listing.splitlines() if board_id in row]
            self.result("17. Ανάκληση με νέο κωδικό: αποσύνδεση, ο προηγούμενος κωδικός "
                        "παύει, ο νέος εγκρίνει",
                        shown is not None and revoked_code not in ("", new_code)
                        and left is not None and old["rc"] == 3 and fresh["rc"] == 0
                        and line is not None and len(rows) == 1
                        and rows[0].endswith("revoked"),
                        f"προηγούμενος rc {old['rc']}, νέος rc {fresh['rc']}")
        except Exception as exc:  # η δοκιμή αναφέρει, δεν κρύβει
            self.result("Απρόσμενο σφάλμα δοκιμής", False, f"{type(exc).__name__}: {exc}")
        finally:
            self.stop_director()
        passed = sum(ok for _, ok, _ in self.results)
        summary = f"ΣΥΝΟΛΟ: {passed}/{len(self.results)} PASS"
        print("\n" + "\n".join(f"{'PASS' if ok else 'FAIL'}  {name}"
                               for name, ok, _ in self.results), flush=True)
        print(summary, flush=True)
        try:
            self.channel.send(cmd="done", text=summary)
        except OSError:
            pass
        return 0 if passed == len(self.results) else 1


# ---------------------------------------------------------------- Client

class ClientRun:
    def __init__(self, work: Path, director_host: str | None):
        self.work = work
        self.director_host = director_host
        self.cert = work / "director-tls.crt"
        self.client: Process | None = None

    def paths(self, profile: str) -> list[str]:
        """Κάθε «συσκευή» δοκιμής έχει δικά της UUID, κλειδί και hints."""
        suffix = "" if profile == "main" else f"-{profile}"
        return ["--tls-ca", str(self.cert),
                "--identity-file", str(self.work / f"client-identity{suffix}.json"),
                "--client-credentials-dir", str(self.work / f"credentials{suffix}"),
                "--client-hints-file", str(self.hints_file(profile)),
                "--registry-seen-file", str(self.work / f"registry-seen{suffix}.json")]

    def hints_file(self, profile: str) -> Path:
        suffix = "" if profile == "main" else f"-{profile}"
        return self.work / f"client-hints{suffix}.json"

    def host_args(self) -> list[str]:
        return ["--host", self.director_host] if self.director_host else []

    def connect(self) -> Channel:
        host = self.director_host
        while host is None:
            from shared.discovery import discover
            print("Αναζήτηση του Manager δοκιμής στο LAN...", flush=True)
            found = discover(udp_port=BEACON_PORT, timeout=3.0)
            if found is not None:
                host = found[0]
        print(f"Σύνδεση στον Manager δοκιμής {host}:{CONTROL_PORT}", flush=True)
        return Channel(socket.create_connection((host, CONTROL_PORT), timeout=None))

    def start_client(self, room: str, new_key: bool, profile: str = "main") -> dict:
        self.stop_client()
        args = ["-m", "client.main", *self.paths(profile), "--room", room, *self.host_args()]
        if new_key:
            args.append("--new-client-key")
        self.client = Process(args, label="Client")
        line = self.client.wait_for("Client ID:", timeout=30)
        if line is None:
            raise RuntimeError("Ο Client δεν ξεκίνησε")
        client_id = line.split("Client ID:")[1].split("|")[0].strip()
        credentials = Path(self.paths(profile)[5])
        return {"client_id": client_id,
                "cert_pem": (credentials / "client-cert.pem").read_text(encoding="ascii"),
                "new_key_message": self.client.seen("Δημιουργήθηκε νέο κλειδί")}

    def install(self, profile: str, room: str, name: str, code: str) -> dict:
        """``client.main --install-code``: εγγραφή και αυτόματη έγκριση, μετά τερματισμός."""
        started = time.monotonic()
        folder = self.work / f"ca-{profile}"
        folder.mkdir(exist_ok=True)
        rc, process = install(Process, [*self.paths(profile), *self.host_args()], folder,
                              room=room, name=name, code=code, timeout=30)
        return {"client_id": client_id(Path(self.paths(profile)[3])), "rc": rc,
                "seconds": time.monotonic() - started,
                "wrong": process.seen("Ο κωδικός δεν έγινε δεκτός")}

    def read_hints(self, profile: str, **expected) -> dict:
        """Τα hints γράφονται όταν φτάσουν οι ρυθμίσεις· περιμένουμε λίγο."""
        from shared.client_hints import load_hints
        deadline = time.monotonic() + 10
        while True:
            hints = load_hints(self.hints_file(profile))
            if all(hints.get(key) == value for key, value in expected.items()):
                return hints
            if time.monotonic() > deadline:
                return hints
            time.sleep(0.2)

    def stop_client(self) -> None:
        if self.client is not None:
            self.client.stop()
            self.client = None

    def run(self) -> int:
        channel = self.connect()
        summary = "Η δοκιμή διακόπηκε"
        try:
            while True:
                message = channel.receive()
                cmd = message["cmd"]
                try:
                    if cmd == "hello":
                        self.cert.write_text(message["director_cert"], encoding="ascii")
                        channel.send(ok=True)
                    elif cmd == "start_client":
                        channel.send(**self.start_client(message["room"], message["new_key"],
                                                         message.get("profile", "main")))
                    elif cmd == "install":
                        channel.send(**self.install(message["profile"], message["room"],
                                                    message["name"], message["code"]))
                    elif cmd == "read_hints":
                        args = {k: v for k, v in message.items() if k != "cmd"}
                        channel.send(hints=self.read_hints(**args))
                    elif cmd == "stop_client":
                        self.stop_client()
                        channel.send(ok=True)
                    elif cmd == "ask":
                        answer = input(f"\n>>> {message['text']} [y/n]: ").strip().lower()
                        channel.send(yes=answer in ("y", "yes", "ν", "ναι"))
                    elif cmd == "report":
                        print(f"\n=== {message['text']}\n", flush=True)
                    elif cmd == "done":
                        summary = message["text"]
                        break
                except Exception as exc:
                    channel.send(error=f"{type(exc).__name__}: {exc}")
        finally:
            self.stop_client()
        print(summary, flush=True)
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("role", choices=("director", "client"))
    parser.add_argument("--director-host", default=None,
                        help="IP του Manager, αν δεν βρεθεί αυτόματα (μόνο client)")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="sch-4.2a-test-") as directory:
        work = Path(directory)
        print(f"Φάκελος δοκιμής (διαγράφεται στο τέλος): {work}", flush=True)
        if args.role == "director":
            return DirectorRun(work).run()
        return ClientRun(work, args.director_host).run()


if __name__ == "__main__":
    sys.exit(main())
