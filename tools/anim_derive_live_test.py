"""Αυτόματη πραγματική δοκιμή: μικρότερα αντίγραφα κινούμενων εικόνων στον Client (§3.5).

Χρησιμοποιεί τον πραγματικό ``ScenarioCache`` του Client και τον ``Deriver`` σε προσωρινό
φάκελο, με σκηνή στο μέγεθος του παραθύρου σεναρίου αυτής της οθόνης (ή 1024×576):

1. FFmpeg: κωδικοποιητές libvpx-vp9 και gif, φίλτρα palettegen/paletteuse.
2. WebM (συνθετικό ή ``--file``) σε μία περιοχή: φτιάχνεται αντίγραφο στο παρασκήνιο.
3. Το αντίγραφο: ίδια καρέ, ίδιοι χρόνοι, διαφάνεια, λιγότερα bytes.
4. Η αναπαραγωγή παίρνει το αντίγραφο· ταχύτητα αποκωδικοποίησης αρχικού/αντιγράφου.
5. Ανακοίνωση στη μέση: διακοπή χωρίς μισό αρχείο, συνέχεια μετά.
6. Μεγαλύτερη περιοχή σε νέα έκδοση σεναρίου: το αντίγραφο αντικαθίσταται.
7. Το αρχείο φεύγει από τα σενάρια: φεύγει και το αντίγραφο.
8. GIF: αντίγραφο GIF με ίδιους χρόνους και διαφάνεια.

    Windows:  powershell -ExecutionPolicy Bypass -File tools\\anim_derive_live_test.ps1 [-File bear.webm]
    Linux:    tools/anim_derive_live_test.sh [--file bear.webm]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TOTAL = 8


def durations(path: Path) -> list[float]:
    from shared.anim_decode import iter_frames
    return [round(frame.duration, 3) for frame in iter_frames(path)]


def decode_fps(path: Path, seconds: float = 2.0) -> float:
    from shared.anim_decode import iter_frames
    count, start = 0, time.perf_counter()
    while time.perf_counter() - start < seconds:
        for _frame in iter_frames(path):
            count += 1
            if time.perf_counter() - start >= seconds:
                break
    return count / (time.perf_counter() - start)


class LiveTest:
    def __init__(self, base: Path, file: Path | None):
        self.base = base
        self.file = file
        self.results: list[bool] = []
        self.cache = None
        self.deriver = None
        self.busy = threading.Event()
        self.source = None
        self.sha = ""
        self.ext = "webm"
        self.stage = (1024, 576)

    def step(self, name: str, action) -> None:
        try:
            outcome = action()
            ok, detail = outcome if isinstance(outcome, tuple) else (bool(outcome), "")
        except Exception as exc:  # noqa: BLE001 — η δοκιμή αναφέρει, δεν κρύβει
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        self.results.append(ok)
        print(f"{'PASS' if ok else 'FAIL'} {len(self.results):02d}/{TOTAL}: {name}"
              + (f" — {detail}" if detail else ""), flush=True)

    def save(self, steps: list, files: dict | None = None) -> None:
        if files is None:
            files = {self.sha: {"kind": "anim", "ext": self.ext,
                                "size": self.source.stat().st_size}}
        data = json.dumps({"v": 1, "files": files,
                           "scenarios": [{"id": "s1", "name": "Δοκιμή", "steps": steps}]},
                          ensure_ascii=False).encode("utf-8")
        self.cache.save_catalog(data, hashlib.sha256(data).hexdigest())
        self.cache.files_dir.mkdir(parents=True, exist_ok=True)
        target = self.cache.path(self.sha, self.ext)
        if not target.exists():
            shutil.copy(self.source, target)

    def anim_step(self, area) -> dict:
        return {"type": "anim", "file": self.sha, "area": area, "size": 100,
                "halign": "center", "valign": "middle"}

    def derived(self) -> list[Path]:
        folder = self.cache.derived_dir
        return sorted(folder.iterdir()) if folder.is_dir() else []

    # -- βήματα --------------------------------------------------------------------------------
    def s1_ffmpeg(self):
        import av
        for name in ("libvpx-vp9", "gif"):
            av.codec.Codec(name, "w")
        graph = av.filter.Graph()
        graph.add("palettegen")
        graph.add("paletteuse")
        return True, f"PyAV {av.__version__}"

    def s2_make(self):
        from client.anim_derive import Deriver
        from client.scenario_media import ScenarioCache
        from shared.anim_selftest import make_webm
        self.source = self.file or make_webm(self.base / "κίνηση.webm", 960, 540, 75, 25)
        self.sha = hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.cache = ScenarioCache(self.base / "scenarios")
        self.save([self.anim_step([0, 0, 0, 0])])
        self.deriver = Deriver(self.cache, busy=self.busy.is_set,
                               log=lambda s: print("   " + s, flush=True)).start()
        start = time.monotonic()
        self.deriver.set_stage(*self.stage)
        ok = self.deriver.idle.wait(300) and bool(self.deriver.made)
        return ok, f"σκηνή {self.stage[0]}×{self.stage[1]}, {time.monotonic() - start:.1f} s"

    def s3_compare(self):
        from shared.anim_decode import scan
        copy = self.deriver.made[-1]
        a, b = scan(self.source), scan(copy)
        same_time = durations(self.source) == durations(copy)
        ok = a.frames == b.frames and same_time and (b.has_alpha or not a.has_alpha) \
            and copy.stat().st_size < self.source.stat().st_size
        return ok, (f"{a.width}×{a.height} → {b.width}×{b.height}, καρέ {a.frames}/{b.frames}, "
                    f"ίδιοι χρόνοι={same_time}, διαφάνεια={b.has_alpha}, bytes "
                    f"{self.source.stat().st_size} → {copy.stat().st_size} "
                    f"({100 * copy.stat().st_size / self.source.stat().st_size:.0f} %)")

    def s4_playback(self):
        chosen = self.cache.file_for(self.sha)
        ok = chosen is not None and chosen.parent == self.cache.derived_dir
        big, small = decode_fps(self.source), decode_fps(chosen)
        return ok, f"παίζει {chosen.name[-20:]}, αποκωδικοποίηση {big:.0f} → {small:.0f} fps"

    def s5_cancel(self):
        for path in self.derived():
            path.unlink()
        from shared import anim_derive
        real = anim_derive.iter_frames

        def slow(*args, **kw):
            for frame in real(*args, **kw):
                time.sleep(0.02)
                yield frame
        anim_derive.iter_frames = slow
        try:
            before = self.deriver.cancelled
            self.deriver.trigger()
            time.sleep(0.6)
            self.busy.set()                                 # ξεκίνησε ανακοίνωση
            cancelled = self._wait(lambda: self.deriver.cancelled > before, 30)
            time.sleep(0.3)
            leftovers = [p.name for p in self.derived()]
            self.busy.clear()                               # τέλος ανακοίνωσης
        finally:
            anim_derive.iter_frames = real
        done = self.deriver.idle.wait(300) and self.cache.file_for(self.sha).parent == \
            self.cache.derived_dir
        return cancelled and not leftovers and done, \
            f"διακόπηκε={cancelled}, αρχεία στη διακοπή={leftovers}, ολοκληρώθηκε μετά={done}"

    def s6_bigger(self):
        old = self.cache.file_for(self.sha)
        self.save([self.anim_step([0, 0, 1, 1])])
        self.deriver.trigger()
        done = self.deriver.idle.wait(300)
        new = self.cache.file_for(self.sha)
        names = [p.name for p in self.derived()]
        ok = done and not old.exists() and new != old and len(names) <= 1
        return ok, f"{old.name.split('-')[-1]} → {new.name.split('-')[-1]}"

    def s7_removed(self):
        self.save([], files={})
        self.cache.remove_unused()
        left = [p.name for p in self.derived()]
        return not left, "δεν έμεινε αντίγραφο" if not left else f"έμειναν {left}"

    def s8_gif(self):
        from shared.anim_decode import scan
        from shared.anim_derive import derive
        from shared.anim_selftest import make_gif
        source = make_gif(self.base / "κίνηση.gif", [10, 20, 5, 30] * 10, 600, 400)
        made = derive(source, self.base / "μικρό.gif", (300, 200))
        info = scan(made.path)
        ok = durations(source) == durations(made.path) and info.has_alpha \
            and made.size < source.stat().st_size
        return ok, f"{info.width}×{info.height}, {info.frames} καρέ, bytes " \
                   f"{source.stat().st_size} → {made.size}"

    @staticmethod
    def _wait(predicate, seconds: float) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if predicate():
                return True
            time.sleep(0.02)
        return predicate()

    def run(self) -> int:
        try:
            from PySide6.QtWidgets import QApplication
            from shared.ui.scenario_stage import window_size
            app = QApplication.instance() or QApplication([])
            screen = app.primaryScreen()
            if screen is not None and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
                area = screen.availableGeometry()
                w, h = window_size(area.width(), area.height())
                ratio = screen.devicePixelRatio()
                self.stage = (round(w * ratio), round(h * ratio))
        except Exception:  # noqa: BLE001
            pass
        steps = [("FFmpeg: κωδικοποιητές και φίλτρα", self.s1_ffmpeg),
                 ("Αντίγραφο στο παρασκήνιο", self.s2_make),
                 ("Ίδια καρέ, χρόνοι, διαφάνεια, λιγότερα bytes", self.s3_compare),
                 ("Η αναπαραγωγή παίρνει το αντίγραφο", self.s4_playback),
                 ("Ανακοίνωση στη μέση: διακοπή και συνέχεια", self.s5_cancel),
                 ("Μεγαλύτερη περιοχή: αντικατάσταση", self.s6_bigger),
                 ("Φεύγει μαζί με το αρχικό", self.s7_removed),
                 ("GIF", self.s8_gif)]
        for index, (name, action) in enumerate(steps):
            if index >= 2 and (self.deriver is None or not self.deriver.made) and index < 7:
                self.step(name, lambda: (False, "δεν φτιάχτηκε αντίγραφο στο βήμα 2"))
            else:
                self.step(name, action)
        if self.deriver is not None:
            self.deriver.stop()
        passed = sum(self.results)
        print(f"ΣΥΝΟΛΟ: {passed}/{TOTAL} PASS", flush=True)
        return 0 if passed == TOTAL else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--file", type=Path, help="πραγματικό WebM, π.χ. bear.webm")
    args = parser.parse_args()
    base = Path(tempfile.mkdtemp(prefix="anim-derive-"))
    try:
        return LiveTest(base, args.file.resolve() if args.file else None).run()
    finally:
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
