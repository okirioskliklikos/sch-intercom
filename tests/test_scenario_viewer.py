"""Σενάρια κομμάτι 6: Προεπισκόπηση σεναρίου / βήματος και Ζωντανή προβολή στον Manager."""
from pathlib import Path
import shutil
import tempfile
import threading
import time
import unittest

from shared import scenario as sc

try:
    from shared.ui.offscreen import use_offscreen
    use_offscreen()
    import PySide6.QtWidgets as _qt_widgets
    del _qt_widgets
    QT_ERROR = None
except Exception as exc:  # noqa: BLE001
    QT_ERROR = exc


class PumpStream:
    """Ψεύτικη κάρτα ήχου: καλεί το callback του Mixer σε πραγματικό χρόνο, χωρίς ήχο."""

    def __init__(self, callback):
        self.callback = callback
        self.stop_event = threading.Event()
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        frames = 960
        while not self.stop_event.wait(0.02):
            buffer = bytearray(frames * 2)
            self.callback(memoryview(buffer), frames, None, None)

    def stop(self):
        self.stop_event.set()

    def close(self):
        self.stop_event.set()


def fake_mixer(tap):
    from shared.mixer import Mixer
    return Mixer(output=PumpStream, tap=tap)


SHORT = {"name": "Σύντομο", "steps": [
    {"type": "text", "start": "run", "text": "Πρώτο", "area": [0, 0, 0, 2]},
    {"type": "step_end"},
    {"type": "wait", "start": "after", "seconds": 1},
    {"type": "manual"},
    {"type": "text", "start": "after", "text": "Δεύτερο", "area": [2, 0, 2, 2]},
    {"type": "step_end"},
    {"type": "wait", "start": "after", "seconds": 1},
]}


class TimeMathTests(unittest.TestCase):
    def test_offsets_locate_ticks(self):
        from director.qt_scenario_view import locate, offsets, phase_ticks
        steps = [sc.check_step(s) for s in SHORT["steps"]]
        timeline = sc.timeline(steps, [sc.step_duration(s, {}) for s in steps])
        self.assertEqual(offsets(timeline), [0.0, 1.0])
        self.assertEqual(timeline.duration, 2.0)
        self.assertEqual(locate(timeline, 0.5), (0, 0.5))
        self.assertEqual(locate(timeline, 1.25), (1, 0.25))
        self.assertEqual(phase_ticks(timeline), [0.0, 0.0, 1.0, 1.0])


@unittest.skipIf(QT_ERROR is not None, f"PySide6 μη διαθέσιμο: {QT_ERROR}")
class ViewerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from director.qt_gui import create_application
        cls.app = create_application()

    def setUp(self):
        from director.scenarios import ScenarioStore
        from director.sounds import SoundStore
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.store = ScenarioStore(self.dir / "scenarios", SoundStore(self.dir / "sounds"))
        self.short = self.store.save_scenario(dict(SHORT))

    def wait_for(self, predicate, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.app.processEvents()
            if predicate():
                return True
            time.sleep(0.02)
        self.app.processEvents()
        return predicate()

    def viewer(self, kind, **kw):
        from director.qt_scenario_view import ScenarioViewer
        viewer = ScenarioViewer(self.store, kind, mixer_factory=fake_mixer, **kw)
        self.addCleanup(lambda: viewer.close() if not viewer.closing else None)
        viewer.show()
        return viewer

    def test_preview_plays_pauses_waits_and_ends(self):
        viewer = self.viewer("preview", scenario=self.short)
        self.assertEqual(viewer.windowTitle(), "Προεπισκόπηση · Σύντομο")
        self.assertTrue(self.wait_for(lambda: viewer.dump()["visible"] == [0]))
        # Το κείμενο μένει ανοιχτό (διάρκεια 0): αμέσως «Βήμα 2/4» (η αναμονή).
        self.assertEqual(viewer.dump()["label"], "Βήμα 2/4 · Αναμονή 1 δευτερολέπτου")
        viewer.toggle()                                         # παύση
        self.assertTrue(viewer.paused)
        frozen = viewer.position()
        time.sleep(0.3)
        self.assertAlmostEqual(viewer.position(), frozen, delta=0.01)
        viewer.toggle()                                         # συνέχεια
        self.assertTrue(self.wait_for(lambda: viewer.dump()["continue"]))
        self.assertTrue(viewer.dump()["label"].endswith("Χειροκίνητη συνέχεια"))
        self.assertEqual(viewer.dump()["time"], "0:01 / 0:02")
        viewer.continue_button.click()
        self.assertTrue(self.wait_for(lambda: viewer.ended == "done", 4.0))
        self.assertEqual(sorted(viewer.dump()["visible"]), [0, 4])
        self.assertEqual(viewer.dump()["time"], "0:02 / 0:02")
        viewer.toggle()                                         # ξανά από την αρχή
        self.assertIsNone(viewer.ended)

    def test_preview_seek_into_second_segment(self):
        viewer = self.viewer("preview", scenario=self.short)
        viewer.seek(1.5)
        self.assertTrue(self.wait_for(lambda: 4 in viewer.dump()["visible"]))
        self.assertGreaterEqual(viewer.position(), 1.5)
        self.assertFalse(viewer.dump()["continue"])

    def test_step_preview_grid_and_label(self):
        viewer = self.viewer("step", scenario=self.short, step_index=4)
        self.assertEqual(viewer.windowTitle(), "Προεπισκόπηση βήματος · Σύντομο")
        dump = viewer.dump()
        self.assertEqual(dump["label"], "Βήμα 3/4 · Κείμενο · Κάτω-Αριστερά → Κάτω-Δεξιά")
        self.assertTrue(dump["grid"])
        self.assertEqual(viewer.stage.highlight, [2, 0, 2, 2])
        self.assertTrue(self.wait_for(lambda: viewer.dump()["visible"] == [0]))
        viewer.play_button.click()                               # «ξανά»
        self.assertTrue(self.wait_for(lambda: viewer.dump()["visible"] == [0]))

    def test_step_preview_honours_hide_after(self):
        # §12.22: η Προεπισκόπηση βήματος δείχνει και το «Σβήνει μετά από».
        draft = {"name": "Σβήσιμο", "rooms": None, "mode": "manual",
                 "steps": [{"id": "a1b2c3d5", "type": "text", "start": "run", "text": "Χ",
                            "area": [1, 1, 1, 1], "halign": "center", "valign": "middle",
                            "size": 100, "hide": 1, "delay": 0}]}
        viewer = self.viewer("step", scenario=draft, step_index=0)
        self.assertTrue(self.wait_for(lambda: viewer.dump()["visible"] == [0]))
        self.assertTrue(self.wait_for(lambda: viewer.dump()["visible"] == [], 4.0),
                        viewer.dump())
        self.assertEqual(viewer.play_button.toolTip(), "Ξανά")

    def test_unsaved_scenario_from_editor(self):
        draft = {"name": "", "rooms": None, "mode": "manual",
                 "steps": [{"id": "a1b2c3d4", "type": "text", "start": "run", "text": "Χ",
                            "area": [1, 1, 1, 1], "halign": "center", "valign": "middle",
                            "size": 100, "hide": None, "delay": 0}]}
        viewer = self.viewer("preview", scenario=draft)
        self.assertEqual(viewer.windowTitle(), "Προεπισκόπηση · Νέο σενάριο")
        self.assertTrue(self.wait_for(lambda: viewer.dump()["visible"] == [0]))

    def test_live_view_follows_runner(self):
        from director.scenario_runner import ScenarioRunner
        from tools.scenarios_demo import DemoBroadcaster
        runner = ScenarioRunner(self.store, log=lambda _s: None)
        self.addCleanup(runner.close)
        runner.attach(DemoBroadcaster())
        status = runner.start(self.short["id"])
        stops = []
        viewer = self.viewer("live", runner=runner,
                             on_stop=lambda: stops.append(runner.stop()))
        self.assertEqual(viewer.windowTitle(), "Ζωντανή προβολή · Σύντομο")
        self.assertEqual(viewer.run_id, status.run)
        self.assertTrue(viewer.dump()["muted"])
        self.assertTrue(self.wait_for(lambda: viewer.dump()["continue"], 4.0))
        viewer.mute_button.click()
        self.assertFalse(viewer.dump()["muted"])
        self.assertTrue(runner.status().waiting)
        viewer.continue_button.click()                         # → runner.continue_()
        self.assertFalse(runner.status().waiting)
        self.assertTrue(self.wait_for(lambda: 4 in viewer.dump()["visible"], 3.0),
                        viewer.dump())
        viewer.stop_button.click()
        self.assertEqual(stops, [True])
        self.assertTrue(self.wait_for(lambda: viewer.ended == "stopped"))
        self.assertEqual(viewer.dump()["label"], "Διακόπηκε")
        self.assertFalse(viewer.stop_button.isEnabled())

    def test_page_opens_one_viewer_at_a_time(self):
        from director.qt_scenarios import ScenariosPage
        page = ScenariosPage(self.store, dialog_hook=lambda d: 0)
        page.timer.stop()
        page.mixer_factory = fake_mixer
        self.addCleanup(page.deleteLater)
        page.preview(self.short["id"])
        first = page.viewer
        self.assertEqual(first.kind, "preview")
        page.edit(self.short["id"])
        page.editor.preview_step(0)
        self.assertEqual(page.viewer.kind, "step")
        self.assertTrue(first.closing)
        page.viewer.close()
        self.assertIsNone(page.viewer)


if __name__ == "__main__":
    unittest.main()
