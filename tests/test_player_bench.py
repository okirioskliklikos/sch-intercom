"""Μέτρηση player σεναρίων MP3/MP4 (tools/player_bench): υπολογισμοί και φορητό zip."""
import datetime as _dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock
import zipfile

from tests.test_make_portable import fake_embed
from tools import make_portable as mp
from tools import player_bench as pb

GOOD = {"start_ms": 120.0, "frames": 357, "frames_pct": 99.2, "seek_ms": 300.0,
        "seek_error_ms": -33.0, "cpu_pct": 6.0, "cpu_core_pct": 24.0, "ram_mb": 180.0,
        "late_pct": 0.5, "max_gap_ms": 60.0}


class CalculationTests(unittest.TestCase):
    def test_cpu_and_frames(self):
        self.assertAlmostEqual(pb.cpu_percent(2.0, 10.0, 4), 5.0)
        self.assertEqual(pb.cpu_percent(1.0, 0.0, 4), 0.0)
        self.assertAlmostEqual(pb.frames_percent(300, 10.0, 30), 100.0)
        self.assertAlmostEqual(pb.frames_percent(330, 10.0, 30), 110.0)   # όχι κόψιμο στο 100
        self.assertEqual(pb.frames_percent(5, 0.0, 30), 0.0)

    def test_good_result_passes_all(self):
        rows = pb.checks(GOOD)
        self.assertEqual(len(rows), 6)
        self.assertTrue(all(ok for _t, ok, _d in rows), rows)

    def test_limits(self):
        cases = {"start_ms": 900.0, "frames_pct": 80.0, "seek_ms": 1500.0,
                 "seek_error_ms": 250.0, "cpu_pct": 40.0, "ram_mb": 900.0,
                 "late_pct": 5.0, "max_gap_ms": 400.0}
        for key, value in cases.items():
            with self.subTest(key=key):
                rows = pb.checks(dict(GOOD, **{key: value}))
                self.assertEqual(sum(1 for _t, ok, _d in rows if not ok), 1, rows)

    def test_fast_clock_fails_frames(self):
        rows = dict((t, ok) for t, ok, _d in pb.checks(dict(GOOD, frames_pct=150.0)))
        self.assertFalse(rows["Καρέ στην οθόνη"])

    def test_missing_values_fail(self):
        rows = pb.checks(dict(GOOD, start_ms=None, seek_ms=None, seek_error_ms=None,
                              cpu_pct=None, ram_mb=None, late_pct=None))
        self.assertEqual([ok for _t, ok, _d in rows], [False, True, False, False, False, False])

    def test_error_is_one_fail(self):
        self.assertEqual(pb.checks({"error": "λείπει βιβλιοθήκη"}),
                         [("Αναπαραγωγή", False, "λείπει βιβλιοθήκη")])

    def test_compare(self):
        text = pb.compare({"qt": dict(GOOD, cpu_pct=4.0), "qt-mf": dict(GOOD, cpu_pct=2.0),
                           "pyav": dict(GOOD, cpu_pct=9.0, max_gap_ms=30.0)})
        self.assertIn("CPU: A 4.0% / A3 2.0% / B 9.0% → A3", text)
        self.assertIn("μέγιστο κενό: A 60.0 ms / A3 60.0 ms / B 30.0 ms → B", text)
        self.assertIn("Δεν υπάρχουν", pb.compare({"qt": GOOD, "pyav": {"error": "x"}}))

    def test_smoothness(self):
        even = [i / 30 for i in range(31)]
        self.assertEqual(pb.smoothness(even, 30)[0], 0.0)
        self.assertAlmostEqual(pb.smoothness(even, 30)[1], 33.3, places=1)
        stalled = even[:10] + [t + 0.2 for t in even[10:]]
        late, gap = pb.smoothness(stalled, 30)
        self.assertAlmostEqual(late, 1 / 30 * 100)
        self.assertAlmostEqual(gap, 233.3, places=1)
        self.assertEqual(pb.smoothness([1.0], 30), (0.0, 0.0))

    def test_target_size_rule_20_percent(self):
        # σχολική οθόνη 1366×728 (μεγιστοποιημένο παράθυρο) → 1080p μικραίνει
        self.assertEqual(pb.target_size((1920, 1080), (1366, 728)), (1294, 728))
        # μόλις 10% μικρότερη: κανένα αντίγραφο
        self.assertIsNone(pb.target_size((1920, 1080), (1728, 972)))
        # ακριβώς 20%: αντίγραφο
        self.assertEqual(pb.target_size((1920, 1080), (1536, 864)), (1536, 864))
        # Φάσμα αριστερά: περιοχή μόνο στα δεξιά
        self.assertEqual(pb.target_size((1920, 1080), (890, 728)), (890, 500))

    def test_modes_env(self):
        self.assertEqual(pb.MODE_ENV["qt-mf"], {"QT_MEDIA_BACKEND": "windows"})
        self.assertEqual(pb.MODE_ENV["qt-dxva2"],
                         {"QT_FFMPEG_DECODING_HW_DEVICE_TYPES": "dxva2"})
        self.assertEqual(set(pb.MODES), set(pb.LABELS))

    def test_report_name(self):
        when = _dt.datetime(2026, 12, 20, 19, 5, 1)
        self.assertEqual(pb.report_name("PC 12/Γ", when), "player-PC_12_Γ-20261220-190501")

    def test_peak_ram_measured(self):
        value = pb.peak_ram_mb()
        self.assertIsNotNone(value)
        self.assertGreater(value, 1)


class EncoderTests(unittest.TestCase):
    def test_table(self):
        self.assertEqual(set(pb.ENCODER_KEYS), set(pb.ENCODER_LICENSE))
        self.assertEqual(pb.ENCODER_KEYS[-1], "libx264")          # GPL: μόνο σύγκριση, τελευταίος
        self.assertIn("GPL", pb.ENCODER_LICENSE["libx264"])
        self.assertEqual({e[2] for e in pb.ENCODERS if e[1].startswith("libvpx")}, {"webm"})

    def test_vp8_copy_is_video_only_and_smaller(self):
        import av
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            source = pb.make_sample(folder / "src.mp4", seconds=2, size=(320, 180),
                                    report=lambda *_: None)
            encoder = next(e for e in pb.ENCODERS if e[0] == "vp8")
            result = pb.derive_one(source, folder / "copy.webm", (160, 90), encoder)
            self.assertNotIn("error", result, result)
            with av.open(str(folder / "copy.webm")) as copy:
                self.assertEqual(len(copy.streams.audio), 0)
                frames = list(copy.decode(video=0))
            self.assertEqual((frames[0].width, frames[0].height), (160, 90))
            self.assertGreaterEqual(len(frames), 55)

    def test_missing_encoder_reports_error(self):
        fake = ("x", "no_such_codec", "mp4", "yuv420p", {})
        with tempfile.TemporaryDirectory() as folder:
            result = pb.derive_one(Path(folder) / "none.mp4", Path(folder) / "o.mp4", (2, 2), fake)
        self.assertIn("error", result)


class PortablePlayerTests(unittest.TestCase):
    def test_bat_is_ascii_and_runs_bench(self):
        mp.RUN_PLAYER_BAT.encode("ascii")
        self.assertIn(r'"%~dp0python\python.exe" "%~dp0app\tools\player_bench.py" '
                      r'--samples "%~dp0samples" --report-dir "%~dp0." %*', mp.RUN_PLAYER_BAT)
        self.assertIn("PySide6-Addons>=6.6,<7", mp.PLAYER_REQUIREMENTS)
        self.assertEqual(mp.PLAYER_SAMPLE, pb.SAMPLE_NAME)
        self.assertEqual(mp.PLAYER_SMALL, pb.SMALL_NAME)

    def test_build_layout(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            embed = folder / "embed.zip"
            embed.write_bytes(fake_embed())
            seen = {}

            def fake_install(target, version, requirements=mp.REQUIREMENTS):
                seen["requirements"] = requirements
                target.mkdir(parents=True, exist_ok=True)
                (target / "av.py").write_text("")

            def fake_sample(cache, report=print):
                cache.mkdir(parents=True, exist_ok=True)
                (cache / mp.PLAYER_SAMPLE).write_bytes(b"mp4")
                (cache / mp.PLAYER_SMALL).write_bytes(b"mp4")
                return cache / mp.PLAYER_SAMPLE

            with mock.patch.object(mp, "install_packages", fake_install), \
                    mock.patch.object(mp, "make_player_sample", fake_sample):
                result = mp.build(folder / "out", python_version="3.13.5", embed_zip=embed,
                                  report=lambda *_: None, player=True)
            self.assertEqual(result.name, mp.PLAYER_ZIP)
            with zipfile.ZipFile(result) as archive:
                names = set(archive.namelist())
        self.assertEqual(seen["requirements"], mp.PLAYER_REQUIREMENTS)
        base = mp.PLAYER_FOLDER
        for needed in ("run-player.bat", "README.txt", "app/tools/player_bench.py",
                       "app/tools/school_graphics_test.py", f"samples/{mp.PLAYER_SAMPLE}",
                       f"samples/{mp.PLAYER_SMALL}"):
            self.assertIn(f"{base}/{needed}", names)


if __name__ == "__main__":
    unittest.main()
