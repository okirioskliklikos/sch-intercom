"""Σενάρια κομμάτι 4: σκηνή 3×3 και παράθυρο σεναρίου στον Client (offscreen)."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import tempfile
from unittest import TestCase, skipUnless

import numpy as np

from shared.mixer import SpectrumTap
from tests.test_scenarios_model import png_bytes

try:
    if not os.environ.get("DISPLAY") or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        from shared.ui.offscreen import use_offscreen
        use_offscreen()
    from PySide6.QtCore import QSize
    from PySide6.QtWidgets import QApplication
    HAVE_QT = True
except ImportError:  # pragma: no cover
    HAVE_QT = False


class Clock:
    def __init__(self, now: float = 100.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


TEXT = {"type": "text", "text": "Σεισμός! Μπείτε κάτω από τα θρανία", "area": [0, 0, 0, 2],
        "halign": "center", "valign": "middle", "size": 250, "hide": None}
SPECTRUM = {"type": "spectrum", "area": [1, 2, 2, 2], "size": 80, "halign": "center",
            "valign": "middle", "hide": None}


def image_step(area, kind="image"):
    return {"type": kind, "file": "x", "area": area, "size": 90, "halign": "center",
            "valign": "middle", "hide": None}


class SpectrumTapTests(TestCase):
    def test_levels_follow_audio_and_go_stale(self):
        clock = Clock()
        tap = SpectrumTap(clock=clock)
        self.assertEqual(tap.levels(), [0.0] * 18)
        t = np.arange(4800) / 48000
        tap.write((np.sin(2 * np.pi * 1000 * t) * 16000).astype(np.int16).tobytes())
        levels = tap.levels()
        self.assertEqual(len(levels), 18)
        loudest = max(range(18), key=levels.__getitem__)
        self.assertGreater(levels[loudest], 0.6)
        self.assertLess(levels[0], levels[loudest])
        clock.now += 1
        self.assertEqual(tap.levels(), [0.0] * 18)


@skipUnless(HAVE_QT, "χωρίς PySide6")
class StageTests(TestCase):
    @classmethod
    def setUpClass(cls):
        from client.qt_client import setup_application
        setup_application()

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.png = self.dir / "θρανίο.png"
        self.png.write_bytes(png_bytes((400, 260)))
        self.apng = self.dir / "κίνηση.png"
        self.apng.write_bytes(png_bytes((200, 100), frames=4))
        self.clock = Clock()

    def stage(self):
        from shared.ui.scenario_stage import ScenarioStage
        stage = ScenarioStage(clock=self.clock)
        stage.resize(1024, 576)
        self.addCleanup(stage.deleteLater)
        return stage

    def test_area_geometry_matches_mockup(self):
        from shared.ui.scenario_stage import area_rect, text_font
        rect = area_rect(1024, 576, [0, 0, 0, 2])
        self.assertAlmostEqual(rect.x(), 25.6)
        self.assertAlmostEqual(rect.width(), 1024 - 2 * 25.6, places=3)
        cell = area_rect(1024, 576, [1, 1, 1, 1])
        self.assertAlmostEqual(cell.x(), 25.6 + (1024 - 51.2 - 30.72) / 3 + 15.36, places=3)

    def test_text_100_matches_client_announcement_text(self):
        # §12.13: 100 % = γράμματα της εφαρμογής (όπως το κείμενο της ανακοίνωσης, με την
        # «Κλίμακα») στο πλάτος του παραθύρου σεναρίου· μισή σκηνή → μισά γράμματα.
        from PySide6.QtGui import QFont, QFontInfo
        from PySide6.QtWidgets import QApplication
        from shared.ui.scenario_stage import reference_width, text_font
        original = QApplication.font()
        self.addCleanup(QApplication.setFont, original)
        for pt in (12, 15):
            font = QFont(original)
            font.setPointSize(pt)
            QApplication.setFont(font)
            app_px = QFontInfo(QApplication.font()).pixelSize()
            width = reference_width()
            self.assertEqual(text_font(width, {"size": 100}).pixelSize(), app_px)
            self.assertEqual(text_font(width, {"size": 200}).pixelSize(), 2 * app_px)
            self.assertAlmostEqual(text_font(width / 2, {"size": 100}).pixelSize(), app_px / 2,
                                   delta=1)

    def test_split_text_never_below_100(self):
        # Απόφαση 9/12/2026: με ανακοίνωση (σκηνή ~65 %) το κείμενο μικραίνει αναλογικά αλλά
        # ποτέ κάτω από το 100 %· 70–100 % μένουν ίδια· ελάχιστο (αν δεν χωρά) = αναλογικό.
        from unittest import mock
        from shared.ui import scenario_stage as ss
        with mock.patch.object(ss, "text_px", lambda width: 16 * width / 1000):
            self.assertEqual(ss.split_text_px(650, 1000, 100), (16, 10))
            self.assertEqual(ss.split_text_px(650, 1000, 70), (11, 7))
            self.assertEqual(ss.split_text_px(650, 1000, 150), (16, 16))
            self.assertEqual(ss.split_text_px(650, 1000, 250), (26, 26))

    def test_split_text_shrinks_only_when_it_does_not_fit(self):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QImage, QPainter
        from unittest import mock
        from shared.ui import scenario_stage as ss
        sizes = []
        real = QPainter.setFont

        def spy(painter, font):
            sizes.append(font.pixelSize())
            real(painter, font)
        image = QImage(400, 300, QImage.Format.Format_ARGB32)
        painter = QPainter(image)
        step = dict(TEXT, size=100)
        with mock.patch.object(ss, "text_px", lambda width: 20 * width / 1000), \
                mock.patch.object(QPainter, "setFont", spy):
            ss.ScenarioStage._paint_text(painter, QRectF(0, 0, 300, 200), step, 650, 1000)
            ss.ScenarioStage._paint_text(painter, QRectF(0, 0, 60, 20), dict(step, text="α " * 80),
                                         650, 1000)
        painter.end()
        self.assertEqual(sizes[0], 20)                       # χωρά: ίδιο με την πλήρη προβολή
        self.assertEqual(sizes[1], 13)                       # δεν χωρά: έως το αναλογικό

    def test_window_size(self):
        from shared.ui.scenario_stage import window_size
        self.assertEqual(window_size(1366, 728), (1024, 576))
        self.assertEqual(window_size(2560, 1000), (1600, 900))

    def test_overlap_replaces_and_clear(self):
        stage = self.stage()
        stage.show_step(1, TEXT)
        stage.show_step(2, image_step([1, 0, 2, 1]), self.png)
        stage.show_step(3, SPECTRUM)
        self.assertEqual(stage.visible_keys(), [1, 2, 3])
        stage.show_step(4, image_step([2, 1, 2, 2]), self.png)       # επικαλύπτει 2 και 3
        self.assertEqual(stage.visible_keys(), [1, 4])
        stage.clear([0, 0, 0, 0])
        self.assertEqual(stage.visible_keys(), [4])
        stage.clear(None, instant=True)
        self.assertEqual(stage.visible_keys(), [])

    def test_fade_opacity(self):
        stage = self.stage()
        stage.show_step(1, TEXT)
        item = stage.items[0]
        self.assertEqual(item.opacity(self.clock.now), 0.0)
        self.clock.now += 0.3
        self.assertAlmostEqual(item.opacity(self.clock.now), 0.5)
        stage.hide_step(1)
        self.clock.now += 0.3
        self.assertAlmostEqual(item.opacity(self.clock.now), 0.5)
        self.clock.now += 0.31
        stage._tick()
        self.assertEqual(stage.items, [])
        stage.show_step(2, TEXT, instant=True)
        self.assertEqual(stage.items[0].opacity(self.clock.now), 1.0)

    def test_spectrum_fades_out_and_back_for_announcement(self):
        from unittest import mock
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QImage, QPainter
        from shared.ui import scenario_stage as ss
        stage = self.stage()
        stage.show_step(1, SPECTRUM, instant=True)
        stage.show_step(2, TEXT, instant=True)
        real = [100.0]
        with mock.patch.object(ss.time, "monotonic", lambda: real[0]):
            self.assertEqual(stage.spectrum_factor(), 1.0)
            stage.hide_spectrum(True)
            real[0] += ss.SPECTRUM_FADE / 2
            self.assertAlmostEqual(stage.spectrum_factor(), 0.5)
            stage.hide_spectrum(False)                    # επιστρέφει από εκεί που ήταν
            self.assertAlmostEqual(stage.spectrum_factor(), 0.5)
            real[0] += ss.SPECTRUM_FADE
            self.assertAlmostEqual(stage.spectrum_factor(), 1.0)
            stage.hide_spectrum(True)
            real[0] += ss.SPECTRUM_FADE
            self.assertAlmostEqual(stage.spectrum_factor(), 0.0)
            image = QImage(320, 180, QImage.Format.Format_ARGB32)
            image.fill(0)
            painter = QPainter(image)
            stage.render_into(painter, QRectF(0, 0, 320, 180))   # φάσμα αόρατο, κείμενο ορατό
            painter.end()
        self.assertEqual(stage.visible_keys(), [1, 2])

    def test_media_loading_frames_and_svg(self):
        from shared.ui.scenario_stage import load_media
        media = load_media(self.apng, QSize(100, 100))
        self.assertEqual(len(media.frames), 4)
        self.assertEqual(media.frames[0].width(), 100)       # μικραίνει στο κουτί
        self.assertIs(media.frame_at(0.15), media.frames[1])
        still = load_media(self.png)
        self.assertFalse(still.animated)
        svg = self.dir / "a.svg"
        svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
                       '<rect width="10" height="10"/></svg>', encoding="utf-8")
        self.assertIsNotNone(load_media(svg).svg)
        small = load_media(self.apng, QSize(200, 100), budget=4 * 50 * 25 * 4)
        self.assertLessEqual(small.frames[0].width(), 51)    # όριο μνήμης

    def test_paints_every_kind(self):
        stage = self.stage()
        stage.show_step(1, TEXT, instant=True)
        stage.show_step(2, image_step([1, 0, 2, 1]), self.png, instant=True)
        stage.show_step(3, SPECTRUM, instant=True)
        stage.show_step(4, image_step([0, 0, 0, 0], "anim"), self.apng, instant=True)
        image = stage.grab().toImage()
        colors = {image.pixelColor(x, y).name() for x in range(0, 1024, 8)
                  for y in range(0, 576, 8)}
        self.assertGreater(len(colors), 5)


@skipUnless(HAVE_QT, "χωρίς PySide6")
class WindowTests(TestCase):
    @classmethod
    def setUpClass(cls):
        from client.qt_client import setup_application
        setup_application()

    def setUp(self):
        from client.qt_scenario import ScenarioWindow
        self.window = ScenarioWindow(fade=False)
        self.addCleanup(self.window.deleteLater)
        self.addCleanup(self.window.hide)

    def test_opens_on_first_visual_and_step_label(self):
        window = self.window
        window.on_prepare([(TEXT, None)])
        window.on_started("r1", "Άσκηση σεισμού", 5)
        window.on_phase(1, 5, "Ήχος έναρξης")
        self.assertFalse(window.isVisible())
        window.on_phase(2, 5, "Έναρξη")
        window.on_show(1, TEXT, None, False)
        self.assertTrue(window.isVisible())
        self.assertEqual(window.windowTitle(), "Άσκηση σεισμού")
        dump = window.dump()
        self.assertEqual(dump["step"], "Βήμα 2/5")
        self.assertAlmostEqual(dump["width"] / dump["height"], 16 / 9, places=1)
        window.close()
        self.assertTrue(window.isVisible())                  # ✕ αγνοείται όσο τρέχει
        self.assertEqual(window.close_blocked, 1)

    def test_end_with_content_keeps_window(self):
        window = self.window
        window.on_started("r1", "Άσκηση", 2)
        window.on_show(9, TEXT, None, False)
        window.on_finished(False)
        dump = window.dump()
        self.assertTrue(dump["visible"])
        self.assertTrue(dump["footer"].startswith("Ολοκληρώθηκε · "))
        self.assertEqual(dump["step"], "")
        window.close_button.click()
        self.assertFalse(window.isVisible())

    def test_end_without_content_closes(self):
        window = self.window
        window.on_started("r1", "Άσκηση", 2)
        window.on_show(1, TEXT, None, False)
        window.on_clear(None, True)
        window.on_finished(False)
        self.assertFalse(window.isVisible())

    def test_audio_only_never_opens_but_stop_does(self):
        window = self.window
        window.on_started("r1", "Κουδούνι", 1)
        window.on_finished(False)
        self.assertFalse(window.isVisible())
        window.on_started("r2", "Κουδούνι", 1)
        window.on_finished(True)
        dump = window.dump()
        self.assertTrue(dump["visible"])
        self.assertTrue(dump["stopped_view"])
        self.assertTrue(dump["footer"].startswith("Διακόπηκε · "))

    def test_announcement_embeds_in_left_column(self):
        from client import popup as pp
        from client.qt_popup import AnnouncementPopup, PopupController
        presence = pp.Presence()
        popup = AnnouncementPopup(pp.Taps(), pp.AnimationChoice(), presence, gl=lambda: None)
        self.addCleanup(popup.deleteLater)
        window = self.window
        controller = PopupController(popup, host=lambda: window if window.wants_announcement()
                                     else None)
        window.on_started("r1", "Άσκηση", 2)
        window.on_show(1, TEXT, None, False)
        window.on_show(2, SPECTRUM, None, False)
        self.assertFalse(window.dump()["stage"]["spectrum_hidden"])
        self.assertIsNone(window.stage.text_basis)
        presence.set_active(True)
        controller.update(123.0, {"id": "x", "mode": "with", "text": "δεν φαίνεται"})
        self.assertTrue(popup.embedded)
        self.assertIs(popup.parent(), window)
        self.assertIsNone(popup.text_data)                   # k14: χωρίς κείμενο
        self.assertEqual(popup.width(), round(window.width() * 0.35))
        stage = window.stage.geometry()
        self.assertGreater(stage.x(), popup.width())
        self.assertAlmostEqual(stage.width() / stage.height(), 16 / 9, places=1)
        self.assertTrue(window.dump()["announcement"])
        # §12.31: ένα φάσμα μόνο, της ανακοίνωσης· το βήμα φάσματος μένει και ξαναφαίνεται.
        self.assertTrue(window.dump()["stage"]["spectrum_hidden"])
        self.assertIn(2, window.dump()["stage"]["visible"])
        self.assertEqual(window.stage.text_basis, window.width())   # κείμενο ≥ 100 %
        popup.finish()
        QApplication.processEvents()
        self.assertFalse(window.dump()["stage"]["spectrum_hidden"])
        self.assertFalse(popup.embedded)
        self.assertIsNone(popup.parent())
        self.assertEqual(window.stage.geometry().width(), window.width())
        # Χωρίς παράθυρο σεναρίου: κανονικό παράθυρο ανακοίνωσης.
        window.on_finished(False)
        window.close_button.click()
        controller.update(456.0, None)
        self.assertFalse(popup.embedded)
        self.assertTrue(popup.isVisible())
        popup.finish()
