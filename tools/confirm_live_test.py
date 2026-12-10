"""Επιβεβαίωση ακρόασης: πραγματική δοκιμή Manager ↔ Clients, PASS/FAIL ανά βήμα.

Ένας προσωρινός Manager (δοκιμαστικός τόνος) και τρεις Clients σε loopback: Board1 και Board3
στην ίδια αίθουσα, Board2 σε άλλη. Ο Board1 απαντά «Ναι» αυτόματα (κρυφό
``--test-confirm-answer``)· οι άλλοι δεν απαντούν. Η ερώτηση στέλνεται με την εντολή
``confirm`` του Manager (ίδιος κώδικας με το ⋮ «Ζήτα επιβεβαίωση ακρόασης» της Κεντρικής) και
ισχύει εδώ 20 s αντί για 2 λεπτά (κρυφό ``--test-confirm-seconds``). Ελέγχονται: τι έφτασε σε
κάθε Client, το «done» στον δεύτερο υπολογιστή της αίθουσας, το ``confirm status``, το
Ιστορικό κάθε Client, οι Καταγραφές του Manager και η αναμονή όσο γίνεται ανακοίνωση.

    python tools/confirm_live_test.py [--keep]

Η εμφάνιση ελέγχεται οπτικά με::

    python -m tools.client_demo --confirm ask|yes
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from director import announcement_log as al  # noqa: E402
from tools.chime_live_test import START_SECONDS, ChimeDevice, now_us  # noqa: E402
from tools.install_code_support import wait_approved  # noqa: E402
from tools.manager_role_live_test import ROOM  # noqa: E402
from tools.mtls_live_test import JOINED, Process  # noqa: E402
from tools.sounds_live_test import ROOM2, SoundMachine  # noqa: E402
from tools import sounds_live_test  # noqa: E402

UPDATE_PORT = 52460
SECONDS = 20


class ConfirmMachine(SoundMachine):
    def start(self) -> Process:
        from tools.install_code_support import manager_args
        self.director = Process([
            "-m", "director.main", *self.paths(), "--host", "127.0.0.1",
            "--port", str(self.port), "--discovery-port", str(self.discovery),
            "--enrollment-port", str(self.enrollment), "--update-port", str(UPDATE_PORT),
            "--director-id-file", str(self.dir / "director.id"),
            "--watch-port", str(self.watch), "--extra-beacon-port", str(self.extra),
            "--start-check-seconds", "3", "--test-tone", "440",
            "--test-confirm-seconds", str(SECONDS), *manager_args()],
            label=f"Manager {self.dir.name}")
        if self.director.wait_for("[Ενημερώσεις] Ενεργή TLS θύρα", timeout=40) is None:
            raise RuntimeError(f"Δεν εκκίνησε ο {self.dir.name}")
        self.command("none", "")
        return self.director


class ConfirmDevice(ChimeDevice):
    def __init__(self, base: Path, name: str, *, answer: float | None = None):
        super().__init__(base, name)
        self.answer = answer

    def start(self, trust: Path) -> Process:
        self.stop()
        extra = [] if self.answer is None else ["--test-confirm-answer", str(self.answer)]
        self.process = Process(["-m", "client.main", *self.args(trust), "--room", ROOM,
                                "--test-report", str(self.report), *extra],
                               label=f"Client {self.name}")
        self.process.wait_for("Client ID:", timeout=30)
        return self.process

    def confirms(self, since: int = 0) -> list[dict]:
        return [e for e in self.events(since) if e.get("ev") == "confirm"]

    def answers_sent(self, since: int = 0) -> list[dict]:
        return [e for e in self.events(since) if e.get("ev") == "confirm_answer"]

    def history(self) -> list[dict]:
        try:
            lines = (self.dir / "history.jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        return [json.loads(line) for line in lines if line.strip()]

    def confirm_history(self) -> list[str]:
        return [e.get("answer", "") for e in self.history() if e.get("kind") == "confirm"]


class LiveTest:
    def __init__(self, root: Path):
        sounds_live_test.UPDATE_PORT = UPDATE_PORT
        self.root = root
        self.total = 9
        self.m = ConfirmMachine(root, "manager", 52455, 52456, 52459, 52457, 52467)
        self.one = ConfirmDevice(root, "Board1", answer=2.0).use(self.m)
        self.three = ConfirmDevice(root, "Board3").use(self.m)
        self.two = ConfirmDevice(root, "Board2").use(self.m)
        self.devices = (self.one, self.three, self.two)
        self.results: list[tuple[str, bool, str]] = []
        self.joined_mark = 0
        self.first_id = ""
        self.asked_at = 0.0

    def step(self, title, function) -> None:
        try:
            answer = function()
            ok, detail = answer if isinstance(answer, tuple) else (bool(answer), "")
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        self.results.append((title, ok, detail))
        print(f"\n{'PASS' if ok else 'FAIL'} {len(self.results):02d}/{self.total}: {title}"
              + (f" — {detail}" if detail else ""), flush=True)

    def status_line(self) -> str:
        marker = self.m.director.mark()
        self.m.director.send("confirm status")
        line = self.m.director.wait_for("Επιβεβαίωση ακρόασης:", since=marker, timeout=10)
        return line or ""

    def log_entries(self) -> list[dict]:
        return [e for e in al.AnnouncementLog(al.log_path(self.m.dir)).load().all()
                if e.get("kind") == al.KIND_CONFIRM]

    # ------------------------------------------------------------------ βήματα
    def s01(self):
        ok = self.m.create_identity()
        self.m.start()
        return ok, f"Manager 127.0.0.1:52455, διάρκεια ερώτησης {SECONDS} s"

    def s02(self):
        approved = []
        for device in self.devices:
            mark = self.m.director.mark()
            code = device.enroll(self.m.cert)
            approved.append(code == 0 and wait_approved(self.m.director, ROOM, device.name,
                                                        since=mark) is not None)
        moved = self.m.command(f"set-room {self.two.client_id} {ROOM2}", ROOM2)
        self.joined_mark = self.m.director.mark()
        for device in self.devices:
            device.start(self.m.cert)
            if self.m.director.wait_for(device.client_id, JOINED, since=self.joined_mark,
                                        timeout=40) is None:
                raise RuntimeError(f"Ο {device.name} δεν συνδέθηκε")
        return all(approved) and moved, (f"Board1 + Board3 στην {ROOM}, Board2 στην {ROOM2}")

    def s03(self):
        began = now_us()
        if not self.m.command("confirm", "Επιβεβαίωση ακρόασης σε 2 αίθουσες", timeout=10):
            return False, "η εντολή confirm δεν απάντησε όπως αναμενόταν"
        self.asked_at = time.monotonic()
        # Ένας Client που μόλις συνδέθηκε μπορεί να κατεβάζει ακόμη ήχους (Α1): η ερώτηση
        # περιμένει στη σειρά του· έως 8 s.
        deadline = time.monotonic() + 8
        while True:
            asks = {d.name: [e for e in d.confirms(began) if e["op"] == "ask"]
                    for d in self.devices}
            if all(asks.values()) or time.monotonic() > deadline:
                break
            time.sleep(0.25)
        ids = {e["id"] for items in asks.values() for e in items}
        ok = all(len(items) == 1 for items in asks.values()) and len(ids) == 1
        self.first_id = next(iter(ids), "")
        return ok, ("η ερώτηση έφτασε και στους 3 υπολογιστές" if ok else str(asks))

    def s04(self):
        deadline = time.monotonic() + 8        # ο Board1 απαντά 2 s μετά την ερώτηση
        while True:
            sent = self.one.answers_sent()
            done = [e for e in self.three.confirms() if e["op"] == "done"]
            if (sent and done) or time.monotonic() > deadline:
                break
            time.sleep(0.25)
        not_two = [e for e in self.two.confirms() if e["op"] == "done"]
        line = self.status_line()
        ok = (len(sent) == 1 and len(done) == 1 and done[0]["id"] == self.first_id
              and not not_two and "1/2" in line and "ανοιχτό" in line)
        return ok, (f"Board1: Ναι · Board3: έκλεισε (απάντησε άλλος) · «{line.strip()}»"
                    if ok else f"{sent} / {done} / {not_two} / {line!r}")

    def s05(self):
        time.sleep(max(0.0, self.asked_at + SECONDS + 1.5 - time.monotonic()))
        line = self.status_line()
        ok = "1/2" in line and "ολοκληρώθηκε" in line and ROOM2 in line
        return ok, line.strip()

    def s06(self):
        time.sleep(1)
        got = {d.name: d.confirm_history() for d in self.devices}
        ok = got == {"Board1": ["yes"], "Board3": ["other"], "Board2": ["expired"]}
        return ok, (f"Ιστορικό: Ναι / Ναι (άλλος υπολογιστής) / χωρίς απάντηση" if ok
                    else str(got))

    def s07(self):
        entries = self.log_entries()
        entry = entries[-1] if entries else {}
        rows = [r for g in al.groups(entries) for r in g["rows"]]
        ok = (len(entries) == 1 and entry.get("rooms") == sorted([ROOM, ROOM2])
              and list(entry.get("answers", {})) == [ROOM]
              and isinstance(entry.get("end"), float) and rows
              and "1/2" in rows[0]["preview"])
        return ok, (rows[0]["preview"] if ok else str(entry))

    def s08(self):
        self.m.command("confirm clear", "Καθαρίστηκε")
        if not self.m.command("announce", "Ανακοίνωση σε", timeout=15):
            raise RuntimeError("Η εντολή announce δεν απάντησε")
        time.sleep(1)
        began = now_us()
        waiting = self.m.command(f"confirm {ROOM2}", "μετά το τέλος της ανακοίνωσης")
        time.sleep(START_SECONDS + 1)
        during = [e for e in self.two.confirms(began) if e["op"] == "ask"]
        self.m.command("announce stop", "Λήξη ανακοίνωσης")
        time.sleep(6)                           # ήχος λήξης + αποστολή
        after = [e for e in self.two.confirms(began) if e["op"] == "ask"]
        line = self.status_line()
        ok = waiting and not during and len(after) == 1 and "ανοιχτό" in line
        return ok, ("όσο γινόταν η ανακοίνωση περίμενε· στάλθηκε μετά τον ήχο λήξης"
                    if ok else f"{waiting} / {during} / {after} / {line!r}")

    def s09(self):
        clean = all(d.process.seen("Traceback") is False for d in self.devices)
        alive = all(d.process.proc.poll() is None for d in self.devices)
        manager = self.m.director.seen("Traceback") is False
        return clean and alive and manager, "Manager και Clients σε λειτουργία, χωρίς σφάλματα"

    def run(self) -> int:
        steps = [
            ("Manager με δοκιμαστικό τόνο", self.s01),
            ("Τρεις Clients σε δύο αίθουσες, εγκεκριμένοι και συνδεδεμένοι", self.s02),
            ("«confirm»: η ερώτηση φτάνει σε όλους τους υπολογιστές", self.s03),
            ("«Ναι» από Board1: μετρά η αίθουσα, ο Board3 της ίδιας αίθουσας κλείνει",
             self.s04),
            ("Λήξη: 1/2, η αίθουσα χωρίς απάντηση φαίνεται", self.s05),
            ("Ιστορικό κάθε Client", self.s06),
            ("Καταγραφές του Manager", self.s07),
            ("Αίτημα κατά τη διάρκεια ανακοίνωσης: φεύγει μετά το τέλος της", self.s08),
            ("Σταθερότητα", self.s09),
        ]
        try:
            for title, function in steps:
                self.step(title, function)
        finally:
            for device in self.devices:
                device.stop()
            self.m.stop()
        passed = sum(1 for _, ok, _ in self.results if ok)
        print(f"\nΣΥΝΟΛΟ: {passed}/{self.total} PASS", flush=True)
        return 0 if passed == self.total else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keep", action="store_true", help="κράτα τον προσωρινό φάκελο")
    args = parser.parse_args()
    root = Path(tempfile.mkdtemp(prefix="sch-intercom-confirm-"))
    print(f"Προσωρινός φάκελος: {root}", flush=True)
    try:
        return LiveTest(root).run()
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main())
