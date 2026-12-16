"""«Τέλος βήματος» στα σενάρια (PR 136): πραγματική δοκιμή, PASS/FAIL ανά βήμα.

Ίδια υποδομή με το ``tools/scenarios_live_test.py`` (loopback, Manager με δοκιμαστικό τόνο,
δύο Clients σε δύο αίθουσες, ``--test-report``), δικές του θύρες. Ελέγχει:

- Ο Manager μετρά τα βήματα από τις γραμμές «Τέλος βήματος» (και τη «Χειροκίνητη συνέχεια»)·
  σενάριο χωρίς «Τέλος βήματος» έχει ένα βήμα.
- Το επόμενο βήμα αρχίζει όταν τελειώσει ό,τι παίζει στο προηγούμενο (ο μεγάλος ήχος, όχι η
  μικρή «Αναμονή» που ξεκίνησε μαζί του), και «Με την εκτέλεση» στο Βήμα 2 μετρά από την αρχή
  του βήματος.
- Manager και Clients δείχνουν «Βήμα N/M» με τη σωστή σειρά, και μετά τη «Συνέχεια».

    python tools/step_end_live_test.py [--keep]
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.test_sounds import long_mp3  # noqa: E402
from tools.chime_live_test import now_us  # noqa: E402
from tools import scenarios_live_test as base  # noqa: E402
from tools import sounds_live_test  # noqa: E402

sounds_live_test.UPDATE_PORT = 52560   # δικές του θύρες
ALARM_SECONDS = base.ALARM_SECONDS     # ~6,7 s
TOLERANCE = 1.0                        # s, για τους χρόνους έναρξης στους Clients


class LiveTest(base.LiveTest):
    def __init__(self, root: Path):
        self.root = root
        self.ear = False
        self.total = 7
        self.m = sounds_live_test.SoundMachine(root, "manager", 52555, 52556, 52559, 52557,
                                               52567)
        self.one = base.ScenarioDevice(root, "Board1").use(self.m)
        self.two = base.ScenarioDevice(root, "Board2").use(self.m)
        self.media = root / "αρχεία"
        self.media.mkdir()
        self.results = []
        self.joined_mark = 0

    def s01(self):
        ok = self.m.create_identity()
        self.m.start()
        return ok, f"Manager 127.0.0.1:{self.m.port} με δοκιμαστικό τόνο"

    def s03(self):
        siren = long_mp3(self.media, 1, "σειρήνα.mp3")                # ~6,7 s
        name = siren.name
        codes = [
            self.put("Με βήματα", [
                # Βήμα 1: σειρήνα + μικρή αναμονή μαζί· κρατά η σειρήνα (6,7 s).
                {"type": "audio", "start": "run", "path": name, "title": "Πρώτη"},
                {"type": "wait", "start": "with", "seconds": 2},
                {"type": "step_end"},
                # Βήμα 2: «Με την αρχή του βήματος» + 1 s → 7,7 s.
                {"type": "audio", "start": "run", "delay": 1, "path": name, "title": "Δεύτερη"},
                {"type": "step_end"},
                {"type": "manual"},
                # Βήμα 3 μετά τη «Συνέχεια».
                {"type": "audio", "start": "after", "path": name, "title": "Τρίτη"},
                {"type": "step_end"},                       # στο τέλος: κανένα κενό βήμα
            ]),
            self.put("Χωρίς τέλος βήματος", [
                {"type": "audio", "start": "run", "path": name},
                {"type": "audio", "start": "after", "path": name},
            ]),
        ]
        want = {"Με βήματα", "Χωρίς τέλος βήματος"}
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            if all(d.names() == want and d.complete() for d in (self.one, self.two)):
                break
            time.sleep(0.5)
        mark = self.m.director.mark()
        self.m.director.send("scenario list")
        listed = (self.m.director.wait_for("Με βήματα · 3 βήματα", since=mark, timeout=10)
                  is not None
                  and self.m.director.wait_for("Χωρίς τέλος βήματος · 1 βήμα", since=mark,
                                               timeout=5) is not None)
        ok = codes == [0, 0] and listed and all(d.complete() for d in (self.one, self.two))
        return ok, "«Με βήματα» = 3 βήματα, «Χωρίς τέλος βήματος» = 1 βήμα, αρχεία στους Clients"

    def s04(self):
        """Βήμα 1 → 2 όταν τελειώσει η σειρήνα· η δεύτερη ξεκινά 1 s μετά (αρχή βήματος)."""
        time.sleep(1)
        began = now_us()
        started = self.scenario("run Με βήματα", "Βήμα 1/3")
        early = self.scenario("status", "Βήμα 1/3")
        time.sleep(ALARM_SECONDS + 0.8)
        second = self.scenario("status", "Βήμα 2/3")
        deadline = time.monotonic() + 5           # η 2η σειρήνα: 1 s μετά την αρχή του βήματος
        while time.monotonic() < deadline and not all(
                any(e.get("i") == 3 for e in self.ops(d.scenario_events(began), "audio"))
                for d in (self.one, self.two)):
            time.sleep(0.3)
        details, ok = [f"Manager {started}/{early}/{second}"], started and early and second
        for device in (self.one, self.two):
            events = device.scenario_events(began)
            audio = {e["i"]: e["t"] for e in self.ops(events, "audio")}
            phases = [e["n"] for e in self.ops(events, "phase")]
            gap = (audio[3] - audio[0]) / 1e6 if 0 in audio and 3 in audio else None
            good = gap is not None and abs(gap - (ALARM_SECONDS + 1)) <= TOLERANCE \
                and phases[:2] == [1, 2]
            ok = ok and good
            details.append(f"{device.name}: 2η σειρήνα +{gap if gap is None else round(gap, 2)} s,"
                           f" βήματα {phases}")
        return ok, (f"αναμενόμενο +{ALARM_SECONDS + 1:.1f} s ±{TOLERANCE} · "
                    + " · ".join(details))

    def s05(self):
        """Χειροκίνητη συνέχεια κλείνει το Βήμα 2· «Συνέχεια» → Βήμα 3/3 → τέλος."""
        deadline = time.monotonic() + ALARM_SECONDS + 8
        waiting = False
        while time.monotonic() < deadline and not waiting:
            waiting = self.scenario("status", "περιμένει «Συνέχεια»", timeout=2)
            time.sleep(0.5)
        still_two = self.scenario("status", "Βήμα 2/3", timeout=2)
        mark = now_us()
        nexted = self.scenario("next", "[Σενάρια] Συνέχεια")
        third = self.scenario("status", "Βήμα 3/3", timeout=3)
        ended = self.wait_ops((self.one, self.two), "end", mark, ALARM_SECONDS + 8)
        phases = [[e["n"] for e in self.ops(d.scenario_events(mark), "phase")]
                  for d in (self.one, self.two)]
        ok = waiting and still_two and nexted and third and ended \
            and all(p[:1] == [3] for p in phases)
        return ok, f"στη «Συνέχεια» Βήμα 2/3, μετά 3/3 και τέλος · Clients: {phases}"

    def s06(self):
        """Χωρίς «Τέλος βήματος»: ένα βήμα σε όλη τη διάρκεια."""
        time.sleep(1.5)
        began = now_us()
        started = self.scenario("run Χωρίς τέλος βήματος", "Βήμα 1/1")
        time.sleep(ALARM_SECONDS + 1.5)
        still = self.scenario("status", "Βήμα 1/1")
        ended = self.wait_ops((self.one, self.two), "end", began, 2 * ALARM_SECONDS + 8)
        phases = [[e["n"] for e in self.ops(d.scenario_events(began), "phase")]
                  for d in (self.one, self.two)]
        audio = [sorted(e["i"] for e in self.ops(d.scenario_events(began), "audio"))
                 for d in (self.one, self.two)]
        ok = started and still and ended and all(set(p) <= {1} for p in phases) \
            and all(a == [0, 1] for a in audio)
        return ok, f"«Βήμα 1/1» και στον 2ο ήχο · ήχοι {audio} · βήματα στους Clients {phases}"

    def s07(self):
        good = all(device.process.seen("Traceback") is False for device in (self.one, self.two))
        alive = all(device.process.proc.poll() is None for device in (self.one, self.two))
        manager = self.m.director.seen("Traceback") is False
        return good and alive and manager, "χωρίς σφάλματα σε Manager και Clients"

    def run(self) -> int:
        steps = [
            ("Manager με δοκιμαστικό τόνο", self.s01),
            ("Δύο Clients σε δύο αίθουσες, εγκεκριμένοι και συνδεδεμένοι", self.s02),
            ("Τα βήματα μετρώνται από το «Τέλος βήματος»", self.s03),
            ("Το Βήμα 2 αρχίζει όταν τελειώσει ό,τι παίζει στο Βήμα 1", self.s04),
            ("Η «Χειροκίνητη συνέχεια» κλείνει το βήμα· «Συνέχεια» → Βήμα 3/3", self.s05),
            ("Χωρίς «Τέλος βήματος»: ένα βήμα", self.s06),
            ("Σταθερότητα", self.s07),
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
    root = Path(tempfile.mkdtemp(prefix="sch-intercom-step-end-"))
    print(f"Προσωρινός φάκελος: {root}", flush=True)
    try:
        return LiveTest(root).run()
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main())
