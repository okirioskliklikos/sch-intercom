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
        "seek_error_ms": -33.0, "cpu_pct": 6.0, "cpu_core_pct": 24.0, "ram_mb": 180.0}


class CalculationTests(unittest.TestCase):
    def test_cpu_and_frames(self):
        self.assertAlmostEqual(pb.cpu_percent(2.0, 10.0, 4), 5.0)
        self.assertEqual(pb.cpu_percent(1.0, 0.0, 4), 0.0)
        self.assertAlmostEqual(pb.frames_percent(300, 10.0, 30), 100.0)
        self.assertAlmostEqual(pb.frames_percent(330, 10.0, 30), 110.0)   # όχι κόψιμο στο 100
        self.assertEqual(pb.frames_percent(5, 0.0, 30), 0.0)

    def test_good_result_passes_all(self):
        rows = pb.checks(GOOD)
        self.assertEqual(len(rows), 5)
        self.assertTrue(all(ok for _t, ok, _d in rows), rows)

    def test_limits(self):
        cases = {"start_ms": 900.0, "frames_pct": 80.0, "seek_ms": 1500.0,
                 "seek_error_ms": 250.0, "cpu_pct": 40.0, "ram_mb": 900.0}
        for key, value in cases.items():
            with self.subTest(key=key):
                rows = pb.checks(dict(GOOD, **{key: value}))
                self.assertEqual(sum(1 for _t, ok, _d in rows if not ok), 1, rows)

    def test_fast_clock_fails_frames(self):
        rows = dict((t, ok) for t, ok, _d in pb.checks(dict(GOOD, frames_pct=150.0)))
        self.assertFalse(rows["Καρέ στην οθόνη"])

    def test_missing_values_fail(self):
        rows = pb.checks(dict(GOOD, start_ms=None, seek_ms=None, seek_error_ms=None,
                              cpu_pct=None, ram_mb=None))
        self.assertEqual([ok for _t, ok, _d in rows], [False, True, False, False, False])

    def test_error_is_one_fail(self):
        self.assertEqual(pb.checks({"error": "λείπει βιβλιοθήκη"}),
                         [("Αναπαραγωγή", False, "λείπει βιβλιοθήκη")])

    def test_compare(self):
        text = pb.compare({"qt": dict(GOOD, cpu_pct=4.0), "pyav": dict(GOOD, cpu_pct=9.0)})
        self.assertIn("CPU A 4.0% / B 9.0% → A", text)
        self.assertIn("RAM A 180.0 MB / B 180.0 MB → ίδια", text)
        self.assertIn("Δεν υπάρχουν", pb.compare({"qt": GOOD, "pyav": {"error": "x"}}))

    def test_report_name(self):
        when = _dt.datetime(2026, 12, 20, 19, 5, 1)
        self.assertEqual(pb.report_name("PC 12/Γ", when), "player-PC_12_Γ-20261220-190501")

    def test_peak_ram_measured(self):
        value = pb.peak_ram_mb()
        self.assertIsNotNone(value)
        self.assertGreater(value, 1)


class PortablePlayerTests(unittest.TestCase):
    def test_bat_is_ascii_and_runs_bench(self):
        mp.RUN_PLAYER_BAT.encode("ascii")
        self.assertIn(r'"%~dp0python\python.exe" "%~dp0app\tools\player_bench.py" '
                      r'--samples "%~dp0samples" --report-dir "%~dp0." %*', mp.RUN_PLAYER_BAT)
        self.assertIn("PySide6-Addons>=6.6,<7", mp.PLAYER_REQUIREMENTS)
        self.assertEqual(mp.PLAYER_SAMPLE, pb.SAMPLE_NAME)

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
                       "app/tools/school_graphics_test.py", f"samples/{mp.PLAYER_SAMPLE}"):
            self.assertIn(f"{base}/{needed}", names)


if __name__ == "__main__":
    unittest.main()
