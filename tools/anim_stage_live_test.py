"""Αυτόματη πραγματική δοκιμή: κινούμενες εικόνες στην πραγματική σκηνή σεναρίου (QPainter).

Ανοίγει τη ``ScenarioStage`` (ίδια σε Client, Προεπισκόπηση, Ζωντανή προβολή) σε παράθυρο
1024×576 και παίζει σε πραγματικό χρόνο, με το ρολόι και τον timer της σκηνής (30 Hz):

1. Παράθυρο σκηνής και Qt.
2. WebM με διαφάνεια σε όλη τη σκηνή για 6 s: ≥ 80% των αναμενόμενων καρέ, ≤ 2 καθυστερήσεις.
3. GIF + WebM + κείμενο + Εφέ φάσματος μαζί για 6 s: ≤ 2 καθυστερήσεις ανά κινούμενη·
   τυπώνει CPU της διεργασίας (ως % του συστήματος).
4. Ζωντανή ανακοίνωση (η σκηνή στενεύει): ο player συνεχίζει, χωρίς να μικρύνει το μέγεθος
   αποκωδικοποίησης.
5. Διακοπή σεναρίου (``reset``): όλα τα νήματα αποκωδικοποίησης τερματίζουν μέσα σε 1 s.
6. Αρχείο που δεν παίζει: φαίνεται το πρώτο καρέ, χωρίς σφάλμα στη σκηνή.

Χωρίς ``--file`` χρησιμοποιείται συνθετικό WebM 960×528 (αισιόδοξο)· με ``--file bear.webm``
το πραγματικό αρχείο. Μόνο προσωρινός φάκελος, χωρίς ήχο και δίκτυο.

    Windows:  powershell -ExecutionPolicy Bypass -File tools\\anim_stage_live_test.ps1 [-File bear.webm]
    Linux:    tools/anim_stage_live_test.sh [--file bear.webm]
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import tempfile
import threading
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TOTAL = 6
SECONDS = 6.0
TICK_HZ = 30
MAX_LATE = 2


def anim_step(area, size=100):
    return {"type": "anim", "file": "x", "area": area, "size": size, "halign": "center",
            "valign": "middle", "hide": None}


class LiveTest:
    def __init__(self, base: Path, file: Path | None):
        self.base = base
        self.file = file
        self.results: list[bool] = []
        self.stage = None
        self.app = None

    def step(self, name: str, action) -> None:
        try:
            outcome = action()
            ok, detail = outcome if isinstance(outcome, tuple) else (bool(outcome), "")
        except Exception as exc:  # noqa: BLE001 — η δοκιμή αναφέρει, δεν κρύβει
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        self.results.append(ok)
        print(f"{'PASS' if ok else 'FAIL'} {len(self.results):02d}/{TOTAL}: {name}"
              + (f" — {detail}" if detail else ""), flush=True)

    # ------------------------------------------------------------ βοηθητικά
    def run_for(self, seconds: float, items) -> dict:
        """Τρέχει το event loop· μετρά διαφορετικά καρέ ανά item και CPU."""
        shown = {id(i): set() for i in items}
        cpu0, wall0 = time.process_time(), time.perf_counter()
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            self.app.processEvents()
            for item in items:
                if item.frame is not None:
                    shown[id(item)].add((item.frame.loop, item.frame.index))
            time.sleep(0.004)
        cpu = (time.process_time() - cpu0) / (time.perf_counter() - wall0) * 100
        return {"shown": shown, "cpu": cpu / (os.cpu_count() or 1)}

    def wait_ready(self, items, seconds: float = 3.0) -> bool:
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            self.app.processEvents()
            if all(i.frame is not None for i in items):
                return True
            time.sleep(0.005)
        return False

    def media_fps(self, path: Path) -> float:
        from shared.anim_decode import probe
        info = probe(path)
        if info.frames and info.duration:
            return info.frames / info.duration
        from shared.anim_decode import iter_frames
        frames = list(iter_frames(path, (16, 16)))
        return len(frames) / max(1e-6, sum(f.duration for f in frames))

    # ------------------------------------------------------------ βήματα
    def s01_window(self):
        from shared.ui.scenario_stage import ScenarioStage
        from PySide6.QtWidgets import QApplication
        from client.qt_client import setup_application
        self.app = setup_application()
        self.stage = ScenarioStage()
        self.stage.resize(1024, 576)
        self.stage.setWindowTitle("Δοκιμή κινούμενων εικόνων")
        self.stage.show()
        QApplication.processEvents()
        from shared import anim_selftest
        if self.file is None:
            print("(δημιουργία συνθετικού WebM 960×528, 150 καρέ...)", flush=True)
            self.webm = anim_selftest.make_webm(self.base / "960.webm", 960, 528, 150, 25)
        else:
            self.webm = self.file
        self.gif = anim_selftest.make_gif(self.base / "anim.gif", [8, 12, 8, 12] * 4, 240, 160)
        return self.stage.isVisible(), f"{self.stage.width()}×{self.stage.height()}"

    def s02_webm(self):
        stage = self.stage
        stage.reset()
        stage.show_step("v", anim_step([0, 0, 2, 2]), self.webm)
        item = stage.items[-1]
        if not self.wait_ready([item]):
            return False, "δεν ήρθε πρώτο καρέ σε 3 s"
        result = self.run_for(SECONDS, [item])
        expected = int(min(TICK_HZ, self.media_fps(self.webm)) * SECONDS)
        shown = len(result["shown"][id(item)])
        late = item.player.underruns if item.player else -1
        ok = shown >= 0.8 * expected and 0 <= late <= MAX_LATE and not item.failed
        return ok, f"{shown}/{expected} καρέ, μη έτοιμα {late}, αποκωδικοποίηση " \
            f"{item.player_size[0]}×{item.player_size[1]}, CPU {result['cpu']:.1f}% του συστήματος"

    def s03_mixed(self):
        stage = self.stage
        stage.reset()
        stage.show_step("t", {"type": "text", "text": "Άσκηση σεισμού", "area": [0, 0, 0, 2],
                              "halign": "center", "valign": "middle", "size": 200, "hide": None})
        stage.show_step("g", anim_step([1, 0, 2, 0]), self.gif)
        stage.show_step("w", anim_step([1, 1, 2, 1]), self.webm)
        stage.show_step("s", {"type": "spectrum", "area": [1, 2, 2, 2], "size": 80,
                              "halign": "center", "valign": "middle", "hide": None})
        anims = [i for i in stage.items if i.step["type"] == "anim"]
        if not self.wait_ready(anims):
            return False, "δεν ήρθε πρώτο καρέ σε 3 s"
        result = self.run_for(SECONDS, anims)
        late = [i.player.underruns if i.player else -1 for i in anims]
        shown = [len(result["shown"][id(i)]) for i in anims]
        ok = all(0 <= x <= MAX_LATE for x in late) and all(n > 10 for n in shown)
        return ok, f"καρέ GIF/WebM {shown[0]}/{shown[1]}, μη έτοιμα {late}, " \
            f"CPU {result['cpu']:.1f}% του συστήματος ({os.cpu_count()} πυρήνες)"

    def s04_split(self):
        stage = self.stage
        item = next(i for i in stage.items if i.step["type"] == "anim" and i.path == self.webm)
        before = item.player_size
        width = stage.width()
        stage.text_basis = width
        stage.resize(round(width * 0.65), round(576 * 0.65))
        result = self.run_for(2.0, [item])
        after = item.player_size
        stage.text_basis = None
        stage.resize(1024, 576)
        self.app.processEvents()
        ok = after is not None and after[0] >= before[0] * 0.95 and \
            len(result["shown"][id(item)]) > 10 and not item.failed
        return ok, f"αποκωδικοποίηση {before[0]}×{before[1]} → {after[0]}×{after[1]}, " \
            f"{len(result['shown'][id(item)])} καρέ σε 2 s"

    def s05_stop(self):
        from shared.anim_decode import THREAD_NAME
        stage = self.stage
        before = len(stage.players())
        started = time.perf_counter()
        stage.reset()
        while time.perf_counter() - started < 1.0 and any(
                t.name == THREAD_NAME and t.is_alive() for t in threading.enumerate()):
            time.sleep(0.01)
        left = [t for t in threading.enumerate() if t.name == THREAD_NAME and t.is_alive()]
        ms = (time.perf_counter() - started) * 1000
        return before >= 2 and not left, \
            f"{before} players έκλεισαν σε {ms:.0f} ms, νήματα που έμειναν {len(left)}"

    def s06_broken(self):
        from PySide6.QtGui import QImage
        stage = self.stage
        broken = self.base / "παλιό.png"
        image = QImage(120, 80, QImage.Format.Format_ARGB32)
        image.fill(0xFF1D5A99)
        image.save(str(broken), "PNG")
        stage.show_step("b", anim_step([0, 0, 2, 2]), broken)
        item = stage.items[-1]
        self.run_for(1.0, [item])           # μετά το fade-in (0,6 s)
        grab = stage.grab().toImage()
        center = grab.pixelColor(grab.width() // 2, grab.height() // 2).name()
        stage.reset()
        return item.failed and center == "#1d5a99", \
            f"πρώτο καρέ στη σκηνή (χρώμα κέντρου {center})"

    def run(self) -> int:
        for name, action in (
                ("Παράθυρο σκηνής σεναρίου", self.s01_window),
                ("WebM με διαφάνεια σε όλη τη σκηνή, 6 s", self.s02_webm),
                ("GIF + WebM + κείμενο + Εφέ φάσματος μαζί, 6 s", self.s03_mixed),
                ("Ζωντανή ανακοίνωση: η σκηνή στενεύει", self.s04_split),
                ("Διακοπή: τερματισμός νημάτων αποκωδικοποίησης", self.s05_stop),
                ("Αρχείο που δεν παίζει: πρώτο καρέ", self.s06_broken)):
            self.step(name, action)
            if not self.results[-1] and len(self.results) == 1:
                break
        if self.stage is not None:
            self.stage.release()
            self.stage.close()
        passed = sum(self.results)
        print(f"\nΣΥΝΟΛΟ: {passed}/{TOTAL} PASS"
              + (f", {len(self.results) - passed} FAIL" if passed < len(self.results) else "")
              + (f", {TOTAL - len(self.results)} δεν εκτελέστηκαν"
                 if len(self.results) < TOTAL else ""), flush=True)
        return 0 if passed == TOTAL else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--file", type=Path, help="πραγματικό WebM/GIF για τα βήματα 2–4")
    args = parser.parse_args(argv)
    if args.file is not None and not args.file.is_file():
        print(f"Δεν βρέθηκε το {args.file}")
        return 2
    print("Δοκιμή κινούμενων εικόνων στη σκηνή σεναρίου\n", flush=True)
    with tempfile.TemporaryDirectory(prefix="sch-anim-stage-") as tmp:
        return LiveTest(Path(tmp), args.file).run()


if __name__ == "__main__":
    raise SystemExit(main())
