"""Ζωντανή ανακοίνωση Α3: παράθυρο ανακοίνωσης στον Client (client/popup.py, qt_popup.py)."""
from __future__ import annotations

import array
import datetime as dt
import math
from pathlib import Path
import random
import tempfile
import time
from unittest import TestCase, skipUnless

import numpy as np

from client import popup as pp
from client import status as st
from client.install_paths import load_settings, save_settings

try:
    import os
    if not os.environ.get("DISPLAY") or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        from shared.ui.offscreen import use_offscreen
        use_offscreen()
    from PySide6.QtWidgets import QApplication  # noqa: F401
    HAVE_QT = True
except ImportError:  # pragma: no cover — χωρίς PySide6
    HAVE_QT = False


def _have_gl() -> bool:
    if not HAVE_QT:
        return False
    from client.qt_client import setup_application
    setup_application()
    from client.qt_spectrum_gl import gl_info
    return gl_info() is not None


HAVE_GL = _have_gl()


class Clock:
    def __init__(self, now: float = 100.0):
        self.now = now

    def __call__(self) -> float:
        return self.now


def tone(freq: float, seconds: float = .5, rate: int = pp.RATE, amp: float = .5) -> bytes:
    t = np.arange(int(seconds * rate)) / rate
    return (np.sin(2 * np.pi * freq * t) * amp * 32767).astype(np.int16).tobytes()


class TapTests(TestCase):
    def test_latest_returns_last_samples_in_order(self):
        clock = Clock()
        tap = pp.AudioTap(clock=clock)
        tap.write(np.arange(100, dtype=np.int16).tobytes())
        tap.write(np.arange(100, 200, dtype=np.int16).tobytes())
        out = tap.latest(50)
        self.assertTrue(np.allclose(out * 32768, np.arange(150, 200)))
        # Περισσότερα από όσα γράφτηκαν: μηδενικά μπροστά.
        out = tap.latest(300)
        self.assertTrue(np.all(out[:100] == 0))
        self.assertAlmostEqual(float(out[-1] * 32768), 199)

    def test_ring_wraps(self):
        tap = pp.AudioTap(seconds=0.01, clock=Clock())     # 160 δείγματα
        tap.write(np.arange(150, dtype=np.int16).tobytes())
        tap.write(np.arange(150, 250, dtype=np.int16).tobytes())
        out = tap.latest(160) * 32768
        self.assertTrue(np.allclose(out, np.arange(90, 250)))

    def test_48k_is_downsampled(self):
        tap = pp.AudioTap(clock=Clock())
        tap.write(np.full(4800, 3000, np.int16).tobytes(), 48_000)
        out = tap.latest(2000)
        self.assertEqual(int(np.count_nonzero(out)), 1600)       # 0,1 s στα 16 kHz

    def test_stale_audio_is_silence(self):
        clock = Clock()
        tap = pp.AudioTap(clock=clock)
        tap.write(tone(440))
        self.assertGreater(np.abs(tap.latest(320)).max(), .1)
        clock.now += pp.TAP_STALE_SECONDS + .01
        self.assertEqual(np.abs(tap.latest(320)).max(), 0)

    def test_output_delay_follows_what_is_heard(self):
        clock = Clock()
        tap = pp.AudioTap(clock=clock)
        tap.delay = 0.1                         # 1600 δείγματα στην κάρτα ήχου
        tap.write(np.zeros(1600, np.int16).tobytes())
        tap.write(np.full(1600, 10000, np.int16).tobytes())
        self.assertEqual(np.abs(tap.latest(320)).max(), 0)       # ακόμη στην κάρτα
        clock.now += 0.1
        self.assertGreater(np.abs(tap.latest(320)).max(), .2)

    def test_taps_sum_voice_and_chime(self):
        taps = pp.Taps(clock=Clock())
        taps.voice.write(np.full(320, 1000, np.int16).tobytes())
        taps.chime.write(np.full(960, 2000, np.int16).tobytes(), 48_000)
        self.assertAlmostEqual(float(taps.latest(1)[0] * 32768), 3000, places=0)


class SimpleAnimationTests(TestCase):
    def test_level_scale(self):
        self.assertEqual(pp.level_of(np.zeros(640, np.float32)), 0)
        loud = np.frombuffer(tone(300, amp=.9), np.int16).astype(np.float32) / 32768
        self.assertGreater(pp.level_of(loud[:640]), .95)
        quiet = loud * 10 ** (-30 / 20)
        self.assertLess(pp.level_of(quiet[:640]), .45)

    def test_meter_attack_fast_release_slow(self):
        meter = pp.LevelMeter()
        loud = np.full(640, .5, np.float32)
        meter.update(loud, .04)
        up = meter.level
        self.assertGreater(up, .5)               # 18/s × 40 ms
        meter.update(np.zeros(640, np.float32), .04)
        self.assertGreater(meter.level, up * .75)  # 5/s: πέφτει αργά

    def test_ripples_follow_level_at_birth(self):
        ripples = pp.Ripples(random.Random(1))
        quiet = ripples.update(0.0, 0.0)
        self.assertEqual(len(quiet), 1)
        wave = ripples.waves[0]
        self.assertAlmostEqual(wave.reach, pp.REACH_MIN)
        self.assertAlmostEqual(wave.alpha, pp.ALPHA_QUIET)
        self.assertAlmostEqual(wave.life, pp.LIFE_QUIET)
        # Πάνω από 70%: νέο κύμα αμέσως, με μέγιστη απόσταση και αδιαφάνεια.
        ripples.update(0.3, 1.0)
        loud = ripples.waves[-1]
        self.assertEqual(len(ripples.waves), 2)
        self.assertAlmostEqual(loud.reach, pp.REACH_MAX)
        self.assertAlmostEqual(loud.alpha, pp.ALPHA_LOUD)
        self.assertAlmostEqual(loud.life, pp.LIFE_LOUD)
        self.assertEqual((pp.REACH_MIN, pp.REACH_MAX), (15, 65))
        # Συνεχώς δυνατά: όχι νέο κύμα σε κάθε καρέ (μόνο ανά ριπή ή τυχαία 0,7–1,4 s).
        for frame in range(1, 10):
            ripples.update(0.3 + frame * .04, 1.0)
        self.assertEqual(len(ripples.waves), 2)

    def test_ripple_grows_and_fades(self):
        ripples = pp.Ripples(random.Random(1))
        ripples.update(0.0, .5)
        ripples.next_spawn = math.inf
        radius0, alpha0 = ripples.update(0.01, .5)[0]
        radius1, alpha1 = ripples.update(1.5, .5)[0]
        self.assertGreater(radius1, radius0)
        self.assertLess(alpha1, alpha0)
        self.assertEqual(ripples.update(5.0, .5), [])

    def test_idle_gap_is_random_between_limits(self):
        ripples = pp.Ripples(random.Random(2))
        ripples.update(0.0, 0.0)
        self.assertGreaterEqual(ripples.next_spawn, .7)
        self.assertLessEqual(ripples.next_spawn, 1.4)


class SpectrumTests(TestCase):
    def test_particle_buffer_matches_html(self):
        from client import spectrum_particles as rain

        raw = rain.particle_data()
        self.assertIs(raw, rain.particle_data())
        data = np.frombuffer(raw, np.float32).reshape(239, 91, 7)
        # Πρώτη τελεία και ανεξάρτητες ταχύτητες στην ίδια ακτίνα.
        np.testing.assert_allclose(data[0, 0, [4, 6]], [.826473856, 2.658910816])
        self.assertTrue(np.all(np.ptp(data[:, :, 5], axis=1) > 0))
        self.assertTrue(np.all((data[:, :, 4] >= 0) & (data[:, :, 4] < 1)))
        np.testing.assert_allclose(np.linalg.norm(data[:, :, :2], axis=2), 1, atol=1e-6)
        self.assertEqual((rain.SPEED, rain.GAIN, rain.CENTER), (1.2, 1.5, .31))

    def test_tone_raises_its_band(self):
        spectrum = pp.Spectrum()
        samples = np.frombuffer(tone(1000), np.int16).astype(np.float32) / 32768
        for _ in range(6):
            levels = spectrum.update(samples)
        edges = np.geomspace(45, 7800, pp.BANDS + 1)
        band = int(np.searchsorted(edges, 1000)) - 1
        self.assertEqual(int(np.argmax(levels)), band)
        self.assertGreater(levels[band], .5)

    def test_silence_is_flat_and_ribbon_shape(self):
        spectrum = pp.Spectrum()
        levels = spectrum.update(np.zeros(100, np.float32))
        self.assertEqual(float(levels.max()), 0)
        self.assertEqual(pp.ribbon(levels).shape, (pp.POINTS,))
        self.assertLessEqual(float(pp.ribbon(np.ones(pp.BANDS)).max()), pp.WAVE_HEIGHT + 1e-6)

    def test_idle_bumps_stay_small(self):
        bumps = pp.IdleBumps(random.Random(4))
        for frame in range(50):
            spans = bumps.update(frame / pp.FPS)
        self.assertTrue(all(np.abs(span).max() <= 5.5 for span in spans))


class CpuTests(TestCase):
    def test_percent_of_whole_machine(self):
        wall, cpu = Clock(0.0), Clock(0.0)
        meter = pp.CpuMeter(process_time=cpu, clock=wall, cpus=4)
        self.assertIsNone(meter.stop())
        meter.start()
        wall.now, cpu.now = 10.0, 2.0
        seconds, percent = meter.stop()
        self.assertEqual(seconds, 10.0)
        self.assertAlmostEqual(percent, 5.0)     # 2 s CPU / (10 s × 4 πυρήνες)
        self.assertFalse(meter.running)


class ChoiceTests(TestCase):
    def make(self, settings=None):
        self.saved, self.notified = [], []
        return pp.AnimationChoice(settings, save=lambda **f: self.saved.append(f),
                                  on_auto=self.notified.append,
                                  today=lambda: dt.date(2026, 12, 1))

    def test_defaults_and_cleaning(self):
        choice = self.make({"animation": "rainbow", "spectrum_checks": 9,
                            "animation_auto": "x"})
        self.assertEqual((choice.mode, choice.checks, choice.auto), (pp.SPECTRUM, 0, None))
        self.assertTrue(choice.should_measure)

    def test_only_first_three_uses_are_measured(self):
        choice = self.make()
        for _ in range(3):
            self.assertFalse(choice.measured(20.0, 4.0))
        self.assertEqual(choice.checks, 3)
        self.assertFalse(choice.should_measure)
        self.assertFalse(choice.measured(20.0, 50.0))   # μετά τις 3: ποτέ ξανά
        self.assertEqual(choice.mode, pp.SPECTRUM)
        self.assertEqual(self.notified, [])

    def test_short_use_does_not_count(self):
        choice = self.make()
        self.assertFalse(choice.measured(pp.CPU_MIN_SECONDS - .1, 80.0))
        self.assertEqual(choice.checks, 0)
        self.assertEqual(self.saved, [])

    def test_over_limit_switches_permanently_and_notifies_once(self):
        choice = self.make()
        self.assertFalse(choice.measured(10.0, 6.0))
        self.assertTrue(choice.measured(10.0, 17.04))
        self.assertEqual(choice.mode, pp.SIMPLE)
        self.assertEqual(choice.auto, {"reason": "cpu", "percent": 17.0, "date": "2026-12-01"})
        self.assertEqual(len(self.notified), 1)
        self.assertEqual(self.saved[-1], {"animation": "simple",
                                          "animation_auto": {"reason": "cpu", "percent": 17.0,
                                                             "date": "2026-12-01"},
                                          "spectrum_checks": 2})
        self.assertFalse(choice.measured(10.0, 50.0))    # στο «Απλό» δεν μετράει
        self.assertEqual(len(self.notified), 1)

    def test_user_picks_spectrum_again_without_new_measuring(self):
        choice = self.make({"animation": "simple", "spectrum_checks": 1,
                            "animation_auto": {"percent": 17, "date": "2026-12-01"}})
        choice.choose(pp.SPECTRUM)
        self.assertEqual((choice.mode, choice.auto, choice.checks), (pp.SPECTRUM, None, 3))
        self.assertFalse(choice.should_measure)
        choice.choose(pp.SIMPLE)
        self.assertEqual((choice.mode, choice.auto), (pp.SIMPLE, None))
        with self.assertRaises(ValueError):
            choice.choose("rainbow")

    def test_settings_file_round_trip(self):
        folder = Path(tempfile.mkdtemp())
        self.assertEqual(load_settings(folder)["animation"], "spectrum")
        choice = pp.AnimationChoice(load_settings(folder),
                                    save=lambda **f: save_settings(folder, **f),
                                    today=lambda: dt.date(2026, 12, 1))
        choice.measured(5.0, 17.0)
        again = pp.AnimationChoice(load_settings(folder))
        self.assertEqual((again.mode, again.checks), (pp.SIMPLE, 1))
        self.assertEqual(again.auto["percent"], 17.0)

    def test_no_gl_is_permanent_without_notification(self):
        choice = self.make()
        changed = []
        choice.on_change = lambda: changed.append(choice.mode)
        choice.no_gl("χωρίς OpenGL")
        self.assertEqual((choice.mode, choice.auto), (pp.SIMPLE, {"reason": "gl",
                                                                   "date": "2026-12-01"}))
        self.assertEqual((self.notified, changed), ([], [pp.SIMPLE]))
        self.assertEqual(self.saved[-1]["animation_auto"]["reason"], "gl")
        choice.no_gl()                                   # ήδη «Απλό»: τίποτα
        self.assertEqual(len(changed), 1)
        self.assertIn("OpenGL", pp.auto_text(choice.auto))

    def test_old_auto_format_means_cpu(self):
        choice = self.make({"animation": "simple",
                            "animation_auto": {"percent": 17, "date": "2026-12-01"}})
        self.assertEqual(choice.auto, {"reason": "cpu", "percent": 17.0, "date": "2026-12-01"})
        self.assertIsNone(st.clean_animation_auto({"reason": "cpu"}))
        self.assertIsNone(st.clean_animation_auto({"reason": "x", "percent": 3}))

    def test_auto_text(self):
        text = pp.auto_text({"percent": 17.0, "date": "2026-12-01"})
        self.assertIn("(μετρήθηκε 1/12/2026: 17%)", text)
        self.assertTrue(text.startswith("Ενεργοποιήθηκε αυτόματα το «Απλό»"))


class PresenceTests(TestCase):
    def test_closes_one_second_after_sound_ends(self):
        clock = Clock()
        busy = {"value": True}
        presence = pp.Presence(clock=clock)
        presence.attach(lambda: busy["value"])
        presence.set_active(True)
        self.assertFalse(presence.should_close())
        presence.set_active(False)                 # STREAM_STOP· ο ήχος λήξης παίζει
        clock.now += 5
        self.assertFalse(presence.should_close())
        busy["value"] = False                      # τέλος ήχου λήξης
        self.assertFalse(presence.should_close())
        clock.now += .99
        self.assertFalse(presence.should_close())
        clock.now += .02
        self.assertTrue(presence.should_close())

    def test_without_audio_session(self):
        clock = Clock()
        presence = pp.Presence(clock=clock)
        self.assertFalse(presence.playing())
        presence.attach(lambda: 1 / 0)             # σφάλμα → δεν παίζει
        self.assertFalse(presence.playing())


class StatusRowTests(TestCase):
    def test_animation_row_under_scale(self):
        snap = st.ClientStatus(room="C2627-Γ1", name="Board1", scale=90,
                               animation={"mode": "simple",
                                          "auto": {"percent": 17.0}}).snapshot()
        rows = st.info_rows(snap)
        labels = [row["label"] for row in rows]
        self.assertEqual(labels.index("Animation"), labels.index("Κλίμακα") + 1)
        row = rows[labels.index("Animation")]
        self.assertEqual((row["value"], row["note"], row["note_tone"], row["action"]),
                         ("Απλό", "· αυτόματα (Φάσμα > 15% CPU)", "wait", st.ACTION_ANIMATION))
        snap["animation"] = {"mode": "spectrum", "auto": None}
        row = [r for r in st.info_rows(snap) if r["label"] == "Animation"][0]
        self.assertEqual((row["value"], row["note"]), ("Φάσμα", ""))
        snap["animation"] = None                   # χωρίς παράθυρο (π.χ. χωρίς numpy)
        self.assertNotIn("Animation", [r["label"] for r in st.info_rows(snap)])


class ChimeTapTests(TestCase):
    def test_chime_player_feeds_tap(self):
        from shared.chime import ChimePlayer

        class Stream:
            active = True

            def __init__(self, callback):
                self.callback = callback

            def start(self):
                pass

            def stop(self):
                self.active = False

            def close(self):
                pass

        streams = []
        taps = pp.Taps(clock=Clock())
        player = ChimePlayer(output=lambda cb: streams.append(Stream(cb)) or streams[-1],
                             tap=taps.chime)
        folder = Path(tempfile.mkdtemp())
        path = folder / "x.mp3"
        path.write_bytes(b"x")
        player._cache[(str(path), 1, path.stat().st_mtime_ns)] = array.array(
            "h", [5000] * 4800)
        player.play(path)
        out = bytearray(960 * 2)
        streams[0].callback(out, 960, None, None)
        self.assertGreater(np.abs(taps.latest(320)).max(), .1)


@skipUnless(HAVE_QT, "PySide6")
class FitScaleTests(TestCase):
    """Μέγεθος ανάλογο της οθόνης (απόφαση χρήστη 2/12/2026): 50% του πλάτους, όχι μικρότερο."""

    def test_half_screen_never_smaller_than_client_scale(self):
        self.assertAlmostEqual(pp.fit_scale(1.0, 1920) * pp.POPUP_W, 960)
        self.assertAlmostEqual(pp.fit_scale(0.9, 2560) * pp.POPUP_W, 1280)
        self.assertEqual(pp.fit_scale(1.0, 1280), 1.0)       # μικρή οθόνη: όπως πριν
        self.assertEqual(pp.fit_scale(1.5, 1920), 1.5)         # μεγάλη κλίμακα Client
        self.assertEqual(pp.fit_scale(1.0, 0), 1.0)


class PopupWindowTests(TestCase):
    @classmethod
    def setUpClass(cls):
        from client.qt_client import setup_application
        cls.app = setup_application()

    def make(self, settings=None, *, cpu=None, gl=lambda: None):
        from client.qt_popup import AnnouncementPopup
        self.clock = Clock()
        self.taps = pp.Taps(clock=self.clock)
        self.presence = pp.Presence(clock=self.clock)
        self.choice = pp.AnimationChoice(settings, today=lambda: dt.date(2026, 12, 1))
        popup = AnnouncementPopup(self.taps, self.choice, self.presence, clock=self.clock,
                                  cpu=cpu, rng=random.Random(5), gl=gl)
        self.addCleanup(popup.deleteLater)
        return popup

    def test_system_frame_takes_focus_and_stays_on_top(self):
        """Πλαίσιο συστήματος με τίτλο/εικονίδιο/✕, παίρνει την εστίαση (απόφαση 1/12/2026)."""
        from PySide6.QtCore import Qt
        popup = self.make()
        self.assertFalse(popup.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        flags = popup.windowFlags()
        for flag in (Qt.WindowType.WindowStaysOnTopHint, Qt.WindowType.WindowTitleHint,
                     Qt.WindowType.WindowCloseButtonHint):
            self.assertTrue(flags & flag, flag)
        for flag in (Qt.WindowType.WindowDoesNotAcceptFocus, Qt.WindowType.FramelessWindowHint,
                     Qt.WindowType.WindowMinimizeButtonHint,
                     Qt.WindowType.WindowMaximizeButtonHint):
            self.assertFalse(flags & flag, flag)
        self.assertEqual(popup.windowTitle(), pp.TITLE)
        self.assertFalse(popup.windowIcon().isNull())
        self.assertEqual((popup.width(), popup.height()), (pp.POPUP_W, pp.CONTENT_H))

    def test_window_follows_screen_but_text_does_not(self):
        from unittest import mock
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QGuiApplication
        popup = self.make({"animation": "simple"})
        font_pt = popup.font().pointSizeF()
        screen = QGuiApplication.primaryScreen()
        with mock.patch.object(type(screen), "availableGeometry",
                               return_value=QRect(0, 0, 1920, 1040)):
            self.presence.set_active(True)
            popup.begin()
        self.assertEqual((popup.width(), popup.height()),
                         (960, round(pp.CONTENT_H * 960 / pp.POPUP_W)))
        self.assertAlmostEqual(popup.scale, 960 / pp.POPUP_W)
        self.assertEqual(popup.font().pointSizeF(), font_pt)   # το κείμενο δεν μεγαλώνει
        self.assertEqual(popup.dump()["scale"], round(960 / pp.POPUP_W, 3))
        popup.finish()

    def test_close_is_ignored_while_announcement_plays(self):
        """✕/Alt+F4 όσο παίζει η ανακοίνωση: τίποτα· μετά το τέλος: κρύβει."""
        popup = self.make({"animation": "simple"})
        self.presence.set_active(True)
        popup.begin()
        self.assertFalse(popup.close())          # το ✕ του συστήματος → closeEvent
        self.assertTrue(popup.isVisible())
        self.assertEqual(popup.close_blocked, 1)
        self.assertFalse(popup.dismissed)
        self.presence.set_active(False)          # τέλος· ο ήχος λήξης ακόμη παίζει
        busy = [True]
        self.presence.attach(lambda: busy[0])
        popup.close()
        self.assertTrue(popup.isVisible())
        self.assertEqual(popup.close_blocked, 2)
        from PySide6.QtCore import Qt
        popup.setWindowState(Qt.WindowState.WindowMinimized)   # ελαχιστοποίηση στη διάρκεια
        self.app.processEvents()
        self.app.processEvents()
        self.assertFalse(popup.isMinimized())
        busy[0] = False                          # ο ήχος τελείωσε: το ✕ κρύβει
        popup.close()
        self.assertFalse(popup.isVisible())
        self.assertTrue(popup.dismissed)
        self.assertGreaterEqual(popup.dump()["close_blocked"], 2)

    def test_opens_animates_and_closes_after_sound(self):
        popup = self.make({"animation": "simple"})
        self.presence.set_active(True)
        popup.begin()
        self.assertTrue(popup.isVisible())
        self.assertEqual(popup.mode, pp.SIMPLE)
        self.assertTrue(popup.timer.isActive())
        self.taps.voice.write(tone(300, .1, amp=.9))
        popup.tick()
        self.assertTrue(popup._ripples)
        self.assertFalse(popup.grab().isNull())
        self.presence.set_active(False)
        popup.tick()
        self.assertTrue(popup.isVisible())
        self.clock.now += pp.CLOSE_AFTER_SECONDS
        popup.tick()
        self.assertFalse(popup.isVisible())
        self.assertFalse(popup.timer.isActive())

    def test_without_opengl_spectrum_becomes_simple_for_good(self):
        wall, cpu = Clock(0.0), Clock(0.0)
        meter = pp.CpuMeter(process_time=cpu, clock=wall, cpus=1)
        popup = self.make(cpu=meter)                    # gl() → None
        self.presence.set_active(True)
        popup.begin()
        self.assertEqual(popup.mode, pp.SIMPLE)
        self.assertFalse(meter.running)
        self.assertEqual(self.choice.mode, pp.SIMPLE)
        self.assertEqual(self.choice.auto["reason"], "gl")
        self.assertIsNone(popup.stage)
        popup.finish()

    @skipUnless(HAVE_GL, "χρειάζεται OpenGL για ανάγνωση των καρέ")
    def test_spectrum_particles_move_in_silence(self):
        from unittest.mock import patch
        from client.qt_spectrum_gl import SpectrumGL

        stage = SpectrumGL(1.25)
        self.addCleanup(stage.close)
        stage.resize(280, 280)
        stage.show()

        def sample(seconds):
            with patch("client.qt_spectrum_gl.time") as clock:
                clock.monotonic.return_value = stage._rain_start + seconds
                image = stage.grabFramebuffer()
            self.assertTrue(stage.ok, stage.error)
            self.assertFalse(image.isNull())
            cx, cy = image.width() // 2, image.height() // 2
            radius = pp.RADIUS * stage.scale * stage.devicePixelRatioF()
            pixels = []
            for x in range(-int(radius * .7), int(radius * .7)):
                for y in range(-int(radius * .7), int(radius * .7)):
                    distance = math.hypot(x, y) / radius
                    color = image.pixelColor(cx + x, cy + y)
                    if distance < .28:
                        self.assertEqual(color.name(), "#ffffff")
                    elif .42 < distance < .75:
                        pixels.append(color.green())
            return pixels

        first = sample(0)
        self.assertLess(min(first), 240)
        self.assertNotEqual(first, sample(1 / pp.FPS))

    @skipUnless(HAVE_GL, "χωρίς OpenGL (π.χ. offscreen· το .sh τρέχει τα tests σε Xvfb)")
    def test_spectrum_on_gpu_measures_cpu_and_switches(self):
        from client.qt_spectrum_gl import SpectrumGL, gl_info
        wall, cpu = Clock(0.0), Clock(0.0)
        meter = pp.CpuMeter(process_time=cpu, clock=wall, cpus=1)
        popup = self.make(cpu=meter, gl=gl_info)
        switched = []
        self.choice.on_auto = switched.append
        self.presence.set_active(True)
        popup.begin()
        self.assertEqual(popup.mode, pp.SPECTRUM)
        self.assertIsInstance(popup.stage, SpectrumGL)
        self.assertTrue(meter.running)
        self.taps.voice.write(tone(1000, .3))
        popup.tick()
        self.assertGreater(float(popup._ribbon.max()), 0)
        image = popup.stage.grabFramebuffer()
        self.assertTrue(popup.stage.ok, popup.stage.error)
        center = image.pixelColor(image.width() // 2, image.height() // 2)
        self.assertEqual(center.name(), "#ffffff")
        purple = sum(1 for x in range(0, image.width(), 3) for y in range(0, image.height(), 3)
                     if image.pixelColor(x, y).blue() > image.pixelColor(x, y).green() + 40)
        self.assertGreater(purple, 50)
        wall.now, cpu.now = 10.0, 2.0             # 20%
        popup.dismiss()                           # κρύβεται, η μέτρηση κλείνει
        self.assertFalse(popup.isVisible())
        self.assertTrue(popup.dismissed)
        self.assertEqual(self.choice.mode, pp.SIMPLE)
        self.assertEqual(len(switched), 1)
        popup.begin()                             # επόμενη ανακοίνωση: «Απλό», χωρίς μέτρηση
        self.assertEqual(popup.mode, pp.SIMPLE)
        self.assertFalse(popup.stage.isVisible())
        self.assertFalse(meter.running)
        popup.finish()

    def test_shader_failure_falls_back_to_simple(self):
        popup = self.make(gl=lambda: {"renderer": "test"})
        self.presence.set_active(True)
        popup.begin()
        popup._gl_failed("0:1: error")
        self.assertEqual((popup.mode, self.choice.mode), (pp.SIMPLE, pp.SIMPLE))
        self.assertEqual(self.choice.auto["reason"], "gl")
        self.assertFalse(popup.stage.isVisible())
        popup.tick()
        self.assertTrue(popup._ripples)
        popup.finish()

    def test_reselect_spectrum_after_shader_failure_gets_new_stage(self):
        """Επανεπιλογή «Φάσμα» μετά από αποτυχία shader: νέο widget OpenGL, όχι το
        αποτυχημένο (ok=False, δεν ζωγραφίζει)· νέα αποτυχία → πάλι «Απλό»."""
        popup = self.make(gl=lambda: {"renderer": "test"})
        self.presence.set_active(True)
        popup.begin()
        failed = popup.stage
        failed.ok = False
        popup._gl_failed("0:1: error")
        popup.finish()
        self.choice.choose(pp.SPECTRUM)           # ο χρήστης ξαναδιαλέγει «Φάσμα»
        popup.begin()
        self.assertEqual(popup.mode, pp.SPECTRUM)
        self.assertIsNotNone(popup.stage)
        self.assertIsNot(popup.stage, failed)
        self.assertIsNone(failed.parent())
        self.assertFalse(popup._stage_failed)
        from client.qt_spectrum_gl import gl_info
        if gl_info() is not None:                  # πραγματικό OpenGL: το νέο ζωγραφίζει
            popup.stage.grabFramebuffer()
            self.assertTrue(popup.stage.ok, popup.stage.error)
        popup._gl_failed("0:1: error again")
        self.assertEqual((popup.mode, self.choice.mode), (pp.SIMPLE, pp.SIMPLE))
        popup.finish()

    def test_controller_once_per_announcement(self):
        from client.qt_popup import PopupController
        popup = self.make()
        controller = PopupController(popup)
        self.presence.set_active(True)
        controller.update(None)
        self.assertFalse(popup.isVisible())
        controller.update(1000.0)
        self.assertTrue(popup.isVisible())
        popup.dismiss()
        controller.update(1000.0)                 # ίδια ανακοίνωση: μένει κλειστό
        self.assertFalse(popup.isVisible())
        controller.update(2000.0)
        self.assertTrue(popup.isVisible())
        popup.finish()

    def test_preview_frames(self):
        from client.qt_popup import preview_pixmap
        for mode in pp.MODES:
            pixmap = preview_pixmap(mode, 48)
            self.assertEqual(pixmap.width(), 96)
            image = pixmap.toImage()
            painted = sum(image.pixelColor(x, y).alpha() > 0
                          for x in range(0, 96, 4) for y in range(0, 96, 4))
            self.assertGreater(painted, 20, mode)


@skipUnless(HAVE_QT, "PySide6")
class TrayPopupTests(TestCase):
    @classmethod
    def setUpClass(cls):
        from client.qt_client import setup_application
        cls.app = setup_application()

    def make(self, settings=None, gl=lambda: {"renderer": "test", "vendor": "v",
                                              "version": "2.1"}):
        from client.qt_client import ClientTray
        folder = Path(tempfile.mkdtemp())
        self.saved = []
        choice = pp.AnimationChoice(settings, save=lambda **f: self.saved.append(f),
                                    today=lambda: dt.date(2026, 12, 1))
        parts = {"taps": pp.Taps(), "presence": pp.Presence(), "choice": choice,
                 "gl": gl}
        status = st.ClientStatus(room="C2627-Γ1", name="Board1", scale=100,
                                 animation={"mode": choice.mode, "auto": choice.auto})
        history = st.History(folder / st.HISTORY_FILE).load()
        tray = ClientTray(status, history, tray_available=True, popup=parts,
                          dump_file=folder / "dump.json")
        self.addCleanup(tray.window.deleteLater)
        self.addCleanup(tray.popup.deleteLater)
        return status, tray, parts

    def flush(self):
        self.app.processEvents()
        self.app.processEvents()

    def test_live_since_opens_popup(self):
        status, tray, parts = self.make()
        parts["presence"].set_active(True)
        status.update(live_since=time.time())
        self.flush()
        self.assertTrue(tray.popup.isVisible())
        self.assertTrue(tray.dump()["popup"]["visible"])
        tray.popup.finish()

    def test_auto_switch_toast_once_and_info_row(self):
        status, tray, parts = self.make()
        parts["choice"].measured(10.0, 25.0)
        self.flush()
        self.assertEqual(tray.toasts, [(pp.TOAST_TITLE, pp.TOAST_TEXT)])
        rows = {r["label"]: r for r in tray.window.dump()["info_rows"]}
        self.assertEqual(rows["Animation"]["value"], "Απλό")
        self.assertEqual(rows["Animation"]["note"], pp.AUTO_NOTE)
        parts["choice"].measured(10.0, 25.0)
        self.assertEqual(len(tray.toasts), 1)

    def test_animation_dialog(self):
        from client.qt_client import AnimationDialog
        status, tray, parts = self.make({"animation": "simple", "spectrum_checks": 1,
                                         "animation_auto": {"percent": 17,
                                                            "date": "2026-12-01"}})
        seen = {}

        def hook(dialog):
            self.assertIsInstance(dialog, AnimationDialog)
            self.assertFalse(dialog.windowIcon().isNull())
            self.assertEqual(dialog.windowTitle(), pp.DIALOG_TITLE)
            self.assertIsNotNone(dialog.note)
            seen["note"] = dialog.note_text.text()
            self.assertEqual(dialog.chosen, pp.SIMPLE)
            self.assertEqual(dialog.cards[pp.SIMPLE].property("selected"), True)
            # «Άκυρο» τέρμα δεξιά (κανόνας χρήστη 1/12/2026).
            dialog.show()
            self.flush()
            order = sorted((dialog.cancel, dialog.accept_button),
                           key=lambda b: b.mapTo(dialog, b.rect().topLeft()).x())
            self.assertEqual([b.text() for b in order], [pp.DIALOG_APPLY, "Άκυρο"])
            from PySide6.QtCore import Qt
            from PySide6.QtTest import QTest
            QTest.mouseClick(dialog.cards[pp.SPECTRUM], Qt.MouseButton.LeftButton)
            self.assertEqual(dialog.chosen, pp.SPECTRUM)
            return 1

        tray.dialog_hook = hook
        tray.action(st.ACTION_ANIMATION)
        self.assertIn("17%", seen["note"])
        self.assertEqual(parts["choice"].snapshot(),
                         {"mode": pp.SPECTRUM, "auto": None, "checks": pp.SPECTRUM_CHECKS,
                          "last": None})
        self.assertEqual(status.snapshot()["animation"], {"mode": pp.SPECTRUM, "auto": None})
        self.assertEqual(self.saved[-1]["animation"], pp.SPECTRUM)

    def test_no_opengl_at_start_means_simple_with_note(self):
        status, tray, parts = self.make(gl=lambda: None)
        self.flush()
        self.assertEqual(parts["choice"].mode, pp.SIMPLE)
        self.assertEqual(tray.toasts, [])
        self.assertIsNone(tray.dump()["gl"])
        rows = {r["label"]: r for r in tray.window.dump()["info_rows"]}
        self.assertEqual((rows["Animation"]["value"], rows["Animation"]["note"]),
                         ("Απλό", st.ANIMATION_GL_NOTE))

    def test_no_popup_without_parts(self):
        from client.qt_client import ClientTray
        folder = Path(tempfile.mkdtemp())
        tray = ClientTray(st.ClientStatus(), st.History(folder / "h.jsonl"),
                          tray_available=True)
        self.addCleanup(tray.window.deleteLater)
        self.assertIsNone(tray.popup)
        self.assertIsNone(tray.animation_dialog())

