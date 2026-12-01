"""Ζωντανή ανακοίνωση Α2: πραγματική δοκιμή ήχων έναρξης/λήξης, PASS/FAIL ανά βήμα, loopback.

Ένας προσωρινός Manager (δοκιμαστικός τόνος αντί για μικρόφωνο) και δύο Clients σε δύο
αίθουσες. Οι ανακοινώσεις γίνονται με την εντολή ``announce`` του Manager, που ακολουθεί την
ίδια σειρά με το κουμπί του GUI (director.chimes): ήχος έναρξης → φωνή → ήχος λήξης. Οι Clients
γράφουν πότε έπαιξε κάθε ήχος και κάθε μπλοκ φωνής (κρυφό ``--test-report``), οπότε η σειρά
ελέγχεται με χρόνους. Το τελευταίο βήμα παίζει μία ανακοίνωση στα ηχεία και ρωτά αν
ακούστηκαν ήχος, τόνος, ήχος (--no-ear: παράλειψη).

    python tools/chime_live_test.py [--no-ear] [--keep]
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

from shared import default_sounds as ds  # noqa: E402
from tools.manager_role_live_test import ROOM  # noqa: E402
from tools.mtls_live_test import JOINED, Process  # noqa: E402
from tools.sounds_live_test import ROOM2, SoundDevice, SoundMachine  # noqa: E402
from tools import sounds_live_test  # noqa: E402

UPDATE_PORT = 52160
sounds_live_test.UPDATE_PORT = UPDATE_PORT      # δικές του θύρες, ανεξάρτητες από το Α1
START_SECONDS = 3.2                              # διάρκεια του προκαθορισμένου ήχου έναρξης


class ChimeDevice(SoundDevice):
    @property
    def report(self) -> Path:
        return self.dir / "report.jsonl"

    def start(self, trust: Path) -> Process:
        self.stop()
        self.process = Process(["-m", "client.main", *self.args(trust), "--room", ROOM,
                                "--test-report", str(self.report)],
                               label=f"Client {self.name}")
        self.process.wait_for("Client ID:", timeout=30)
        return self.process

    def events(self, since_us: int = 0) -> list[dict]:
        try:
            lines = self.report.read_text(encoding="utf-8").splitlines()
        except OSError:
            return []
        items = []
        for line in lines:
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if item.get("t", 0) >= since_us:
                items.append(item)
        return items


def now_us() -> int:
    return time.monotonic_ns() // 1000


class LiveTest:
    def __init__(self, root: Path, ear: bool):
        self.root = root
        self.ear = ear
        self.total = 10 if ear else 9
        self.m = SoundMachine(root, "manager", 52155, 52156, 52159, 52157, 52167)
        self.one = ChimeDevice(root, "Board1").use(self.m)
        self.two = ChimeDevice(root, "Board2").use(self.m)
        self.results: list[tuple[str, bool, str]] = []
        self.joined_mark = 0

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

    def announce(self, rooms: str = "", *, talk: float = 2.0) -> int:
        """Ολόκληρη ανακοίνωση· επιστρέφει τη στιγμή έναρξης (µs, για τα reports)."""
        began = now_us()
        if not self.m.command(f"announce {rooms}".strip(), "Ανακοίνωση σε"):
            raise RuntimeError("Η εντολή announce δεν απάντησε")
        time.sleep(START_SECONDS + talk)
        if not self.m.command("announce stop", "Λήξη ανακοίνωσης"):
            raise RuntimeError("Η εντολή announce stop δεν απάντησε")
        return began

    @staticmethod
    def wait_reports(seconds: float = 6.0) -> None:
        time.sleep(seconds)          # ήχος λήξης + εγγραφή του report (ανά 0,5 s)

    @staticmethod
    def summary(events: list[dict]) -> dict:
        chimes = [e for e in events if e["ev"] == "chime"]
        plays = [e["t"] for e in events if e["ev"] == "play"]
        return {
            "start": next((e for e in chimes if e["role"] == "start"), None),
            "end": next((e for e in chimes if e["role"] == "end"), None),
            "cancel": any(e["ev"] == "chime-cancel" for e in events),
            "first": min(plays) if plays else None,
            "last": max(plays) if plays else None,
            "rx": sum(1 for e in events if e["ev"] == "rx"),
        }

    def order_ok(self, info: dict) -> tuple[bool, str]:
        if info["start"] is None or info["end"] is None or info["first"] is None:
            return False, f"λείπουν γεγονότα: {info}"
        gap = (info["first"] - info["start"]["t"]) / 1e6
        tail = (info["end"]["t"] - info["last"]) / 1e6
        ok = 2.9 <= gap <= 4.5 and -0.05 <= tail <= 1.5
        return ok, f"φωνή {gap:.2f} s μετά τον ήχο έναρξης, ήχος λήξης {tail:+.2f} s μετά τη φωνή"

    # -------------------------------------------------------------- βήματα
    def s01(self):
        ok = self.m.create_identity()
        self.m.start()
        return ok, "Manager 127.0.0.1:52155 με δοκιμαστικό τόνο"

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
        began = self.announce()
        self.wait_reports()
        parts, ok = [], True
        for device in (self.one, self.two):
            info = self.summary(device.events(began))
            good, text = self.order_ok(info)
            ok = ok and good and info["start"]["file"] == "start.mp3"
            parts.append(f"{device.name}: {text}")
        return ok, " · ".join(parts)

    def s04(self):
        began = self.announce(ROOM)
        self.wait_reports()
        one = self.summary(self.one.events(began))
        two = self.summary(self.two.events(began))
        good, text = self.order_ok(one)
        silent = two["start"] is None and two["end"] is None and two["rx"] == 0
        return good and silent, f"{self.one.name}: {text} · {self.two.name}: τίποτα (σωστά)"

    def s05(self):
        began = now_us()
        self.m.command("announce", "Ανακοίνωση σε")
        time.sleep(1.0)
        self.m.command("announce stop", "Λήξη ανακοίνωσης")
        self.wait_reports(4)
        ok, parts = True, []
        for device in (self.one, self.two):
            info = self.summary(device.events(began))
            good = (info["start"] is not None and info["cancel"] and info["end"] is None
                    and info["rx"] == 0)
            ok = ok and good
            parts.append(f"{device.name}: {'σβήσιμο, χωρίς φωνή και ήχο λήξης' if good else info}")
        return ok, " · ".join(parts)

    def s06(self):
        began = now_us()
        self.m.command("announce", "Ανακοίνωση σε")
        time.sleep(START_SECONDS + 1.0)
        self.m.command("announce stop", "Λήξη ανακοίνωσης")
        refused = self.m.command("announce", "Υπάρχει ήδη ανακοίνωση")
        time.sleep(4)
        again = self.m.command("announce", "Ανακοίνωση σε")
        time.sleep(START_SECONDS + 0.5)
        self.m.command("announce stop", "Λήξη ανακοίνωσης")
        self.wait_reports()
        starts = sum(1 for e in self.one.events(began) if e["ev"] == "chime" and e["role"] == "start")
        return refused and again and starts == 2, \
            "νέα έναρξη αρνήθηκε όσο παίζει ο ήχος λήξης, μετά έγινε κανονικά"

    def s07(self):
        custom = self.root / "δικός-ήχος-έναρξης.mp3"
        custom.write_bytes(ds.default_path("start").read_bytes() + b"\0" * 64)
        rc, _ = sounds_live_test.LiveTest.sounds_cli(self, "set", "start", custom)
        from director.sounds import SoundStore, sounds_dir
        digest = SoundStore(sounds_dir(self.m.dir)).manifest()["start"]["sha256"]
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and not all(
                d.has(digest) for d in (self.one, self.two)):
            time.sleep(0.3)
        self.digest = digest
        began = self.announce(talk=1.0)
        self.wait_reports()
        info = self.summary(self.one.events(began))
        ok = rc == 0 and info["start"] is not None and info["start"]["file"] == f"{digest}.mp3"
        return ok, f"ο Client έπαιξε το δικό μας αρχείο ({digest[:12]}…) από την προσωρινή μνήμη"

    def s08(self):
        mark = self.two.process.mark()
        (self.two.cache / f"{self.digest}.mp3").unlink()
        began = self.announce(talk=1.0)
        self.wait_reports()
        info = self.summary(self.two.events(began))
        logged = self.two.process.seen("παίζει ο προκαθορισμένος", since=mark)
        ok = info["start"] is not None and info["start"]["file"] == "start.mp3" and logged
        return ok, "χωρίς το αρχείο: έπαιξε ο προκαθορισμένος ήχος έναρξης και γράφτηκε στο log"

    def s09(self):
        good = all(device.process.seen("Traceback") is False for device in (self.one, self.two))
        alive = all(device.process.proc.poll() is None for device in (self.one, self.two))
        return good and alive, "οι Clients έμειναν συνδεδεμένοι, χωρίς σφάλματα"

    def s10(self):
        print("\n    ▶ Ανακοίνωση στην αίθουσα του Board1: ήχος έναρξης, τόνος 2 s, ήχος λήξης…",
              flush=True)
        self.announce(ROOM)
        time.sleep(4)
        answer = input("\nΑκούσατε με τη σειρά ντιν-ντον, τόνο και ντον-ντιν, καθαρά; "
                       "[ν/ο]: ").strip().lower()
        return answer in ("ν", "n", "y", "ναι", "yes"), f"απάντηση: {answer or '—'}"

    def run(self) -> int:
        steps = [
            ("Manager με δοκιμαστικό τόνο", self.s01),
            ("Δύο Clients σε δύο αίθουσες, εγκεκριμένοι και συνδεδεμένοι", self.s02),
            ("Ανακοίνωση σε όλους: ήχος έναρξης → φωνή → ήχος λήξης", self.s03),
            ("Ανακοίνωση σε μία αίθουσα: η άλλη δεν ακούει τίποτα", self.s04),
            ("Λήξη όσο παίζει ο ήχος έναρξης: απαλό σβήσιμο, χωρίς ήχο λήξης", self.s05),
            ("Όχι νέα έναρξη όσο παίζει ο ήχος λήξης", self.s06),
            ("Δικός μας ήχος έναρξης από την προσωρινή μνήμη του Client", self.s07),
            ("Αρχείο που λείπει: παίζει ο προκαθορισμένος", self.s08),
            ("Οι Clients έμειναν σταθεροί", self.s09),
        ]
        if self.ear:
            steps.append(("Ακρόαση στα ηχεία (ερώτηση)", self.s10))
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
    parser.add_argument("--no-ear", action="store_true",
                        help="χωρίς το τελευταίο βήμα (ακρόαση και ερώτηση)")
    parser.add_argument("--keep", action="store_true", help="κράτα τον προσωρινό φάκελο")
    args = parser.parse_args()
    root = Path(tempfile.mkdtemp(prefix="sch-intercom-chimes-"))
    print(f"Προσωρινός φάκελος: {root}", flush=True)
    try:
        return LiveTest(root, not args.no_ear).run()
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main())
