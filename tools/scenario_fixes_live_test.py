"""Διορθώσεις σεναρίων μετά το review της 10/12/2026: πραγματική δοκιμή, PASS/FAIL ανά βήμα.

Ίδια υποδομή με το ``tools/scenarios_live_test.py`` (loopback, Manager με δοκιμαστικό τόνο,
δύο Clients σε δύο αίθουσες, ``--test-report``), δικές του θύρες. Ελέγχει:

- Παλιά έκδοση σεναρίου στον Client (η νέα έχει «Χειροκίνητη συνέχεια»): ο Client τελειώνει
  τοπικά αντί να μείνει «απασχολημένος», και μετά κατεβάζει τη νέα έκδοση.
- Client που περιμένει «Συνέχεια» όταν ο Manager επανεκκινεί: στη νέα σύνδεση τελειώνει.
- Μετά από επανεκκίνηση του Manager οι Clients ξαναναφέρουν τα αρχεία τους (όχι ψευδές
  «Λείπουν αρχεία»).
- Χειροκίνητο σενάριο χωρίς αποδέκτες δεν ξεκινά· προγραμματισμένο ξεκινά και γράφεται στις
  Καταγραφές ότι δεν έφτασε πουθενά· μερικοί αποδέκτες → οι αίθουσες όπου έφτασε.
- Προγραμματισμένο που μπήκε σε παύση όσο περίμενε τη ζωντανή ανακοίνωση δεν εκτελείται.

Η μετονομασία αίθουσας (μόνο από το GUI) και η επιβεβαίωση ακρόασης (αγώνας χιλιοστών)
ελέγχονται μόνο στα unit tests.

    python tools/scenario_fixes_live_test.py [--keep]
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import json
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
from tools.install_code_support import wait_approved  # noqa: E402
from tools.mtls_live_test import JOINED  # noqa: E402
from tools import scenarios_live_test as base  # noqa: E402
from tools import sounds_live_test  # noqa: E402

ROOM, ROOM2 = base.ROOM, base.ROOM2
ROOM3 = "C2627-Γ3"                     # αίθουσα χωρίς κανέναν υπολογιστή
sounds_live_test.UPDATE_PORT = 52360   # δικές του θύρες
ALARM_SECONDS = base.ALARM_SECONDS


class LiveTest(base.LiveTest):
    def __init__(self, root: Path):
        self.root = root
        self.ear = False
        self.total = 9
        self.m = sounds_live_test.SoundMachine(root, "manager", 52355, 52356, 52359, 52357,
                                               52367)
        self.one = base.ScenarioDevice(root, "Board1").use(self.m)
        self.two = base.ScenarioDevice(root, "Board2").use(self.m)
        self.media = root / "αρχεία"
        self.media.mkdir()
        self.results = []
        self.joined_mark = 0

    # -------------------------------------------------------------- βοηθητικά
    def files_ok(self, timeout: float = 25.0) -> tuple[bool, str]:
        """Εντολή «scenario files» ώσπου κανένα σενάριο να μη δείχνει «λείπουν»."""
        deadline = time.monotonic() + timeout
        seen = ""
        while time.monotonic() < deadline:
            mark = self.m.director.mark()
            self.m.director.send("scenario files")
            time.sleep(1)
            lines = [line for line in self.m.director.lines[mark:] if "Αρχεία «" in line]
            seen = " | ".join(line.split("[Σενάρια] ")[-1] for line in lines)
            if lines and not any("λείπουν" in line for line in lines):
                return True, seen
        return False, seen

    def restart_manager(self) -> bool:
        """Απότομος τερματισμός (όπως σε κρασάρισμα ή διακοπή ρεύματος): ο Manager δεν
        προλαβαίνει να στείλει «Διακοπή» στους Clients. Μετά ξανά εκκίνηση."""
        self.m.director.proc.kill()
        self.m.director.proc.wait(timeout=10)
        self.m.director = None
        # Τα Windows ελευθερώνουν το manager.lock λίγο μετά το kill (ασύγχρονα).
        from director.backup import BackupLocked, manager_lock
        started = time.monotonic()
        while True:
            try:
                with manager_lock(self.m.dir):
                    break
            except BackupLocked:
                if time.monotonic() - started > 5:
                    return False
                time.sleep(0.1)
        self.joined_mark = 0
        self.m.start()
        ok = True
        for device in (self.one, self.two):
            ok = self.m.director.wait_for(device.client_id, JOINED, timeout=40) is not None \
                and ok
        return ok

    def log_entries(self) -> dict[str, dict]:
        path = self.m.registry.parent / "logs" / "announcements.jsonl"
        out = {}
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if item.get("kind") == "scenario":
                out[item["name"]] = item
        return out

    # -------------------------------------------------------------- βήματα
    def s01(self):
        ok = self.m.create_identity()
        self.m.start()
        return ok, f"Manager 127.0.0.1:{self.m.port} με δοκιμαστικό τόνο"

    def s03(self):
        self.siren = long_mp3(self.media, 1, "σειρήνα.mp3")              # ~6,7 s
        self.long = long_mp3(self.media, 5, "μεγάλο.mp3")                # ~33 s
        codes = [
            self.put("Με συνέχεια", [
                {"type": "audio", "start": "run", "path": self.siren.name, "title": "Πρώτο"},
                {"type": "manual", "start": "after"},
                {"type": "audio", "start": "after", "path": self.siren.name,
                 "title": "Δεύτερο"}]),
            self.put("Αλλάζει", [{"type": "audio", "start": "run", "path": self.long.name}]),
            self.put("Γ1 και Γ3", [{"type": "audio", "start": "run", "path": self.siren.name}],
                     rooms=[ROOM, ROOM3]),
            self.put("Μόνο Γ3", [{"type": "audio", "start": "run", "path": self.siren.name}],
                     rooms=[ROOM3]),
        ]
        deadline = time.monotonic() + 45
        want = {"Με συνέχεια", "Αλλάζει", "Γ1 και Γ3"}
        while time.monotonic() < deadline:
            if self.one.names() == want and self.two.names() == {"Με συνέχεια", "Αλλάζει"} \
                    and self.one.complete() and self.two.complete():
                break
            time.sleep(0.5)
        files, seen = self.files_ok()
        ok = codes == [0, 0, 0, 0] and self.one.complete() and self.two.complete() and files
        return ok, f"κατάλογοι και αρχεία στους δύο Clients · {seen}"

    def s04(self):
        """Εύρημα 2: ο Client έχει την παλιά έκδοση (ένα τμήμα), ο Manager τρέχει τη νέα (με
        «Χειροκίνητη συνέχεια») και στέλνει συνέχεια στο 2ο τμήμα."""
        old_rev = self.one.catalog()["scenarios"]
        old = {s["name"]: s["srev"] for s in old_rev}["Αλλάζει"]
        # Όσο γίνεται ανακοίνωση οι Clients δεν κατεβάζουν: κρατούν την παλιά έκδοση.
        self.m.command("announce", "Ανακοίνωση σε")
        time.sleep(4)
        code = self.put("Αλλάζει", [
            {"type": "audio", "start": "run", "path": self.siren.name, "title": "Πρώτο"},
            {"type": "manual", "start": "after"},
            {"type": "audio", "start": "after", "path": self.siren.name, "title": "Δεύτερο"}])
        time.sleep(3)
        kept = all({s["name"]: s["srev"] for s in d.catalog()["scenarios"]}["Αλλάζει"] == old
                   for d in (self.one, self.two))
        began = now_us()
        started = self.scenario("run Αλλάζει", "Ξεκίνησε «Αλλάζει»")
        self.m.command("announce stop", "Λήξη ανακοίνωσης")
        waiting = self.scenario("status", "περιμένει «Συνέχεια»", timeout=2)
        deadline = time.monotonic() + ALARM_SECONDS + 8
        while time.monotonic() < deadline and not waiting:
            time.sleep(1)
            waiting = self.scenario("status", "περιμένει «Συνέχεια»", timeout=2)
        mark = now_us()
        nexted = self.scenario("next", "[Σενάρια] Συνέχεια")
        ended = self.wait_ops((self.one, self.two), "stop", mark, 5)
        whys = [[e.get("why") for e in self.ops(d.scenario_events(mark), "stop")]
                for d in (self.one, self.two)]
        old_end = all("old" in why for why in whys)
        # Δεν είναι πια «απασχολημένοι»: κατεβάζουν τη νέα έκδοση πριν τελειώσει ο Manager.
        deadline = time.monotonic() + 20
        new = False
        while time.monotonic() < deadline and not new:
            new = all({s["name"]: s["srev"] for s in d.catalog()["scenarios"]}["Αλλάζει"] != old
                      for d in (self.one, self.two))
            time.sleep(0.5)
        self.scenario("stop", "[Σενάρια] Διακοπή")
        ok = code == 0 and kept and started and waiting and nexted and ended and old_end and new
        return ok, (f"παλιά έκδοση κρατήθηκε={kept}, «Συνέχεια» → τέλος εδώ {whys}, νέα έκδοση "
                    f"κατέβηκε={new}")

    def s05(self):
        """Εύρημα 2β + 5: Clients περιμένουν «Συνέχεια», ο Manager επανεκκινεί."""
        time.sleep(2)
        began = now_us()
        self.scenario("run Με συνέχεια", "Ξεκίνησε «Με συνέχεια»")
        waiting = self.wait_ops((self.one, self.two), "waiting", began, ALARM_SECONDS + 6)
        mark = now_us()
        restarted = self.restart_manager()
        idle = self.wait_ops((self.one, self.two), "stop", mark, 15)
        whys = [[e.get("why") for e in self.ops(d.scenario_events(mark), "stop")]
                for d in (self.one, self.two)]
        ok = waiting and restarted and idle and all("idle" in why for why in whys)
        return ok, f"στην επανασύνδεση τέλος εδώ: {whys}"

    def s06(self):
        ok, seen = self.files_ok()
        return ok, f"μετά την επανεκκίνηση του Manager: {seen}"

    def s07(self):
        refused = self.scenario("run Μόνο Γ3", "Δεν ξεκίνησε: Δεν υπάρχει συνδεδεμένος")
        status = self.scenario("status", "Δεν τρέχει σενάριο")
        time.sleep(1)
        began = now_us()
        started = self.scenario("run Γ1 και Γ3", "Ξεκίνησε «Γ1 και Γ3»")
        played = self.wait_ops((self.one,), "end", began, ALARM_SECONDS + 6)
        silent = not self.two.scenario_events(began)
        time.sleep(1.5)
        entry = self.log_entries().get("Γ1 και Γ3", {})
        ok = refused and status and started and played and silent \
            and entry.get("reached") == [ROOM] and entry.get("how") == "done"
        return ok, (f"«Μόνο Γ3» χειροκίνητα: δεν ξεκίνησε· «Γ1 και Γ3»: έφτασε σε "
                    f"{entry.get('reached')}")

    def s08(self):
        """Εύρημα 1 + 3: δύο προγραμματισμένα την ίδια ώρα, ενώ γίνεται ανακοίνωση· το ένα
        μπαίνει σε παύση όσο περιμένει, το άλλο (μόνο Γ3, κανένας υπολογιστής) ξεκινά."""
        time.sleep(1)
        now = datetime.now()
        target = (now + timedelta(minutes=1)).replace(second=0, microsecond=0)
        if (target - now).total_seconds() < 20:
            target += timedelta(minutes=1)
        schedule = {"days": list(range(7)), "times": [target.strftime("%H:%M")]}
        steps = [{"type": "audio", "start": "run", "path": self.siren.name}]
        codes = [self.put("Κουδούνι Γ3", steps, rooms=[ROOM3], schedule=schedule),
                 self.put("Κουδούνι παύση", steps, schedule=schedule)]
        print(f"    … αναμονή ως τις {target:%H:%M:%S} (ζωντανή ανακοίνωση 5 s πριν)", flush=True)
        while (target - datetime.now()).total_seconds() > 5:
            time.sleep(0.5)
        self.m.command("announce", "Ανακοίνωση σε")
        mark = self.m.director.mark()
        began = now_us()
        waits = self.m.director.wait_for("«Κουδούνι παύση» περιμένει", since=mark,
                                         timeout=20) is not None
        paused = dict(schedule, paused="forever")
        codes.append(self.put("Κουδούνι παύση", steps, schedule=paused))
        time.sleep(2)
        self.m.command("announce stop", "Λήξη ανακοίνωσης")
        started = self.m.director.wait_for("[Προγραμματισμός] Έναρξη «Κουδούνι Γ3»", since=mark,
                                           timeout=10) is not None
        cancelled = self.m.director.wait_for("«Κουδούνι παύση» δεν εκτελείται", since=mark,
                                             timeout=10) is not None
        never = not self.m.director.seen("Έναρξη «Κουδούνι παύση»", since=mark)
        silent = not any(self.ops(d.scenario_events(began), "run") for d in (self.one, self.two))
        deadline = time.monotonic() + ALARM_SECONDS + 6
        entry = {}
        while time.monotonic() < deadline:
            entry = self.log_entries().get("Κουδούνι Γ3", {})
            if entry.get("how"):
                break
            time.sleep(0.5)
        ok = codes == [0, 0, 0] and waits and started and cancelled and never and silent \
            and entry.get("how") == "done" and entry.get("reached") == []
        return ok, (f"«Κουδούνι Γ3» ξεκίνησε χωρίς αποδέκτες (Καταγραφή: how={entry.get('how')}, "
                    f"reached={entry.get('reached')}); «Κουδούνι παύση» δεν εκτελέστηκε"
                    if ok else f"codes={codes} waits={waits} started={started} "
                    f"cancelled={cancelled} never={never} silent={silent} entry={entry}")

    def s09(self):
        good = all(device.process.seen("Traceback") is False for device in (self.one, self.two))
        alive = all(device.process.proc.poll() is None for device in (self.one, self.two))
        manager = self.m.director.seen("Traceback") is False
        return good and alive and manager, "χωρίς σφάλματα σε Manager και Clients"

    def run(self) -> int:
        steps = [
            ("Manager με δοκιμαστικό τόνο", self.s01),
            ("Δύο Clients σε δύο αίθουσες, εγκεκριμένοι και συνδεδεμένοι", self.s02),
            ("Σενάρια και αρχεία φτάνουν, χωρίς «λείπουν αρχεία»", self.s03),
            ("Παλιά έκδοση στον Client: «Συνέχεια» σε τμήμα που λείπει → τέλος εδώ", self.s04),
            ("Αναμονή «Συνέχειας», κρασάρισμα και επανεκκίνηση Manager → τέλος στη νέα σύνδεση", self.s05),
            ("Μετά την επανεκκίνηση οι Clients ξαναναφέρουν τα αρχεία τους", self.s06),
            ("Χωρίς αποδέκτες: χειροκίνητο δεν ξεκινά· μερικοί αποδέκτες στις Καταγραφές",
             self.s07),
            ("Προγραμματισμένα στην ανακοίνωση: παύση → όχι, χωρίς αποδέκτες → ξεκινά",
             self.s08),
            ("Σταθερότητα", self.s09),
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
    root = Path(tempfile.mkdtemp(prefix="sch-intercom-scenario-fixes-"))
    print(f"Προσωρινός φάκελος: {root}", flush=True)
    try:
        return LiveTest(root).run()
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main())
