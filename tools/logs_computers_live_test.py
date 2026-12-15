"""Ιστορικό υπολογιστών: πραγματική δοκιμή, 9 βήματα PASS/FAIL, μόνο loopback.

Απόφαση χρήστη 3/12/2026: ό,τι μπαίνει στις «Αιτήσεις» (αυτόματες εγκρίσεις, αιτήσεις
αλλαγής) και οι ανακλήσεις γράφονται και στο Ιστορικό, ανάμεσα στις ανακοινώσεις, χωρίς
κατηγορίες· κλικ → Ασφάλεια → Υπολογιστές. Ένας προσωρινός Manager (χωρίς GUI), ένας Client
με τον κωδικό εγκατάστασης και ``client.main --request-change``. Η σελίδα Ιστορικό ελέγχεται
offscreen πάνω στα ίδια αρχεία. Δεν αγγίζει πραγματική εγκατάσταση.

    python tools/logs_computers_live_test.py [--keep]
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from director import announcement_log as al  # noqa: E402
from tools.client_tray_live_test import ToneMachine  # noqa: E402
from tools.install_code_support import install, wait_approved  # noqa: E402
from tools.manager_role_live_test import PASSWORD, TestDevice  # noqa: E402
from tools.mtls_live_test import ROOT, Process, child_env  # noqa: E402

TOTAL = 9
ROOM, NAME = "C2627-Γ1", "Board1"
ROOM2 = "C2627-Γ2"


class LiveTest:
    def __init__(self, root: Path):
        self.root = root
        self.m = ToneMachine(root, "manager", 51855, 51856, 51859, 51857, 51867)
        self.device = TestDevice(root, NAME).use(self.m)
        self.client: Process | None = None
        self.results: list[tuple[str, bool, str]] = []
        self.backup_file = root / "logs.sicb"

    # -------------------------------------------------------------- βοηθητικά
    def step(self, title, function) -> None:
        try:
            answer = function()
            ok, detail = answer if isinstance(answer, tuple) else (bool(answer), "")
        except Exception as exc:   # η δοκιμή αναφέρει, δεν κρύβει
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        self.results.append((title, ok, detail))
        print(f"\n{'PASS' if ok else 'FAIL'} {len(self.results):02d}/{TOTAL}: {title}"
              + (f" — {detail}" if detail else ""), flush=True)

    @property
    def log_file(self) -> Path:
        return al.log_path(self.m.registry.parent)

    def lines(self) -> list[dict]:
        try:
            text = self.log_file.read_text(encoding="utf-8")
        except OSError:
            return []
        return [json.loads(line) for line in text.splitlines() if line.strip()]

    def pcs(self, event: str | None = None) -> list[dict]:
        latest: dict[str, dict] = {}
        for entry in self.lines():
            if entry.get("kind") == al.KIND_PC and (event is None or entry.get("event") == event):
                latest[entry["id"]] = entry
        return list(latest.values())

    def wait_pcs(self, check, timeout: float = 15.0) -> list[dict]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            found = self.pcs()
            if check(found):
                return found
            time.sleep(0.2)
        print(f"    καταγραφές: {json.dumps(self.pcs(), ensure_ascii=False)[:800]}", flush=True)
        return self.pcs()

    def client_id(self) -> str:
        return json.loads((self.device.dir / "client.json").read_text(
            encoding="utf-8"))["client_id"]

    def start_client(self) -> None:
        env = child_env()
        env["QT_QPA_PLATFORM"] = "offscreen"
        self.client = Process(["-m", "client.main", *self.device.args(self.m.cert)],
                              label=f"Client {NAME}", env=env)
        self.client.wait_for("Client ID:", timeout=30)

    def stop_client(self) -> None:
        if self.client is not None:
            self.client.stop()
            self.client = None

    # -------------------------------------------------------------- βήματα
    def s01(self):
        ok = self.m.create_identity()
        self.m.start()
        return ok, "Manager σε 127.0.0.1:51855 (χωρίς GUI)"

    def s02(self):
        mark = self.m.director.mark()
        rc, _process = install(Process, self.device.args(self.m.cert), self.device.dir,
                               room=ROOM, name=NAME)
        approved = wait_approved(self.m.director, ROOM, NAME, since=mark) is not None
        found = self.wait_pcs(lambda items: any(e["event"] == "approved" for e in items))
        cards = json.loads((self.m.registry.parent / "auto-approvals.json").read_text(
            encoding="utf-8"))["records"]
        entry = next((e for e in found if e["event"] == "approved"), {})
        ok = (rc == 0 and approved and entry.get("via") == "code"
              and entry.get("client_id") == self.client_id()
              and entry.get("ref") == cards[-1]["id"] and entry.get("room") == ROOM)
        return ok, (f"--install-code {rc}, γραμμή «{al.pc_text(entry)[0]}», "
                    f"ίδιο id με την κάρτα {entry.get('ref') == cards[-1]['id']}")

    def s03(self):
        self.start_client()
        done = subprocess.run([sys.executable, "-m", "client.main",
                               *self.device.args(self.m.cert), "--request-change",
                               "--room", ROOM2, "--computer-name", NAME],
                              cwd=ROOT, env=child_env(), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60)
        found = self.wait_pcs(lambda items: any(e["event"] == "change" for e in items),
                              timeout=30)
        change = next((e for e in found if e["event"] == "change"), {})
        ok = (done.returncode == 0 and change.get("state") == "pending"
              and change.get("to_room") == ROOM2 and change.get("ref") == self.client_id())
        return ok, f"κωδικός {done.returncode}, «{al.pc_text(change)[0]}»"

    def s04(self):
        ok = self.m.command(f"deny-change {self.client_id()}", "Απορρίφθηκε")
        found = self.wait_pcs(lambda items: any(e.get("state") == "denied" for e in items))
        changes = [e for e in self.lines() if e.get("event") == "change"]
        ok = ok and len(changes) == 1 and changes[0].get("state") == "denied"
        return ok, (f"μία γραμμή αίτησης στο αρχείο ({len(changes)}), "
                    f"«{al.pc_text(changes[0])[0] if changes else '—'}»")

    def s05(self):
        self.stop_client()
        ok = self.m.command(f"revoke {self.client_id()} new-code", "Νέος κωδικός εγκατάστασης")
        found = self.wait_pcs(lambda items: any(e["event"] == "revoked" for e in items))
        revoked = next((e for e in found if e["event"] == "revoked"), {})
        ok = ok and revoked.get("new_code") is True and revoked.get("name") == NAME
        return ok, f"«{al.pc_text(revoked)[0]}» για {revoked.get('room')} · {revoked.get('name')}"

    def s06(self):
        self.m.stop()
        self.m.start()
        log = al.AnnouncementLog(self.log_file).load()
        events = [e["event"] for e in log.all() if e.get("kind") == al.KIND_PC]
        ok = events == ["approved", "change", "revoked"] and not any(
            e.get("interrupted") for e in log.all())
        return ok, f"μετά την επανεκκίνηση: {events}"

    def s07(self):
        self.m.stop()
        env = child_env()
        env["SCH_LOGS_TEST_PASSWORD"] = PASSWORD
        done = subprocess.run(
            [sys.executable, "-m", "director.backup", *self.m.paths(),
             "--media-dir", str(self.root / "media"), "--passphrase-env",
             "SCH_LOGS_TEST_PASSWORD", "create", "--out", str(self.backup_file)],
            cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=180)
        for line in (done.stdout + done.stderr).strip().splitlines():
            print(f"    [backup] {line}", flush=True)
        from director.backup import inspect
        info = inspect(self.backup_file, PASSWORD)
        count = info.get("logs", info.get("summary", {}).get("logs"))
        return done.returncode == 0 and count == len(self.pcs()), \
            f"backup {done.returncode}, Ιστορικό στο backup: {count}"

    def s08(self):
        from shared.ui.offscreen import use_offscreen
        use_offscreen()
        from director.qt_gui import create_application
        from director.qt_logs import LogsPage
        from shared.room_names import room_title
        self.app = create_application()
        opened: list[tuple[str, str]] = []
        page = LogsPage(al.AnnouncementLog(self.log_file).load(),
                        on_computer=lambda ref, cid: opened.append((ref, cid)))
        rows = [r for r in page.rows if r["kind"] == al.KIND_PC]
        texts = [r["text"] for r in rows]
        page.open_computer(rows[-1])
        expected_first = "Ανακλήθηκε · νέος κωδικός εγκατάστασης"
        ok = (len(rows) == 3 and texts[0] == expected_first
              # Τρέχουσα σχολική χρονιά: «Γ2 · Board1» (σύντομο όνομα αίθουσας, απόφαση 28).
              and texts[1] == f"Αίτηση αλλαγής σε {room_title(ROOM2, NAME)} · απορρίφθηκε"
              and texts[2].startswith("Εγκρίθηκε αυτόματα · κωδικός εγκατάστασης")
              and opened == [(rows[-1]["ref"], self.client_id())]
              and not page.row_widgets[rows[0]["id"]].expandable)
        page.deleteLater()
        return ok, f"γραμμές (νεότερη πρώτη): {texts}"

    def s09(self):
        # Ο Manager με GUI γράφει στο ίδιο αρχείο που διαβάζει η σελίδα (ένα αντικείμενο).
        from director.main import RegistryTrust
        from director.computer_events import ComputerEvents
        from shared.client_registry import SignedClientRegistry
        registry = SignedClientRegistry(self.m.registry, self.m.cert, self.m.key)
        trust = RegistryTrust(registry, self.m.cert, self.m.key)
        log = al.AnnouncementLog(self.log_file).load()
        trust.events = ComputerEvents(log)
        before = log.revision
        trust.events.approved({"id": "x", "via": "clone", "client_id": "c", "room": ROOM,
                               "name": "PC9", "origin_room": ROOM, "origin_name": NAME})
        on_disk = [e for e in self.lines() if e.get("ref") == "x"]
        return log.revision > before and len(on_disk) == 1, \
            f"«{al.pc_text(on_disk[0])[0] if on_disk else '—'}» στον δίσκο αμέσως"

    def run(self) -> int:
        steps = [
            ("Manager δοκιμής", self.s01),
            ("Εγγραφή με κωδικό: γραμμή «Εγκρίθηκε αυτόματα» με το id της κάρτας", self.s02),
            ("Αίτηση αλλαγής από τον Client: γραμμή «εκκρεμεί»", self.s03),
            ("Απόρριψη: η ίδια γραμμή γίνεται «απορρίφθηκε»", self.s04),
            ("Ανάκληση με νέο κωδικό: γραμμή «Ανακλήθηκε · νέος κωδικός»", self.s05),
            ("Επανεκκίνηση Manager: οι γραμμές μένουν", self.s06),
            ("Backup: τα γεγονότα υπολογιστών του Ιστορικού μπαίνουν στο backup", self.s07),
            ("Σελίδα Ιστορικό: μία λίστα, κείμενα, κλικ → Ασφάλεια", self.s08),
            ("Κλώνος: γραμμή στον δίσκο αμέσως", self.s09),
        ]
        assert len(steps) == TOTAL
        try:
            for title, function in steps:
                self.step(title, function)
        finally:
            self.stop_client()
            self.m.stop()
        passed = sum(1 for _, ok, _ in self.results if ok)
        print("\n" + "\n".join(f"{'PASS' if ok else 'FAIL'}  {title}"
                               for title, ok, _ in self.results))
        print(f"\nΣΥΝΟΛΟ: {passed}/{TOTAL} PASS", flush=True)
        return 0 if passed == TOTAL else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keep", action="store_true", help="κράτα τον προσωρινό φάκελο")
    args = parser.parse_args()
    root = Path(tempfile.mkdtemp(prefix="sch-intercom-logs-"))
    print(f"Προσωρινός φάκελος: {root}", flush=True)
    try:
        return LiveTest(root).run()
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main())
