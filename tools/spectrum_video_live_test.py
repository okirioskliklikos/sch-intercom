"""Αυτόματη πραγματική δοκιμή: Εφέ φάσματος σεναρίων ως βίντεο του Manager (PR 124).

Φτιάχνει πραγματικά βίντεο με τον ίδιο τρόπο που τα φτιάχνει ο Manager (ξεχωριστή διεργασία
χαμηλής προτεραιότητας, FFmpeg/PyAV, VP9 με διαφάνεια) και τα παίζει στην πραγματική σκηνή
σεναρίου (QPainter), όπως ο Client:

1. Το FFmpeg του πακέτου έχει κωδικοποιητή libvpx-vp9.
2. «Κόκκινο-πορτοκαλί · Υψηλή» φτιάχνεται σε ≤ 180 s (τυπώνει χρόνο).
3. Το αρχείο: WebM VP9 με διαφάνεια, 480×480, 300 καρέ, 12 s.
4. Μέγεθος ≤ 15 MB (τυπώνει).
5. Το loop κλείνει: το 1ο καρέ του αρχείου ≈ το καρέ στα 12 s (χωρίς «πήδημα»).
6. «Δικό σας χρώμα» (#0E7490 · Μεσαία): φτιάχνεται και έχει το χρώμα.
7. Manager: σενάριο με εφέ → λείπει → SpectrumMaker το φτιάχνει → μπαίνει στο βήμα και στον
   κατάλογο των Clients ως κινούμενη εικόνα.
8. Αποκωδικοποίηση όλου του loop: ms ανά καρέ (τυπώνει, όριο 40 ms = 25 fps).
9. Σκηνή 1440×810 (παράθυρο σεναρίου σε οθόνη 1920): παίζει 6 s σε πραγματικό χρόνο,
   ≥ 80 % των καρέ· τυπώνει CPU της διεργασίας (ως % του συστήματος).
10. Ζωντανή ανακοίνωση: το εφέ συνεχίζει να παίζει (απόφαση 16/12/2026).

Μόνο προσωρινός φάκελος, χωρίς ήχο και δίκτυο. Διάρκεια περίπου 2–4 λεπτά.

    Windows:  powershell -ExecutionPolicy Bypass -File tools\\spectrum_video_live_test.ps1
    Linux:    tools/spectrum_video_live_test.sh
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys
import tempfile
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TOTAL = 10
MAX_RENDER_S = 180.0
MAX_BYTES = 15 * 1024 * 1024
MAX_DECODE_MS = 40.0
PLAY_SECONDS = 6.0


class LiveTest:
    def __init__(self, base: Path):
        self.base = base
        self.results: list[bool] = []
        self.alarm = base / "alarm.webm"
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

    # ---------------------------------------------------------------------- βήματα
    def s1_encoder(self):
        import av
        av.codec.Codec("libvpx-vp9", "w")
        return True, f"PyAV {av.__version__}"

    def s2_render(self):
        from director.spectrum_video import run_render
        started = time.monotonic()
        run_render("s1-alarm-high", self.alarm)
        seconds = time.monotonic() - started
        return seconds <= MAX_RENDER_S, f"{seconds:.0f} s (όριο {MAX_RENDER_S:.0f})"

    def s3_format(self):
        from shared.anim_decode import scan
        info = scan(self.alarm)
        ok = (info.fmt == "webm" and info.codec == "vp9" and info.has_alpha
              and (info.width, info.height) == (480, 480) and info.frames == 300
              and abs(info.duration - 12.0) < 0.05)
        return ok, (f"{info.codec}, {info.width}×{info.height}, {info.frames} καρέ, "
                    f"{info.duration:.2f} s, διαφάνεια {'ναι' if info.has_alpha else 'όχι'}")

    def s4_size(self):
        size = self.alarm.stat().st_size
        return size <= MAX_BYTES, f"{size / 1024 / 1024:.1f} MB (όριο 15)"

    def s5_loop(self):
        import numpy as np
        from director import spectrum_video as sv
        from shared.anim_decode import iter_frames
        first = next(iter(iter_frames(self.alarm))).rgba.astype(float)
        renderer = sv.Renderer(sv.parse_key("s1-alarm-high"))
        again = renderer.frame(sv.LOOP).astype(float)        # το καρέ μετά το τελευταίο
        before = renderer.frame(sv.LOOP - 1 / sv.FPS).astype(float)

        def premult(image):
            return image[..., :3] * image[..., 3:4] / 255.0
        seam = float(np.abs(premult(first) - premult(again)).mean())
        step = float(np.abs(premult(before) - premult(again)).mean())
        # Η ραφή μοιάζει με αλλαγή ενός καρέ (απώλεια συμπίεσης), όχι με «πήδημα».
        return seam <= max(4.0, step * 1.5), f"διαφορά ραφής {seam:.2f}, ενός καρέ {step:.2f}"

    def s6_custom(self):
        from director.spectrum_video import run_render
        from shared.anim_decode import iter_frames
        out = self.base / "teal.webm"
        started = time.monotonic()
        run_render("s1-custom-0e7490-mid", out)
        seconds = time.monotonic() - started
        frame = next(iter(iter_frames(out))).rgba
        solid = frame[frame[..., 3] > 160][:, :3].astype(float).mean(axis=0)
        ok = solid[1] > solid[0] + 30 and solid[2] > solid[0] + 30
        return ok, (f"{seconds:.0f} s, {out.stat().st_size / 1024 / 1024:.1f} MB, μέσο χρώμα "
                    f"#{int(solid[0]):02x}{int(solid[1]):02x}{int(solid[2]):02x}")

    def s7_manager(self):
        from director.scenarios import ScenarioStore
        from director.spectrum_video import SpectrumMaker
        store = ScenarioStore(self.base / "scenarios")
        requests = []
        store.on_spectra = lambda: requests.append(1)
        saved = store.save_scenario({"name": "Εκκένωση", "steps": [
            {"type": "spectrum", "start": "run", "area": [1, 0, 2, 2], "size": 80,
             "palette": "alarm", "intensity": "high"}]})
        if store.missing_spectra() != {"s1-alarm-high"} or not requests:
            return False, "δεν φάνηκε ότι λείπει"

        def reuse(key, out, **_kwargs):          # το βίντεο του βήματος 2: ίδια διεργασία, ίδιο αρχείο
            shutil.copyfile(self.alarm, out)
        logs = []
        made = SpectrumMaker(store, log=logs.append, render=reuse).run_once()
        step = store.get(saved["id"])["steps"][0]
        catalog, _rev = store.catalog("C2627-Γ1")
        entry = catalog["files"].get(step.get("file"), {})
        ok = made == 1 and entry.get("kind") == "anim" and not store.missing_spectra()
        self.store, self.sha = store, step.get("file")
        return ok, logs[-1] if logs else ""

    def s8_decode(self):
        from shared.anim_decode import iter_frames
        cpu0 = time.process_time()
        count = sum(1 for _ in iter_frames(self.alarm))
        ms = (time.process_time() - cpu0) / count * 1000
        return ms <= MAX_DECODE_MS, (f"{ms:.1f} ms/καρέ CPU ({ms * 25 / 10:.0f}% ενός πυρήνα "
                                     f"στα 25 fps)")

    def s9_play(self):
        from PySide6.QtWidgets import QApplication
        from shared import scenario as sc
        from shared.ui.scenario_stage import ScenarioStage
        self.app = QApplication.instance() or QApplication([])
        stage = ScenarioStage()
        stage.resize(1440, 810)
        stage.show()
        step = sc.check_step({"type": "spectrum", "start": "run", "area": [1, 0, 2, 2],
                              "size": 100, "palette": "alarm", "intensity": "high",
                              "file": self.sha})
        stage.show_step(1, step, self.store.file_path(self.sha), instant=True)
        self.stage = stage
        item = stage.items[0]
        frames, cpu = self.play(item, PLAY_SECONDS)
        expected = PLAY_SECONDS * 25
        self.item = item
        return frames >= 0.8 * expected, (f"{frames}/{expected:.0f} καρέ, CPU διεργασίας "
                                          f"{cpu:.1f}% του συστήματος")

    def play(self, item, seconds: float) -> tuple[int, float]:
        shown = set()
        cpu0, wall0 = time.process_time(), time.perf_counter()
        end = wall0 + seconds
        while time.perf_counter() < end:
            self.app.processEvents()
            if item.frame is not None:
                shown.add((item.frame.loop, item.frame.index))
            time.sleep(0.004)
        cpu = (time.process_time() - cpu0) / (time.perf_counter() - wall0) * 100
        return len(shown), cpu / (os.cpu_count() or 1)

    def s10_announcement(self):
        self.stage.hide_spectrum(True)
        frames, _cpu = self.play(self.item, 2.0)
        alpha = self.item.opacity(self.stage.now())
        self.stage.hide_spectrum(False)
        self.stage.release()
        self.stage.close()
        return frames >= 40 and alpha == 1.0, f"{frames} καρέ σε 2 s, διαφάνεια {alpha:.1f}"

    def run(self) -> int:
        self.step("FFmpeg με κωδικοποιητή libvpx-vp9", self.s1_encoder)
        self.step("Βίντεο «Κόκκινο-πορτοκαλί · Υψηλή» σε ξεχωριστή διεργασία", self.s2_render)
        self.step("WebM VP9 με διαφάνεια, 480×480, 300 καρέ, 12 s", self.s3_format)
        self.step("Μέγεθος αρχείου", self.s4_size)
        self.step("Το loop κλείνει χωρίς πήδημα", self.s5_loop)
        self.step("Δικό σας χρώμα #0E7490 · Μεσαία", self.s6_custom)
        self.step("Manager: λείπει → φτιάχνεται → μπαίνει στο βήμα και στον κατάλογο",
                  self.s7_manager)
        self.step("Αποκωδικοποίηση του loop", self.s8_decode)
        self.step("Αναπαραγωγή στη σκηνή 1440×810 για 6 s", self.s9_play)
        self.step("Ζωντανή ανακοίνωση: το εφέ συνεχίζει να παίζει", self.s10_announcement)
        passed = sum(self.results)
        print(f"\nΣύνολο: {passed}/{TOTAL} PASS", flush=True)
        return 0 if passed == TOTAL else 1


def main() -> int:
    from shared.ui.offscreen import use_offscreen
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY") \
            and sys.platform.startswith("linux"):
        use_offscreen()
    from PySide6.QtWidgets import QApplication
    _app = QApplication.instance() or QApplication([])    # για QPainter (καρέ σύγκρισης, σκηνή)
    with tempfile.TemporaryDirectory(prefix="spectrum-live-") as folder:
        return LiveTest(Path(folder)).run()


if __name__ == "__main__":
    sys.exit(main())
