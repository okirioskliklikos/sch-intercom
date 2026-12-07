"""Ένταση ανακοινώσεων από τις Ρυθμίσεις → Ήχοι του Manager: πραγματική δοκιμή, PASS/FAIL, loopback.

Ένας προσωρινός Manager (δοκιμαστικός τόνος αντί για μικρόφωνο) και ένας Client. Η ένταση
αλλάζει με την εντολή ``python -m director.sounds volume N`` (την ίδια ρύθμιση γράφει και το
slider του GUI) και ο Manager τη στέλνει στους Clients. Στα Windows (pycaw) μετριέται η κύρια
ένταση κατά την ανακοίνωση και μετά από αυτήν· αλλού οι μετρήσεις γράφουν SKIP.

    python tools/announcement_volume_live_test.py [--keep]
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

from shared import announcement_volume as av  # noqa: E402
from tools.chime_live_test import START_SECONDS, ChimeDevice  # noqa: E402
from tools.failure_live_test import Volume  # noqa: E402
from tools.install_code_support import wait_approved  # noqa: E402
from tools.manager_role_live_test import ROOM  # noqa: E402
from tools.mtls_live_test import JOINED, Process  # noqa: E402
from tools.sounds_live_test import SoundMachine  # noqa: E402
from tools import sounds_live_test  # noqa: E402

UPDATE_PORT = 52260
sounds_live_test.UPDATE_PORT = UPDATE_PORT      # δικές του θύρες
USER_VOLUME = 0.25                               # η «κανονική» ένταση του υπολογιστή στη δοκιμή
RECEIVED = "Ένταση ανακοινώσεων από τον Manager: {}%"
TOTAL = 11


class LiveTest:
    def __init__(self, root: Path):
        self.root = root
        self.m = SoundMachine(root, "manager", 52255, 52256, 52259, 52257, 52267)
        self.one = ChimeDevice(root, "Board1").use(self.m)
        self.volume = Volume()
        self.results: list[tuple[str, str, str]] = []
        self.skips = 0
        self.joined_mark = 0

    # -------------------------------------------------------------- βοηθητικά
    def step(self, title, function) -> None:
        try:
            answer = function()
            ok, detail = answer if isinstance(answer, tuple) else (bool(answer), "")
            state = "PASS" if ok else "FAIL"
            if ok and "SKIP" in detail:
                state = "SKIP"
        except Exception as exc:  # noqa: BLE001
            state, detail = "FAIL", f"{type(exc).__name__}: {exc}"
        self.results.append((title, state, detail))
        print(f"\n{state} {len(self.results):02d}/{TOTAL}: {title}"
              + (f" — {detail}" if detail else ""), flush=True)

    def cli(self, *args) -> tuple[int, str]:
        return sounds_live_test.LiveTest.sounds_cli(self, *args)

    def client_file(self) -> int | None:
        try:
            return json.loads((self.one.dir / av.CLIENT_FILE).read_text(encoding="utf-8"))["volume"]
        except (OSError, ValueError, KeyError):
            return None

    def start_client(self) -> Process:
        self.joined_mark = self.m.director.mark()
        process = self.one.start(self.m.cert)
        if self.m.director.wait_for(self.one.client_id, JOINED, since=self.joined_mark,
                                    timeout=40) is None:
            raise RuntimeError("Ο Client δεν συνδέθηκε")
        return process

    def set_volume(self, percent: int) -> tuple[bool, str]:
        """Αλλαγή στον Manager· ο Client τη γράφει στο log και στο αρχείο του (≤10 s)."""
        mark = self.one.process.mark()
        rc, _ = self.cli("volume", percent)
        seen = self.one.process.wait_for(RECEIVED.format(percent), since=mark, timeout=15)
        return rc == 0 and seen is not None and self.client_file() == percent, \
            f"ο Client έλαβε {percent}% και το αποθήκευσε"

    def measure(self, percent: int, *, talk: float = 2.5) -> tuple[bool, str]:
        """Ανακοίνωση· στα Windows η κύρια ένταση = percent όσο διαρκεί και μετά επιστρέφει."""
        if not self.volume.available:
            self.announce(talk)
            self.skips += 1
            return True, f"SKIP μέτρησης ({self.volume.reason}): η ανακοίνωση έγινε κανονικά"
        self.volume.set(USER_VOLUME)
        if not self.m.command("announce", "Ανακοίνωση σε"):
            raise RuntimeError("Η εντολή announce δεν απάντησε")
        during = self.volume.wait(percent / 100, START_SECONDS + 2)
        level = self.volume.get()
        time.sleep(talk)
        if not self.m.command("announce stop", "Λήξη ανακοίνωσης"):
            raise RuntimeError("Η εντολή announce stop δεν απάντησε")
        after = self.volume.wait(USER_VOLUME, 10)
        return during and after, (f"κατά την ανακοίνωση {level:.2f} (αναμενόταν {percent / 100:.2f}), "
                                  f"μετά {self.volume.get():.2f} (αναμενόταν {USER_VOLUME:.2f})")

    def announce(self, talk: float) -> None:
        if not self.m.command("announce", "Ανακοίνωση σε"):
            raise RuntimeError("Η εντολή announce δεν απάντησε")
        time.sleep(START_SECONDS + talk)
        if not self.m.command("announce stop", "Λήξη ανακοίνωσης"):
            raise RuntimeError("Η εντολή announce stop δεν απάντησε")
        time.sleep(5)

    # -------------------------------------------------------------- βήματα
    def s01(self):
        ok = self.m.create_identity()
        self.m.start()
        rc, output = self.cli("volume")
        return ok and rc == 0 and "95%" in output, "Manager με δοκιμαστικό τόνο· προεπιλογή 95%"

    def s02(self):
        mark = self.m.director.mark()
        code = self.one.enroll(self.m.cert)
        approved = code == 0 and wait_approved(self.m.director, ROOM, self.one.name,
                                               since=mark) is not None
        self.start_client()
        return approved, f"{self.one.name} εγκρίθηκε και συνδέθηκε (χωρίς --announcement-volume)"

    def s03(self):
        ok, detail = self.measure(95)
        return ok, "πρώτη ανακοίνωση με την προεπιλογή 95%: " + detail

    def s04(self):
        return self.set_volume(60)

    def s05(self):
        ok, detail = self.measure(60)
        return ok, "ανακοίνωση με 60%: " + detail

    def s06(self):
        """Αλλαγή στη μέση ανακοίνωσης: ισχύει από την επόμενη."""
        if not self.volume.available:
            self.m.command("announce", "Ανακοίνωση σε")
            ok, _ = self.set_volume(80)
            time.sleep(1)
            self.m.command("announce stop", "Λήξη ανακοίνωσης")
            time.sleep(5)
            self.skips += 1
            return ok, "SKIP μέτρησης (όχι Windows/pycaw): η τιμή 80% έφτασε στη μέση ανακοίνωσης"
        self.volume.set(USER_VOLUME)
        self.m.command("announce", "Ανακοίνωση σε")
        during = self.volume.wait(0.60, START_SECONDS + 2)
        received, _ = self.set_volume(80)
        still = self.volume.wait(0.60, 1) and abs((self.volume.get() or 0) - 0.60) < 0.02
        self.m.command("announce stop", "Λήξη ανακοίνωσης")
        back = self.volume.wait(USER_VOLUME, 10)
        return during and received and still and back, \
            f"έμεινε 60% μέχρι το τέλος παρά την αλλαγή σε 80%, μετά {self.volume.get():.2f}"

    def s07(self):
        ok, detail = self.measure(80)
        return ok, "η επόμενη ανακοίνωση με 80%: " + detail

    def s08(self):
        before = self.client_file()
        rc, output = self.cli("volume", 30)
        rc2, now = self.cli("volume")
        return rc == 2 and "80%" in now and before == 80, \
            "30% απορρίφθηκε (όριο 40–100%), έμεινε 80%"

    def s09(self):
        """Ο Client κρατά την τιμή μετά από επανεκκίνηση, ακόμη και πριν ξαναμιλήσει ο Manager."""
        self.one.stop()
        kept = self.client_file() == 80
        self.start_client()
        ok, detail = self.measure(80)
        return kept and ok, "μετά την επανεκκίνηση του Client: " + detail

    def s10(self):
        """Επανεκκίνηση Manager: νέα σύνδεση, ίδια τιμή από το sounds.json."""
        self.m.stop()
        self.cli("volume", 70)          # αλλαγή με τον Manager κλειστό
        mark = self.one.process.mark()
        self.m.start()
        seen = self.one.process.wait_for(RECEIVED.format(70), since=mark, timeout=60)
        return seen is not None and self.client_file() == 70, \
            "ο Manager ξεκίνησε με 70% και ο Client το έλαβε στη νέα σύνδεση"

    def s11(self):
        good = self.one.process.seen("Traceback") is False
        alive = self.one.process.proc.poll() is None
        return good and alive, "ο Client έμεινε συνδεδεμένος, χωρίς σφάλματα"

    def run(self) -> int:
        steps = [
            ("Manager με προεπιλογή 95%", self.s01),
            ("Client εγκεκριμένος και συνδεδεμένος", self.s02),
            ("Ανακοίνωση με 95% και επαναφορά της έντασης", self.s03),
            ("Αλλαγή σε 60% στον Manager: ο Client τη λαμβάνει", self.s04),
            ("Ανακοίνωση με 60%", self.s05),
            ("Αλλαγή στη μέση ανακοίνωσης: ισχύει από την επόμενη", self.s06),
            ("Η επόμενη ανακοίνωση με 80%", self.s07),
            ("Τιμή εκτός ορίων απορρίπτεται", self.s08),
            ("Ο Client θυμάται την ένταση μετά από επανεκκίνηση", self.s09),
            ("Επανεκκίνηση Manager: ο Client παίρνει την αποθηκευμένη τιμή", self.s10),
            ("Ο Client έμεινε σταθερός", self.s11),
        ]
        try:
            for title, function in steps:
                self.step(title, function)
        finally:
            self.one.stop()
            self.m.stop()
            self.volume.restore_user_volume()
        passed = sum(1 for _, state, _ in self.results if state in ("PASS", "SKIP"))
        skipped = sum(1 for _, state, _ in self.results if state == "SKIP")
        print(f"\nΣΥΝΟΛΟ: {passed}/{TOTAL} PASS" + (f" ({skipped} με SKIP μέτρησης)" if skipped else ""),
              flush=True)
        return 0 if passed == TOTAL else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keep", action="store_true", help="κράτα τον προσωρινό φάκελο")
    args = parser.parse_args()
    root = Path(tempfile.mkdtemp(prefix="sch-intercom-volume-"))
    print(f"Προσωρινός φάκελος: {root}", flush=True)
    try:
        return LiveTest(root).run()
    finally:
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    sys.exit(main())
