"""Ζωντανή ανακοίνωση Α4: πραγματική δοκιμή κειμένου και «Καταγραφών», PASS/FAIL ανά βήμα.

Ένας προσωρινός Manager (δοκιμαστικός τόνος αντί για μικρόφωνο) και δύο Clients σε δύο
αίθουσες, όλα σε loopback. Οι ανακοινώσεις γίνονται με την εντολή
``announce [αίθουσα] --with|--end <κείμενο>`` του Manager, που ακολουθεί την ίδια σειρά με το
κουμπί του GUI: κείμενο → ήχος έναρξης → φωνή → ήχος λήξης. Οι Clients γράφουν πότε ήρθε
το κείμενο και πότε έπαιξε κάθε ήχος (κρυφό ``--test-report``)· ελέγχονται επίσης το
ιστορικό κάθε Client και το αρχείο καταγραφών του Manager (logs/announcements.jsonl).

    python tools/text_live_test.py [--keep]

Η εμφάνιση του παραθύρου ανακοίνωσης ελέγχεται οπτικά με::

    python -m tools.client_demo --popup --popup-text with|end|long [--popup-ended]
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
from tools.manager_role_live_test import ROOM  # noqa: E402
from tools.mtls_live_test import JOINED, Process  # noqa: E402
from tools.sounds_live_test import ROOM2, SoundMachine  # noqa: E402
from tools import sounds_live_test  # noqa: E402

UPDATE_PORT = 52360
SHORT = "Λόγω της βροχής το διάλειμμα θα γίνει μέσα στις αίθουσες."
END_TEXT = "Οι μαθητές παραμένουν στις τάξεις τους μέχρι νεωτέρας."


def long_text(chars: int) -> str:
    text = ("Ανακοίνωση με πολύ κείμενο, ελληνικά, αριθμοί 0123 και σύμβολα €. " * 100)
    text = text.replace("  ", " ")[:chars - 1] + "Ω"
    return text


class LiveTest:
    def __init__(self, root: Path):
        sounds_live_test.UPDATE_PORT = UPDATE_PORT
        self.root = root
        self.total = 10
        self.m = SoundMachine(root, "manager", 52355, 52356, 52359, 52357, 52367)
        self.one = ChimeDevice(root, "Board1").use(self.m)
        self.two = ChimeDevice(root, "Board2").use(self.m)
        self.results: list[tuple[str, bool, str]] = []
        self.joined_mark = 0
        self.expected: list[dict] = []          # ό,τι πρέπει να γράψει ο Manager

    # -------------------------------------------------------------- βοηθητικά
    def step(self, title, function) -> None:
        try:
            answer = function()
            ok, detail = answer if isinstance(answer, tuple) else (bool(answer), "")
        except Exception as exc:  # noqa: BLE001
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        self.results.append((title, ok, detail))
        print(f"\n{'PASS' if ok else 'FAIL'} {len(self.results):02d}/{self.total}: {title}"
              + (f" — {detail}" if detail else ""), flush=True)

    def start(self, device: ChimeDevice) -> Process:
        process = device.start(self.m.cert)
        if self.m.director.wait_for(device.client_id, JOINED, since=self.joined_mark,
                                    timeout=40) is None:
            raise RuntimeError(f"Ο {device.name} δεν συνδέθηκε")
        return process

    def approve(self, device: ChimeDevice, code: str, mark: int) -> bool:
        line = self.m.director.wait_for("Νέο αίτημα", f"| {ROOM} | {device.name}", since=mark,
                                        timeout=15)
        if line is None:
            return False
        short = line.split("Νέο αίτημα")[1].split("|")[0].strip()
        return self.m.command(f"approve {short} {code}", "Εγκρίθηκε:")

    def announce(self, rooms: str = "", *, flag: str = "", text: str = "",
                 talk: float = 1.5) -> int:
        """Ολόκληρη ανακοίνωση· επιστρέφει τη στιγμή έναρξης (µs, για τα reports)."""
        began = now_us()
        command = " ".join(part for part in ("announce", rooms, flag, text) if part)
        if not self.m.command(command, "Ανακοίνωση σε", timeout=15):
            raise RuntimeError("Η εντολή announce δεν απάντησε")
        time.sleep(START_SECONDS + talk)
        if not self.m.command("announce stop", "Λήξη ανακοίνωσης"):
            raise RuntimeError("Η εντολή announce stop δεν απάντησε")
        time.sleep(5)               # ήχος λήξης + εγγραφή report/ιστορικού
        return began

    @staticmethod
    def text_events(device: ChimeDevice, since: int) -> list[dict]:
        return [e for e in device.events(since) if e.get("ev") == "text"]

    @staticmethod
    def start_chime(device: ChimeDevice, since: int) -> dict | None:
        return next((e for e in device.events(since)
                     if e.get("ev") == "chime" and e.get("role") == "start"), None)

    @staticmethod
    def history(device: ChimeDevice) -> list[dict]:
        try:
            lines = (device.dir / "history.jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        return [json.loads(line) for line in lines if line.strip()]

    def log_entries(self) -> list[dict]:
        return al.AnnouncementLog(al.log_path(self.m.dir)).load().all()

    # -------------------------------------------------------------- βήματα
    def s01(self):
        ok = self.m.create_identity()
        self.m.start()
        return ok, "Manager 127.0.0.1:52355 με δοκιμαστικό τόνο"

    def s02(self):
        approved = []
        for device in (self.one, self.two):
            mark = self.m.director.mark()
            code = device.enroll(self.m.cert)
            approved.append(self.approve(device, code or "", mark))
        moved = self.m.command(f"set-room {self.two.client_id} {ROOM2}", ROOM2)
        self.joined_mark = self.m.director.mark()
        self.start(self.one)
        self.start(self.two)
        return all(approved) and moved, f"{self.one.name} στην {ROOM}, {self.two.name} στην {ROOM2}"

    def s03(self):
        began = self.announce(flag="--with", text=SHORT)
        self.expected.append({"text": SHORT, "mode": "with", "all": True})
        parts, ok = [], True
        for device in (self.one, self.two):
            texts = self.text_events(device, began)
            chime = self.start_chime(device, began)
            last = (self.history(device) or [{}])[-1]
            good = (len(texts) == 1 and texts[0]["mode"] == "with"
                    and texts[0]["chars"] == len(SHORT) and chime is not None
                    and texts[0]["t"] <= chime["t"] and last.get("text") == SHORT)
            ok = ok and good
            parts.append(f"{device.name}: " + (
                f"κείμενο {(chime['t'] - texts[0]['t']) / 1000:.0f} ms πριν τον ήχο έναρξης, "
                "στο ιστορικό" if good else f"{texts} / {chime} / {last}"))
        return ok, " · ".join(parts)

    def s04(self):
        began = self.announce(ROOM, flag="--end", text=END_TEXT)
        self.expected.append({"text": END_TEXT, "mode": "end", "all": False, "rooms": [ROOM]})
        one = self.text_events(self.one, began)
        two = self.text_events(self.two, began)
        last_two = (self.history(self.two) or [{}])[-1]
        ok = (len(one) == 1 and one[0]["mode"] == "end" and not two
              and (self.history(self.one) or [{}])[-1].get("text") == END_TEXT
              and last_two.get("text") == SHORT)
        return ok, (f"{self.one.name}: κείμενο «στο τέλος» · {self.two.name}: τίποτα (σωστά)"
                    if ok else f"{one} / {two} / {last_two}")

    def s05(self):
        text = long_text(5000)
        began = self.announce(flag="--with", text=text)
        self.expected.append({"text": text, "mode": "with", "all": True})
        counts = [[e["chars"] for e in self.text_events(d, began)] for d in (self.one, self.two)]
        stored = [(self.history(d) or [{}])[-1].get("text") == text for d in (self.one, self.two)]
        ok = counts == [[5000], [5000]] and all(stored)
        return ok, f"5.000 χαρακτήρες σε κομμάτια, ολόκληρο και στους δύο: {counts}"

    def s06(self):
        began = now_us()
        mark = self.m.director.mark()
        self.m.director.send("announce --with " + long_text(5001))
        refused = self.m.director.wait_for("ξεπερνά τους 5000", since=mark, timeout=10)
        time.sleep(2)
        chimes = [self.start_chime(d, began) for d in (self.one, self.two)]
        texts = [self.text_events(d, began) for d in (self.one, self.two)]
        idle = self.m.command("announce stop", "Λήξη ανακοίνωσης")
        ok = refused is not None and chimes == [None, None] and texts == [[], []] and idle
        return ok, "5.001 χαρακτήρες: άρνηση, καμία ανακοίνωση δεν ξεκίνησε"

    def s07(self):
        began = self.announce()
        self.expected.append({"text": "", "mode": "", "all": True})
        texts = [self.text_events(d, began) for d in (self.one, self.two)]
        last = [(self.history(d) or [{}])[-1] for d in (self.one, self.two)]
        ok = texts == [[], []] and all("text" not in e and e.get("end") for e in last)
        return ok, "χωρίς κείμενο: τίποτα στους Clients, ιστορικό χωρίς κείμενο"

    def s08(self):
        entries = self.log_entries()
        problems = []
        if len(entries) != len(self.expected):
            problems.append(f"{len(entries)} καταγραφές αντί για {len(self.expected)}")
        for entry, want in zip(entries, self.expected):
            if entry.get("text", "") != want["text"] or entry.get("mode", "") != want["mode"] \
                    or entry["all"] != want["all"] or not isinstance(entry.get("end"), float):
                problems.append(f"{entry.get('text', '')[:30]!r}: {entry}")
            if "rooms" in want and entry["rooms"] != want["rooms"]:
                problems.append(f"αίθουσες {entry['rooms']}")
            if want["all"] and entry["rooms"] != sorted([ROOM, ROOM2]):
                problems.append(f"«Όλες»: {entry['rooms']}")
        rows = [r for g in al.groups(entries) for r in g["rows"]]
        if rows and rows[0]["preview"] != al.NO_TEXT:
            problems.append(f"χωρίς κείμενο: {rows[0]['preview']}")
        return not problems, ("; ".join(problems) if problems else
                              f"{len(entries)} καταγραφές με αίθουσες, κείμενο και διάρκεια")

    def s09(self):
        before = self.log_entries()
        text = "Η ανακοίνωση που δεν έκλεισε"
        self.m.command(f"announce --with {text}", "Ανακοίνωση σε")
        time.sleep(START_SECONDS + 1)
        self.m.director.proc.kill()           # απότομο κλείσιμο του Manager
        self.m.director.proc.wait(timeout=10)
        self.m.director = None
        self.joined_mark = 0
        self.m.start()
        after = self.log_entries()
        last = after[-1] if len(after) == len(before) + 1 else {}
        row = next((r for g in al.groups(after) for r in g["rows"]), {})
        ok = (last.get("text") == text and last.get("interrupted") is True
              and not row.get("live") and row.get("duration") == "—")
        return ok, ("η ανακοίνωση έμεινε στις καταγραφές, κλειστή με διάρκεια «—»" if ok
                    else f"{last} / {row}")

    def s10(self):
        good = all(device.process.seen("Traceback") is False for device in (self.one, self.two))
        alive = all(device.process.proc.poll() is None for device in (self.one, self.two))
        return good and alive, "οι Clients έμειναν σε λειτουργία, χωρίς σφάλματα"

    def run(self) -> int:
        steps = [
            ("Manager με δοκιμαστικό τόνο", self.s01),
            ("Δύο Clients σε δύο αίθουσες, εγκεκριμένοι και συνδεδεμένοι", self.s02),
            ("Κείμενο «μαζί» σε όλους: φτάνει πριν από τον ήχο έναρξης, μπαίνει στο ιστορικό",
             self.s03),
            ("Κείμενο «στο τέλος» σε μία αίθουσα: η άλλη δεν παίρνει τίποτα", self.s04),
            ("5.000 ελληνικοί χαρακτήρες φτάνουν ολόκληροι", self.s05),
            ("Πάνω από 5.000: άρνηση πριν ξεκινήσει οτιδήποτε", self.s06),
            ("Ανακοίνωση χωρίς κείμενο", self.s07),
            ("Καταγραφές του Manager: αίθουσες, κείμενο, διάρκεια", self.s08),
            ("Καταγραφή μένει και μετά από απότομο κλείσιμο του Manager", self.s09),
            ("Οι Clients έμειναν σταθεροί", self.s10),
        ]
        try:
            for title, function in steps:
                self.step(title, function)
        finally:
            for device in (self.one, self.two):
                device.stop()
            self.m.stop()
        passed = sum(1 for _, ok, _ in self.results if ok)
        print(f"\nΣΥΝΟΛΟ: {passed}/{self.total} PASS", flush=True)
        return 0 if passed == self.total else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keep", action="store_true", help="κράτα τον προσωρινό φάκελο")
    args = parser.parse_args()
    root = Path(tempfile.mkdtemp(prefix="sch-intercom-text-"))
    print(f"Προσωρινός φάκελος: {root}", flush=True)
    try:
        return LiveTest(root).run()
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main())
