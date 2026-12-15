"""Σενάρια κομμάτι 4: σκηνή 3×3 και παράθυρο σεναρίου στον Client (offscreen)."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import tempfile
from unittest import TestCase, skipUnless

import numpy as np

from shared.anim_decode import THREAD_NAME
from shared.anim_selftest import make_gif, make_webm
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
        self.apng = self.dir / "κίνηση.png"            # παλιό APNG: μόνο πρώτο καρέ
        self.apng.write_bytes(png_bytes((200, 100), frames=4))
        self.gif = make_gif(self.dir / "κίνηση.gif", [10, 10, 10, 10], 200, 100)
        self.webm = make_webm(self.dir / "αρκούδα.webm", 192, 108, 12, 25)
        self.clock = Clock()
        self.addCleanup(self._no_decoder_threads)

    def _no_decoder_threads(self):
        import threading
        import time
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and any(
                t.name == THREAD_NAME and t.is_alive() for t in threading.enumerate()):
            time.sleep(0.01)
        self.assertFalse([t for t in threading.enumerate()
                          if t.name == THREAD_NAME and t.is_alive()], "έμεινε νήμα αποκωδικοποίησης")

    def stage(self):
        from shared.ui.scenario_stage import ScenarioStage
        stage = ScenarioStage(clock=self.clock)
        stage.resize(1024, 576)
        self.addCleanup(stage.deleteLater)
        self.addCleanup(stage.release)
        return stage

    def paint(self, stage):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QImage, QPainter
        image = QImage(stage.width(), stage.height(), QImage.Format.Format_ARGB32)
        image.fill(0xFFFFFFFF)
        painter = QPainter(image)
        try:
            stage.render_into(painter, QRectF(stage.rect()))
        finally:
            painter.end()
        return image

    def wait_frame(self, stage, item_type="anim"):
        import time
        deadline = time.monotonic() + 15        # αργό πρώτο φόρτωμα FFmpeg/antivirus στα Windows
        while time.monotonic() < deadline:
            self.paint(stage)
            items = [i for i in stage.items if i.step["type"] == item_type]
            if items and items[0].frame is not None:
                return items[0]
            time.sleep(0.01)
        details = [(i.key, str(i.path), i.failed, i.player_size,
                    None if i.player is None else (i.player.alive, i.player.decoded,
                                                   i.player.error),
                    stage.media.natural(Path(i.path)) if i.path else None)
                   for i in stage.items]
        self.fail(f"δεν ήρθε καρέ: {details}")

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

    def test_media_loading_still_and_svg(self):
        from shared.ui.scenario_stage import load_media
        media = load_media(self.png, QSize(100, 100))
        self.assertEqual(media.image.width(), 100)            # μικραίνει στο κουτί (Qt)
        self.assertEqual(media.natural, QSize(400, 260))
        svg = self.dir / "a.svg"
        svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
                       '<rect width="10" height="10"/></svg>', encoding="utf-8")
        self.assertIsNotNone(load_media(svg).svg)

    def test_still_photo_upright_by_exif(self):
        import io
        from PIL import Image
        from shared.ui.scenario_stage import load_media
        out = io.BytesIO()
        image = Image.new("RGB", (60, 20), (10, 20, 30))
        exif = image.getexif()
        exif[0x0112] = 6                                      # γυρισμένη 90°
        image.save(out, "JPEG", exif=exif.tobytes())
        path = self.dir / "phone.jpg"
        path.write_bytes(out.getvalue())
        self.assertEqual(load_media(path).natural, QSize(20, 60))

    def test_anim_webm_plays_with_player(self):
        stage = self.stage()
        stage.show_step(1, image_step([0, 0, 0, 0], "anim"), self.webm, instant=True)
        item = self.wait_frame(stage)
        self.assertEqual(len(stage.players()), 1)
        first = item.frame.index
        w, h = item.player_size
        self.assertLessEqual(w, 300)                          # στο μέγεθος της περιοχής
        self.assertAlmostEqual(w / h, 192 / 108, delta=0.05)
        self.clock.now += 0.2                                 # 5 καρέ των 40 ms αργότερα
        import time
        deadline = time.monotonic() + 15        # αργό πρώτο φόρτωμα FFmpeg/antivirus στα Windows
        while item.frame.index == first and time.monotonic() < deadline:
            self.paint(stage)
            time.sleep(0.01)
        self.assertNotEqual(item.frame.index, first)

    def test_anim_semi_transparency_blends(self):
        stage = self.stage()
        step = image_step([0, 0, 2, 2], "anim")
        step["size"] = 100
        stage.show_step(1, step, self.webm, instant=True)
        self.wait_frame(stage)
        image = self.paint(stage)
        from shared.ui.scenario_stage import area_rect, fit_box
        rect = fit_box(area_rect(1024, 576, [0, 0, 2, 2]), step, QSize(192, 108))
        semi = image.pixelColor(int(rect.x() + rect.width() * 0.1), int(rect.y() + rect.height() * 0.4))
        top = image.pixelColor(int(rect.center().x()), int(rect.y() + 2))
        self.assertEqual(top.name(), "#ffffff")              # διάφανη λωρίδα: λευκό φόντο
        self.assertTrue(110 < semi.red() < 150, semi.name())  # πράσινο 50 % πάνω σε λευκό
        self.assertGreater(semi.green(), 200)

    def test_anim_gif_and_player_closed_when_step_goes(self):
        stage = self.stage()
        stage.show_step(1, image_step([0, 0, 0, 0], "anim"), self.gif, instant=True)
        self.wait_frame(stage)
        player = stage.players()[0]
        stage.hide_step(1)
        self.clock.now += 1.0
        stage._tick()
        self.assertEqual(stage.items, [])
        self.assertFalse(player.alive)

    def test_reset_and_hide_close_players(self):
        stage = self.stage()
        stage.show_step(1, image_step([0, 0, 0, 0], "anim"), self.gif, instant=True)
        stage.show_step(2, image_step([1, 1, 1, 1], "anim"), self.webm, instant=True)
        self.wait_frame(stage)
        players = stage.players()
        self.assertEqual(len(players), 2)
        stage.show()
        stage.hide()                                          # hideEvent → release
        self.assertEqual(stage.players(), [])
        self.assertTrue(all(not p.alive for p in players))
        self.wait_frame(stage)                                # ξαναφαίνεται: νέος player
        stage.reset()
        self.assertEqual(stage.players(), [])

    def test_anim_never_decoded_larger_than_file(self):
        stage = self.stage()
        stage.show_step(1, image_step([0, 0, 2, 2], "anim"), self.webm, instant=True)
        item = self.wait_frame(stage)
        self.assertEqual(item.player_size, (192, 108))       # η περιοχή είναι πολύ μεγαλύτερη

    def test_anim_regrows_for_wider_stage(self):
        big = make_webm(self.dir / "μεγάλο.webm", 960, 540, 6, 25)
        stage = self.stage()
        stage.show_step(1, image_step([0, 0, 1, 1], "anim"), big, instant=True)
        item = self.wait_frame(stage)
        small = item.player_size
        stage.text_basis = 1024 * 1.6                         # σκηνή στενεύει για ανακοίνωση
        import time
        deadline = time.monotonic() + 15        # ο νέος player αντικαθιστά τον παλιό όταν είναι έτοιμος
        while item.player_size == small and time.monotonic() < deadline:
            self.paint(stage)
            time.sleep(0.005)
        self.assertGreater(item.player_size[0], small[0] * 1.25)
        self.assertEqual(len(stage.players()), 1)

    def _regrow_setup(self, frames=24):
        """WebM 960×540 με 24 καρέ (0,04 s το καθένα) σε μικρή περιοχή· ο χρόνος στο καρέ 10."""
        big = make_webm(self.dir / "μεγάλο.webm", 960, 540, frames, 25)
        stage = self.stage()
        stage.show_step(1, image_step([0, 0, 0, 0], "anim"), big, instant=True)
        item = self.wait_frame(stage)
        self.clock.now += 10 * 0.04 + 0.01
        self.wait_index(stage, item, 10)
        return stage, item

    def wait_index(self, stage, item, index):
        import time
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            self.paint(stage)
            if item.frame is not None and item.frame.index == index:
                return
            time.sleep(0.005)
        self.fail(f"καρέ {None if item.frame is None else item.frame.index}, όχι {index}")

    def test_regrow_while_paused_keeps_frame(self):
        """Review ChatGPT 15/12: μεγέθυνση σε παύση = ίδιο καρέ, ποτέ κενό ή αρχή του αρχείου."""
        import time
        stage, item = self._regrow_setup()
        stage.freeze(True)
        small = item.player_size
        stage.text_basis = 1024 * 4                           # η περιοχή μεγαλώνει πολύ
        seen = []
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            self.paint(stage)
            seen.append(None if item.frame_image is None else item.frame.index)
            if item.player_size != small and item.next_player is None:
                break
            time.sleep(0.005)
        self.assertGreater(item.player_size[0], small[0])     # άλλαξε ανάλυση
        self.assertNotIn(None, seen)                          # κανένα κενό
        self.assertEqual(set(seen), {10})                     # ούτε αρχή ούτε άλλο καρέ
        self.assertEqual(item.frame.width, item.player_size[0])
        self.assertEqual(len(stage.players()), 1)             # ο παλιός έκλεισε

    def test_regrow_while_playing_keeps_time(self):
        import time
        stage, item = self._regrow_setup()
        small = item.player_size
        stage.text_basis = 1024 * 4
        seen = []
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            self.paint(stage)
            seen.append(None if item.frame_image is None else item.frame.index)
            if item.player_size != small and item.next_player is None:
                break
            time.sleep(0.005)
        self.assertGreater(item.player_size[0], small[0])
        self.assertNotIn(None, seen)
        self.assertEqual(set(seen), {10})                     # το ρολόι δεν προχώρησε
        self.clock.now += 0.04
        self.wait_index(stage, item, 11)                      # συνεχίζει από εκεί, όχι από 0

    def test_regrow_with_running_clock_never_goes_back(self):
        """Review ChatGPT 15/12 (2ο): το ρολόι προχωρά όσο ετοιμάζεται ο νέος player· η
        αλλαγή γίνεται μόνο όταν φτάσει στον τρέχοντα χρόνο, χωρίς επιστροφή πίσω."""
        import time
        from unittest import mock
        from shared import anim_decode
        stage, item = self._regrow_setup(frames=60)
        small = item.player_size
        real = anim_decode.iter_frames

        def slow_start(path, size=None, **kw):                # αργό άνοιγμα του νέου player
            if size is not None and size[0] > small[0]:
                time.sleep(0.3)
            yield from real(path, size, **kw)

        patcher = mock.patch.object(anim_decode, "iter_frames", slow_start)
        patcher.start()
        self.addCleanup(patcher.stop)
        stage.text_basis = 1024 * 4
        starts = []
        last = time.monotonic()
        deadline = last + 15
        while time.monotonic() < deadline:
            now = time.monotonic()
            self.clock.now += now - last                      # πραγματικός χρόνος
            last = now
            self.paint(stage)
            if item.frame is not None:
                starts.append((item.frame.start, item.player_size != small))
            if item.player_size != small and item.next_player is None and len(starts) > 5:
                break
            time.sleep(0.003)
        self.assertGreater(item.player_size[0], small[0])
        values = [start for start, _ in starts]
        self.assertEqual(values, sorted(values), "η εικόνα γύρισε πίσω στη μεγέθυνση")

    def test_regrow_given_up_when_decoder_too_slow(self):
        """Ο νέος player δεν προλαβαίνει ποτέ: μετά από ANIM_REGROW_WAIT μένει ο παλιός μόνος."""
        import time
        from unittest import mock
        from shared import anim_decode
        from shared.ui.scenario_stage import ANIM_REGROW_WAIT
        stage, item = self._regrow_setup(frames=60)
        small = item.player_size
        real = anim_decode.iter_frames

        def too_slow(path, size=None, **kw):                  # πιο αργά από τον πραγματικό χρόνο
            for frame in real(path, size, **kw):
                if size is not None and size[0] > small[0]:
                    time.sleep(0.2)
                yield frame

        patcher = mock.patch.object(anim_decode, "iter_frames", too_slow)
        patcher.start()
        self.addCleanup(patcher.stop)
        stage.text_basis = 1024 * 4
        self.paint(stage)
        self.assertIsNotNone(item.next_player)
        for _ in range(int(ANIM_REGROW_WAIT / 0.1) + 5):
            self.clock.now += 0.1
            self.paint(stage)
        self.assertIsNone(item.next_player)
        self.assertTrue(item.regrow_blocked)
        self.assertEqual(item.player_size, small)
        self.assertEqual(len(stage.players()), 1)

    def test_decoder_error_mid_file_falls_back(self):
        """Review ChatGPT 15/12: σφάλμα μετά το 2ο καρέ → πρώτο καρέ (fallback), όχι πάγωμα."""
        import threading
        import time
        from unittest import mock
        from shared import anim_decode
        real = anim_decode.iter_frames
        broken = threading.Event()

        def failing(path, size=None, **kw):
            for frame in real(path, size, **kw):
                if frame.index == 2:
                    broken.wait(15)             # τα 2 πρώτα καρέ φαίνονται πριν από το σφάλμα
                    raise anim_decode.AnimError("χαλασμένα δεδομένα στη μέση")
                yield frame

        with mock.patch.object(anim_decode, "iter_frames", failing):
            stage = self.stage()
            stage.show_step(1, image_step([0, 0, 2, 2], "anim"), self.webm, instant=True)
            item = self.wait_frame(stage)
            self.assertFalse(item.failed)
            broken.set()
            deadline = time.monotonic() + 15
            while not item.failed and time.monotonic() < deadline:
                self.clock.now += 0.04
                self.paint(stage)
                time.sleep(0.01)
        self.assertTrue(item.failed)
        self.assertEqual(stage.players(), [])
        self.assertIsNotNone(stage.media.fallback(Path(self.webm)))
        image = self.paint(stage)
        self.assertNotEqual(image.pixelColor(512, 288).name(), "#ffffff")  # φαίνεται το πρώτο καρέ

    def test_legacy_or_broken_anim_shows_first_frame(self):
        stage = self.stage()
        stage.show_step(1, image_step([0, 0, 0, 0], "anim"), self.apng, instant=True)
        import time
        deadline = time.monotonic() + 15        # αργό πρώτο φόρτωμα FFmpeg/antivirus στα Windows
        item = stage.items[0]
        while not item.failed and time.monotonic() < deadline:
            self.paint(stage)
            time.sleep(0.01)
        self.assertTrue(item.failed)
        self.assertIsNone(item.player)
        image = self.paint(stage)
        colors = {image.pixelColor(x, y).name() for x in range(0, 340, 4) for y in range(0, 190, 4)}
        self.assertGreater(len(colors), 1)                    # φάνηκε το πρώτο καρέ

    def test_paints_every_kind(self):
        stage = self.stage()
        stage.show_step(1, TEXT, instant=True)
        stage.show_step(2, image_step([1, 0, 2, 1]), self.png, instant=True)
        stage.show_step(3, SPECTRUM, instant=True)
        stage.show_step(4, image_step([0, 0, 0, 0], "anim"), self.webm, instant=True)
        self.wait_frame(stage)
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
