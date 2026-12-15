"""Εφέ φάσματος ως βίντεο του Manager (PR 124, docs/scenarios.md §3.4)."""
from __future__ import annotations

from pathlib import Path
import shutil
import tempfile
import unittest

import numpy as np

from shared import scenario as sc
from shared.anim_selftest import make_webm
from shared.ui.offscreen import use_offscreen

use_offscreen()

from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

from director import spectrum_video as sv  # noqa: E402

SPECTRUM = {"type": "spectrum", "start": "after", "area": [1, 0, 2, 2], "size": 80}


class OptionTests(unittest.TestCase):
    def test_defaults_for_old_steps(self):
        """Παλιό βήμα χωρίς ρυθμίσεις (μπάρες έως 15/12) → Βιολετί, Μεσαία."""
        self.assertEqual(sc.check_spectrum({}), {"palette": "violet", "intensity": "mid"})
        checked = sc.check_step(dict(SPECTRUM))
        self.assertEqual((checked["palette"], checked["intensity"]), ("violet", "mid"))
        self.assertNotIn("file", checked)
        self.assertEqual(sc.spectrum_key(checked), f"s{sc.SPECTRUM_VERSION}-violet-mid")

    def test_custom_color(self):
        step = dict(SPECTRUM, palette="custom", color=" #0E7490 ", intensity="high")
        checked = sc.check_step(step)
        self.assertEqual(checked["color"], "#0e7490")
        self.assertEqual(sc.spectrum_key(checked), "s1-custom-0e7490-high")
        self.assertEqual(sc.spectrum_label(checked), "#0E7490 · Υψηλή")
        self.assertEqual(sv.parse_key("s1-custom-0e7490-high"),
                         {"palette": "custom", "color": "#0e7490", "intensity": "high"})
        # το χρώμα μόνο στο «custom»
        self.assertNotIn("color", sc.check_step(dict(SPECTRUM, palette="alarm", color="#000000")))
        for bad in (None, "0e7490", "#0e749", "red", 5):
            with self.assertRaises(sc.ScenarioError):
                sc.check_step(dict(SPECTRUM, palette="custom", color=bad))

    def test_invalid_options_and_keys(self):
        for bad in ({"palette": "green"}, {"intensity": "max"}):
            with self.assertRaises(sc.ScenarioError):
                sc.check_step(dict(SPECTRUM, **bad))
        for key in ("s1-alarm", "s2-alarm-high", "s1-custom-high", "s1-alarm-0e7490-high",
                    "s1-violet-mid; rm", ""):
            with self.assertRaises(ValueError):
                sv.parse_key(key)
        self.assertEqual(sv.file_name("s1-alarm-high"),
                         "Εφέ φάσματος · Κόκκινο-πορτοκαλί · Υψηλή")

    def test_file_must_be_an_animation(self):
        sha = "a" * 64
        self.assertEqual(sc.check_step(dict(SPECTRUM, file=sha))["file"], sha)
        with self.assertRaises(sc.ScenarioError):
            sc.check_step(dict(SPECTRUM, file=sha), {sha: {"kind": "image"}})
        with self.assertRaises(sc.ScenarioError):
            sc.check_step(dict(SPECTRUM, file="xyz"))


class RendererTests(unittest.TestCase):
    SIZE = 96

    def frame(self, step: dict, t: float) -> np.ndarray:
        return sv.Renderer(step, self.SIZE).frame(t).astype(int)

    def test_loop_is_seamless(self):
        """Χρώματα, κυματισμός, σωματίδια και «τρεμόπαιγμα» κάνουν ακέραιους κύκλους."""
        renderer = sv.Renderer({"palette": "alarm", "intensity": "high"}, self.SIZE)
        start = renderer.frame(0.0).astype(int)
        end = renderer.frame(sv.LOOP).astype(int)
        self.assertLessEqual(np.abs(start[..., 3] - end[..., 3]).max(), 2)
        solid = start[..., 3] > 64                    # χρώμα: όπου φαίνεται (όχι στα σχεδόν διάφανα)
        self.assertLessEqual(np.abs(start[solid] - end[solid]).max(), 8)   # 2/255 στρογγύλευση
        middle = renderer.frame(sv.LOOP / 2).astype(int)
        self.assertGreater(np.abs(start - middle).max(), 50)       # αλλά κινείται
        self.assertEqual(sv.frame_count(), 300)

    def test_transparent_outside_and_center(self):
        image = self.frame({}, 1.0)
        self.assertEqual(image[0, 0, 3], 0)                        # γωνία
        self.assertEqual(image[-1, -1, 3], 0)
        center = image[self.SIZE // 2 - 2:self.SIZE // 2 + 3, self.SIZE // 2 - 2:self.SIZE // 2 + 3]
        self.assertLess(center[..., 3].max(), 40)                  # σβήνουν στο 31 % του κέντρου

    def visible_rgb(self, image: np.ndarray) -> np.ndarray:
        mask = image[..., 3] > 128
        return image[mask][:, :3].mean(axis=0)

    def test_palettes(self):
        violet = self.visible_rgb(self.frame({"palette": "violet"}, 1.0))
        self.assertGreater(violet[2], violet[1] + 60)              # μπλε > πράσινο: μωβ
        alarm = self.visible_rgb(self.frame({"palette": "alarm"}, 1.0))
        self.assertGreater(alarm[0], alarm[2] + 80)                # κόκκινο/πορτοκαλί
        teal = self.visible_rgb(self.frame({"palette": "custom", "color": "#0e7490"}, 1.0))
        self.assertGreater(teal[2], teal[0] + 40)
        self.assertGreater(teal[1], teal[0] + 40)

    def test_intensity_changes_wave_size(self):
        def outside(intensity: str) -> int:
            renderer = sv.Renderer({"intensity": intensity}, self.SIZE)
            total = 0
            for t in (0.0, 0.3, 0.7):
                image = renderer.frame(t)
                yy, xx = np.mgrid[:self.SIZE, :self.SIZE]
                radius = np.hypot(xx - self.SIZE / 2, yy - self.SIZE / 2)
                ring = renderer.pp.RADIUS * renderer.scale
                total += int(((image[..., 3] > 20) & (radius > ring + 3)).sum())
            return total
        low, mid, high = outside("low"), outside("mid"), outside("high")
        self.assertLess(low, mid)
        self.assertLess(mid, high)


def fake_spectrum(path: Path, frames: int = 6) -> Path:
    return make_webm(path, 64, 64, frames)


class StoreTests(unittest.TestCase):
    def setUp(self):
        from director.scenarios import ScenarioStore
        from director.sounds import SoundStore
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.store = ScenarioStore(self.dir / "scenarios", SoundStore(self.dir / "sounds"))
        self.calls = 0

        def called():
            self.calls += 1
        self.store.on_spectra = called

    def save(self, **options) -> dict:
        return self.store.save_scenario({"name": "Συναγερμός",
                                         "steps": [dict(SPECTRUM, **options)]})

    def test_missing_then_attached_everywhere(self):
        saved = self.save(palette="alarm", intensity="high")
        self.assertNotIn("file", saved["steps"][0])
        self.assertEqual(self.store.missing_spectra(), {"s1-alarm-high"})
        self.assertEqual(self.calls, 1)
        other = self.store.save_scenario({"name": "Άλλο",
                                          "steps": [dict(SPECTRUM, palette="alarm",
                                                         intensity="high")]})
        sha = self.store.add_spectrum("s1-alarm-high", fake_spectrum(self.dir / "f.webm"))
        self.assertEqual(self.store.missing_spectra(), set())
        for scenario_id in (saved["id"], other["id"]):
            self.assertEqual(self.store.get(scenario_id)["steps"][0]["file"], sha)
        entry = self.store.doc()["files"][sha]
        self.assertEqual((entry["kind"], entry["gen"]), ("anim", "s1-alarm-high"))
        self.assertEqual(entry["name"], "Εφέ φάσματος · Κόκκινο-πορτοκαλί · Υψηλή")
        self.assertTrue(self.store.file_path(sha).is_file())
        # Ο κατάλογος των Clients έχει το αρχείο όπως κάθε κινούμενη εικόνα.
        catalog, _rev = self.store.catalog("C2526-Γ1")
        self.assertEqual(catalog["files"][sha]["kind"], "anim")
        self.assertEqual(catalog["scenarios"][0]["steps"][0]["file"], sha)
        self.assertNotIn("gen", catalog["files"][sha])

    def test_changed_options_drop_old_video(self):
        saved = self.save()
        sha = self.store.add_spectrum("s1-violet-mid", fake_spectrum(self.dir / "f.webm"))
        step = dict(self.store.get(saved["id"])["steps"][0], intensity="low")
        changed = self.store.save_scenario(dict(saved, steps=[step]))
        self.assertNotIn("file", changed["steps"][0])                # το παλιό δεν ταιριάζει
        self.assertNotIn(sha, self.store.doc()["files"])              # και σβήνεται
        self.assertEqual(self.store.missing_spectra(), {"s1-violet-low"})
        self.assertTrue(self.store.spectrum_ready({"palette": "violet", "intensity": "mid"})
                        is False)

    def test_preview_of_unsaved_step_uses_ready_video(self):
        self.save(palette="alarm")
        sha = self.store.add_spectrum("s1-alarm-mid", fake_spectrum(self.dir / "f.webm"))
        item = self.store.preview_item({"steps": [sc.check_step(dict(SPECTRUM,
                                                                     palette="alarm"))]})
        self.assertEqual(item["steps"][0]["file"], sha)
        self.assertTrue(self.store.spectrum_ready({"palette": "alarm"}))

    def test_unsaved_step_is_made_for_preview(self):
        """Review 16/12: ο επεξεργαστής ζητά το βίντεο πριν από την αποθήκευση."""
        step = sc.check_step(dict(SPECTRUM, palette="alarm", intensity="low"))
        self.assertFalse(self.store.request_spectrum(step))
        self.assertEqual(self.calls, 1)
        self.assertFalse(self.store.request_spectrum(step))
        self.assertEqual(self.calls, 1)                           # μία φορά ανά κλειδί
        self.assertEqual(self.store.missing_spectra(), {"s1-alarm-low"})
        sha = self.store.add_spectrum("s1-alarm-low", fake_spectrum(self.dir / "f.webm"))
        self.assertIn(sha, self.store.doc()["files"])             # κρατιέται χωρίς βήμα
        self.assertTrue(self.store.request_spectrum(step))
        self.assertEqual(self.store.missing_spectra(), set())
        item = self.store.preview_item({"steps": [step]})
        self.assertEqual(item["steps"][0]["file"], sha)
        self.save(palette="violet")                               # άλλη αποθήκευση: μένει
        self.assertIn(sha, self.store.doc()["files"])
        saved = self.store.save_scenario({"name": "Νέο", "steps": [step]})
        self.assertEqual(saved["steps"][0]["file"], sha)

    def test_draft_videos_are_limited(self):
        from director.scenarios import DRAFTS
        shas = []
        for i, intensity in enumerate(["low", "mid", "high"] * 3):
            color = f"#00000{i}"
            step = {"palette": "custom", "color": color, "intensity": intensity}
            self.store.request_spectrum(step)
            shas.append(self.store.add_spectrum(sc.spectrum_key(step),
                                                fake_spectrum(self.dir / f"{i}.webm", 4 + i)))
        files = self.store.doc()["files"]
        self.assertEqual(sum(sha in files for sha in shas), DRAFTS)
        self.assertTrue(all(sha in files for sha in shas[-DRAFTS:]))

    def test_video_without_steps_is_not_kept(self):
        sha = self.store.add_spectrum("s1-alarm-low", fake_spectrum(self.dir / "f.webm"))
        self.assertNotIn(sha, self.store.doc()["files"])

    def test_export_import_keeps_video(self):
        saved = self.save(palette="custom", color="#0e7490")
        key = "s1-custom-0e7490-mid"
        sha = self.store.add_spectrum(key, fake_spectrum(self.dir / "f.webm"))
        out = self.store.export(saved["id"], self.dir / "x.sics")
        from director.scenarios import ScenarioStore
        from director.sounds import SoundStore
        other = ScenarioStore(self.dir / "other", SoundStore(self.dir / "s2"))
        imported = other.import_file(out)
        self.assertEqual(imported["steps"][0]["file"], sha)
        self.assertEqual(other.doc()["files"][sha]["gen"], key)
        self.assertEqual(other.missing_spectra(), set())

    def test_old_scenarios_json_loads(self):
        """scenarios.json πριν από το PR 124: βήμα spectrum χωρίς χρώματα/ένταση."""
        import json
        folder = self.dir / "old"
        folder.mkdir()
        doc = {"version": 1, "exceptions": [], "files": {}, "scenarios": [
            sc.check_scenario({"name": "Παλιό", "steps": [
                {"type": "spectrum", "start": "run", "area": [1, 2, 2, 2]}]})]}
        for step in doc["scenarios"][0]["steps"]:
            step.pop("palette"), step.pop("intensity")
        (folder / "scenarios.json").write_text(json.dumps(doc), encoding="utf-8")
        from director.scenarios import ScenarioStore
        store = ScenarioStore(folder)
        self.assertEqual(store.missing_spectra(), {"s1-violet-mid"})


class MakerTests(unittest.TestCase):
    def setUp(self):
        from director.scenarios import ScenarioStore
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.store = ScenarioStore(self.dir / "scenarios")
        self.store.save_scenario({"name": "Α", "steps": [dict(SPECTRUM, palette="alarm")]})
        self.store.save_scenario({"name": "Β", "steps": [dict(SPECTRUM, intensity="high")]})
        self.logs: list[str] = []

    def test_makes_every_missing_video(self):
        made = []

        def render(key, out, **_kwargs):
            made.append(key)
            fake_spectrum(Path(out))
        maker = sv.SpectrumMaker(self.store, log=self.logs.append, render=render)
        self.assertEqual(maker.run_once(), 2)
        self.assertEqual(sorted(made), ["s1-alarm-mid", "s1-violet-high"])
        self.assertEqual(self.store.missing_spectra(), set())
        self.assertEqual(maker.run_once(), 0)
        self.assertTrue(any("Έτοιμο το Εφέ φάσματος · Βιολετί · Υψηλή" in line
                            for line in self.logs))

    def test_failure_is_logged_and_retried_later(self):
        def broken(key, out, **_kwargs):
            raise RuntimeError("χωρίς libvpx")
        maker = sv.SpectrumMaker(self.store, log=self.logs.append, render=broken,
                                 retry_seconds=3600)
        self.assertEqual(maker.run_once(), 0)
        self.assertEqual(len(self.logs), 2)
        self.assertIn("χωρίς libvpx", self.logs[0])
        maker.render = lambda key, out, **_kwargs: fake_spectrum(Path(out))
        self.assertEqual(maker.run_once(), 0)                  # περιμένει πριν ξαναδοκιμάσει
        maker._failed.clear()
        self.assertEqual(maker.run_once(), 2)

    def test_stop_cancels_running_render_and_adds_nothing(self):
        """Review 16/12: κλείσιμο του Manager την ώρα που φτιάχνεται βίντεο."""
        import threading
        started, finished = threading.Event(), []

        def slow(key, out, cancel=lambda: False):
            started.set()
            while not cancel():
                threading.Event().wait(0.02)
            finished.append(key)
            fake_spectrum(Path(out))                      # σαν να πρόλαβε να γράψει
        maker = sv.SpectrumMaker(self.store, log=self.logs.append, render=slow)
        maker.start()
        self.assertTrue(started.wait(10))
        maker.stop()
        self.assertFalse(maker._thread.is_alive())
        self.assertTrue(finished)
        self.assertEqual(len(self.store.missing_spectra()), 2)    # τίποτα δεν μπήκε

    def test_run_render_cancel_kills_process(self):
        import time
        out = self.dir / "x.webm"
        started = time.monotonic()
        with self.assertRaises(sv.RenderCancelled):
            sv.run_render("s1-alarm-high", out, cancel=lambda: time.monotonic() - started > 0.5)
        self.assertLess(time.monotonic() - started, 5)
        self.assertFalse(out.exists())
        self.assertFalse(Path(str(out) + ".part").exists())

    def test_render_command_runs_in_package(self):
        command = sv.render_command("s1-alarm-high", Path("x.webm"))
        self.assertEqual(command[1:4], ["-m", "director.spectrum_video", "render"])


class StageTests(unittest.TestCase):
    def test_spectrum_plays_video_and_keeps_playing_in_announcement(self):
        from shared.ui.scenario_stage import ScenarioStage
        from PySide6.QtGui import QImage, QPainter
        from PySide6.QtCore import QRectF, Qt
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        video = fake_spectrum(folder / "s.webm", 10)
        stage = ScenarioStage()
        stage.resize(640, 360)
        step = sc.check_step(dict(SPECTRUM, area=[0, 0, 2, 2], size=100))
        stage.show_step(1, step, video, instant=True)
        stage.hide_spectrum(True)                     # ζωντανή ανακοίνωση: το βίντεο μένει
        image = QImage(640, 360, QImage.Format.Format_ARGB32)
        painted = False
        for _ in range(100):
            image.fill(Qt.GlobalColor.white)
            painter = QPainter(image)
            stage.render_into(painter, QRectF(0, 0, 640, 360))
            painter.end()
            if QImage(image).pixelColor(320, 180).green() > 150 and \
                    QImage(image).pixelColor(320, 180).red() < 100:
                painted = True
                break
            import time
            time.sleep(0.02)
        stage.release()
        self.assertTrue(painted, "δεν φάνηκε το βίντεο του εφέ")

    def test_without_video_nothing_is_drawn(self):
        from shared.ui.scenario_stage import ScenarioStage
        from PySide6.QtGui import QImage, QPainter
        from PySide6.QtCore import QRectF, Qt
        stage = ScenarioStage()
        stage.show_step(1, sc.check_step(dict(SPECTRUM, area=[0, 0, 2, 2])), None, instant=True)
        image = QImage(320, 180, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.white)
        painter = QPainter(image)
        stage.render_into(painter, QRectF(0, 0, 320, 180))
        painter.end()
        colors = {image.pixel(x, y) for x in range(0, 320, 8) for y in range(0, 180, 8)}
        self.assertEqual(len(colors), 1)              # καμία μπάρα πια


if __name__ == "__main__":
    unittest.main()
