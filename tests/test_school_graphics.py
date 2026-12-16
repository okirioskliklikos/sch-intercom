"""Βήμα 6: μετρήσεις γραφικών σε σχολικό PC (tools/school_graphics_test, make_portable
--graphics) και τα στοιχεία μέτρησης της σκηνής/του Client στο status dump."""
from __future__ import annotations

import datetime as dt
import io
from pathlib import Path
import shutil
import tempfile
import time
import unittest
from unittest import mock
import zipfile

from shared.ui.offscreen import use_offscreen

use_offscreen()

from PySide6.QtWidgets import QApplication  # noqa: E402

from client import popup as pp  # noqa: E402
from client import status as st  # noqa: E402
from shared.anim_selftest import make_webm  # noqa: E402
from tools import make_portable as mp  # noqa: E402
from tools import school_graphics_samples as samples  # noqa: E402
from tools import school_graphics_test as sg  # noqa: E402

APP = QApplication.instance() or QApplication([])
EMBED_PTH = "python313.zip\n.\n\n#import site\n"


class LogicTests(unittest.TestCase):
    def test_cpu_percent_from_dumps(self):
        self.assertAlmostEqual(sg.cpu_percent([10.0, 1.0], [12.0, 2.0], 4), 12.5)
        self.assertIsNone(sg.cpu_percent(None, [1, 1], 4))
        self.assertIsNone(sg.cpu_percent([5.0, 1.0], [5.0, 2.0], 4))     # χωρίς χρόνο

    def test_anim_delta_per_item_and_derived(self):
        before = {"items": [{"key": "a", "type": "anim", "file": "x.webm", "shown": 10,
                             "late": 1, "decode": [100, 50], "failed": False},
                            {"key": "t", "type": "text"}]}
        after = {"items": [{"key": "a", "type": "anim", "file": "x.webm", "shown": 70,
                            "late": 2, "decode": [100, 50], "failed": False},
                           {"key": "b", "type": "anim", "file": "abc-320x180.webm",
                            "shown": 5, "late": 0, "decode": [320, 180], "failed": False},
                           {"key": "t", "type": "text"}]}
        after["items"].append({"key": "s", "type": "spectrum", "file": "f.webm", "shown": 3,
                               "late": 0, "decode": [200, 200], "failed": False})
        rows = sg.anim_delta(before, after)
        self.assertEqual([(r["shown"], r["late"], r["derived"]) for r in rows],
                         [(60, 1, False), (5, 0, True), (3, 0, False)])
        self.assertEqual([sg.anim_label(r) for r in rows],
                         ["αρχικό", "αντίγραφο", "Εφέ φάσματος"])

    def test_suggestion_and_verdict_use_25_percent(self):
        self.assertEqual(pp.CPU_LIMIT, 25.0)
        low = {"result": "measured", "renderer": "GPU", "vendor": "v", "version": "4.6",
               "percent": 12.0, "fps": 25.0, "cpus": 4}
        high = dict(low, percent=31.0)
        self.assertEqual(sg.suggestion_of(low), pp.SPECTRUM)
        self.assertEqual(sg.suggestion_of(high), pp.SIMPLE)
        self.assertEqual(sg.suggestion_of({"result": st.GRAPHICS_NO_GL, "software": True,
                                           "renderer": "llvmpipe"}), pp.SIMPLE)
        self.assertEqual(sg.verdict(24.9), "Φάσμα")
        self.assertEqual(sg.verdict(25.1), "Απλό")
        self.assertEqual(sg.verdict(None), "—")

    def test_realtime_and_fit(self):
        self.assertTrue(sg.realtime_ok(120, 150, 2))
        self.assertFalse(sg.realtime_ok(119, 150, 0))
        self.assertFalse(sg.realtime_ok(150, 150, 3))
        self.assertFalse(sg.realtime_ok(0, 0, 0))
        self.assertEqual(sg.fit((1920, 1080), (1440, 810)), (1440, 810))
        self.assertEqual(sg.fit((480, 480), (480, 270)), (270, 270))
        self.assertEqual(sg.fit((640, 360), (1440, 810)), (640, 360))   # ποτέ μεγέθυνση

    def test_report_name_and_derive_lines(self):
        when = dt.datetime(2026, 12, 16, 9, 5)
        self.assertEqual(sg.report_name("ΓΡΑΦΕΙΟ PC 12", when), "grafika-PC_12-20261216-0905")
        self.assertEqual(sg.report_name("", when), "grafika-pc-20261216-0905")
        lines = ["[Client Board1] [Σενάρια] «a4»: αντίγραφο 232×232, 1 bytes (αρχικό 9).",
                 "[Client Board1] [Σενάρια] Το μικρότερο αντίγραφο του «a5» διακόπηκε· …",
                 "[Client Board1] [Σενάρια] «a6»: το μικρότερο αντίγραφο δεν βγήκε μικρότερο",
                 "[Client Board1] [Σενάρια] Λήφθηκε αρχείο a4…"]
        self.assertEqual(len(sg.derive_lines(lines)), 2)


class QuickEditTests(unittest.TestCase):
    """Ένα κλικ στην κονσόλα των Windows (QuickEdit) πάγωνε τη μέτρηση: το script το
    κλείνει πριν από οτιδήποτε άλλο."""

    def test_main_disables_quick_edit_first(self):
        with mock.patch.object(sg, "disable_quick_edit") as off, \
                self.assertRaises(SystemExit):
            sg.main(["--file", "/δεν/υπάρχει.webm"])
        off.assert_called_once_with()


class StageDumpTests(unittest.TestCase):
    def test_stage_dump_counts_frames_and_late(self):
        from shared.ui.scenario_stage import ScenarioStage
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        video = make_webm(folder / "κίνηση.webm", 64, 36, 25, 25)
        stage = ScenarioStage()
        stage.resize(320, 180)
        stage.show()
        step = {"type": "anim", "file": "x", "area": [1, 0, 2, 2], "size": 100,
                "halign": "center", "valign": "middle", "hide": None}
        stage.show_step("v", step, video, instant=True)
        stage.show_step("t", {"type": "text", "text": "Α", "area": [0, 0, 0, 2],
                              "halign": "center", "valign": "middle", "size": 100,
                              "hide": None}, None, instant=True)
        end = time.monotonic() + 1.5
        while time.monotonic() < end:
            APP.processEvents()
            time.sleep(0.01)
        items = {item["key"]: item for item in stage.dump()["items"]}
        stage.release()
        stage.close()
        anim = items["v"]
        self.assertEqual(anim["file"], "κίνηση.webm")
        self.assertGreater(anim["shown"], 5)
        self.assertGreaterEqual(anim["late"], 0)
        self.assertEqual(len(anim["decode"]), 2)
        self.assertFalse(anim["failed"])
        self.assertNotIn("shown", items["t"])               # μόνο κινούμενες εικόνες


class SamplesTests(unittest.TestCase):
    def test_samples_are_animated_with_alpha(self):
        from shared.anim_decode import scan
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        webm = samples.make_webm(folder / "w.webm", (96, 54), seconds=1, fps=10)
        gif = samples.make_gif(folder / "g.gif", (64, 36), frames=6)
        for path, frames in ((webm, 10), (gif, 6)):
            info = scan(path)
            self.assertEqual(info.frames, frames)
            self.assertTrue(info.has_alpha)
        self.assertFalse(list(folder.glob("*.part")))

    def test_ensure_makes_only_missing(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        (folder / samples.WEBM).write_bytes(b"x")
        made = []

        def maker(name):
            return lambda path: (made.append(name), Path(path).write_bytes(b"y"))
        with mock.patch.dict(samples.MAKERS, {n: maker(n) for n in samples.NAMES}):
            found = samples.ensure(folder, report=lambda *_: None)
        self.assertEqual(sorted(made), sorted([samples.GIF, samples.FASMA]))
        self.assertEqual(set(found), set(samples.NAMES))


class PortableGraphicsTests(unittest.TestCase):
    def test_code_files_include_tests_assets_and_tool(self):
        files = {path.as_posix() for path in mp.code_files(graphics=True)}
        for needed in ("tools/school_graphics_test.py", "tools/school_graphics_samples.py",
                       "tools/popup_live_test.py", "tests/test_sounds.py", "tests/__init__.py",
                       "client/graphics_check.py", "director/spectrum_video.py"):
            self.assertIn(needed, files)
        self.assertTrue(any(name.startswith("shared/ui/assets/") for name in files))
        self.assertFalse(any("__pycache__" in name or name.endswith(".pyc") for name in files))
        plain = {path.as_posix() for path in mp.code_files()}
        self.assertFalse(any(name.startswith("tests/") for name in plain))

    def test_requirements_and_bat(self):
        self.assertTrue(any(r.startswith("PySide6") for r in mp.GRAPHICS_REQUIREMENTS))
        self.assertTrue(any(r.startswith("av") for r in mp.GRAPHICS_REQUIREMENTS))
        mp.RUN_GRAFIKA_BAT.encode("ascii")
        self.assertIn(r'"%~dp0app\tools\school_graphics_test.py"', mp.RUN_GRAFIKA_BAT)
        self.assertIn(r'--report-dir "%~dp0."', mp.RUN_GRAFIKA_BAT)
        self.assertNotIn('%~dp0"', mp.RUN_GRAFIKA_BAT)       # \" θα «έτρωγε» το εισαγωγικό

    def test_build_graphics_layout(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("python.exe", b"MZ")
            archive.writestr("python313._pth", EMBED_PTH)
        embed = folder / "embed.zip"
        embed.write_bytes(buffer.getvalue())
        extra = folder / "bear.webm"
        extra.write_bytes(b"real")
        installed = []

        def fake_install(target, version, requirements=mp.REQUIREMENTS):
            target.mkdir(parents=True, exist_ok=True)
            installed.append(requirements)

        def fake_samples(cache, extra_files, report=print):
            cache.mkdir(parents=True, exist_ok=True)
            for name in samples.NAMES:
                (cache / name).write_bytes(b"s")
            (cache / "x.part").write_bytes(b"")

        with mock.patch.object(mp, "install_packages", fake_install), \
                mock.patch.object(mp, "make_samples", fake_samples):
            result = mp.build(folder / "out", python_version="3.13.5", embed_zip=embed,
                              report=lambda *_: None, graphics=True, samples=[extra])
        with zipfile.ZipFile(result) as archive:
            names = set(archive.namelist())
            bat = archive.read("sch-intercom-grafika/run-grafika.bat")
            readme = archive.read("sch-intercom-grafika/README.txt")
        self.assertEqual(result.name, mp.GRAPHICS_ZIP)
        self.assertEqual(installed, [mp.GRAPHICS_REQUIREMENTS])
        for name in (*samples.NAMES, "bear.webm"):
            self.assertIn(f"sch-intercom-grafika/samples/{name}", names)
        self.assertNotIn("sch-intercom-grafika/samples/x.part", names)
        self.assertIn("sch-intercom-grafika/app/tools/school_graphics_test.py", names)
        self.assertIn("sch-intercom-grafika/app/tests/test_sounds.py", names)
        self.assertIn(b"\r\n", bat)
        self.assertTrue(readme.startswith(b"\xef\xbb\xbf"))


class ClientDumpTests(unittest.TestCase):
    def test_tray_dump_has_process_cpu(self):
        from client.qt_client import ClientTray, setup_application
        setup_application()
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        status = st.ClientStatus(room="C2627-Γ1", name="Board1")
        history = st.History(folder / st.HISTORY_FILE).load()
        tray = ClientTray(status, history, dump_file=folder / "dump.json", tray_available=True)
        stamp, cpu = tray.dump()["cpu"]
        self.assertAlmostEqual(stamp, time.monotonic(), delta=5)
        self.assertGreater(cpu, 0)
        tray.tray.hide()


class VerdictTests(unittest.TestCase):
    """Review 16/12: κανένα PASS χωρίς έγκυρη μέτρηση· όριο υλικού ≠ αποτυχία."""

    GOOD = {"mode": pp.SPECTRUM, "cpu": 4.2, "seconds": 8.1, "fps": 24.9, "gaps": 0}

    def test_announcement_needs_cpu_measurement(self):
        for broken in ({"cpu": None}, {"seconds": None}, {"seconds": 0}):
            ok, why = sg.announcement_verdict(dict(self.GOOD, **broken), pp.SPECTRUM)
            self.assertFalse(ok, broken)
            self.assertIn("CPU", why)

    def test_announcement_needs_frames_and_clean_audio(self):
        self.assertFalse(sg.announcement_verdict(dict(self.GOOD, fps=0), pp.SPECTRUM)[0])
        self.assertFalse(sg.announcement_verdict(dict(self.GOOD, fps=None), pp.SPECTRUM)[0])
        self.assertFalse(sg.announcement_verdict(dict(self.GOOD, gaps=2), pp.SPECTRUM)[0])
        self.assertEqual(sg.announcement_verdict(self.GOOD, pp.SPECTRUM), (True, ""))

    def test_no_opengl_simple_is_pass(self):
        """Χωρίς OpenGL ο Client δείχνει σωστά «Απλό»: PASS (περιορισμός υλικού)."""
        wanted = sg.expected_mode(None)
        self.assertEqual(wanted, pp.SIMPLE)
        self.assertEqual(sg.expected_mode({"renderer": "Intel"}), pp.SPECTRUM)
        result = dict(self.GOOD, mode=pp.SIMPLE, asked=pp.SPECTRUM)
        ok, why = sg.announcement_verdict(result, wanted)
        self.assertTrue(ok)
        self.assertIn("περιορισμός υλικού", why)

    def test_runtime_gl_failure_vs_wrong_mode(self):
        result = dict(self.GOOD, mode=pp.SIMPLE)
        ok, why = sg.announcement_verdict(result, pp.SPECTRUM, runtime_gl=True)
        self.assertTrue(ok)
        self.assertIn("σφάλμα OpenGL", why)
        self.assertFalse(sg.announcement_verdict(result, pp.SPECTRUM)[0])   # χωρίς αιτία

    def test_copy_outcomes(self):
        self.assertEqual(sg.copy_outcome("[Σενάρια] «a5»: αντίγραφο 862×484, 9 bytes"),
                         sg.COPY_MADE)
        self.assertEqual(sg.copy_outcome("[Σενάρια] «a5»: το μικρότερο αντίγραφο δεν βγήκε "
                                         "μικρότερο σε bytes· παίζει το αρχικό."),
                         sg.COPY_REJECTED)
        self.assertEqual(sg.copy_outcome("[Σενάρια] Δεν φτιάχτηκε μικρότερο αντίγραφο του "
                                         "«a5»: x· παίζει το αρχικό."), sg.COPY_FAILED)
        self.assertIsNone(sg.copy_outcome("[Σενάρια] Το μικρότερο αντίγραφο του «a5» "
                                          "διακόπηκε· συνεχίζει…"))

    def test_copies_verdict_separates_cases(self):
        self.assertEqual(sg.copies_verdict([sg.COPY_MADE], 1),
                         (True, sg.COPY_TEXT[sg.COPY_MADE]))
        self.assertEqual(sg.copies_verdict([], 0), (True, sg.COPY_TEXT[sg.COPY_NOT_NEEDED]))
        self.assertEqual(sg.copies_verdict([sg.COPY_REJECTED], 1),
                         (False, sg.COPY_TEXT[sg.COPY_REJECTED]))
        self.assertEqual(sg.copies_verdict([sg.COPY_FAILED], 1),
                         (False, sg.COPY_TEXT[sg.COPY_FAILED]))
        self.assertEqual(sg.copies_verdict([], 1), (False, sg.COPY_TEXT[sg.COPY_TIMEOUT]))
        self.assertEqual(sg.copies_verdict([sg.COPY_TIMEOUT], 1)[0], False)

    def test_decode_needs_frames(self):
        good = {"error": None, "shown": 150}
        self.assertTrue(sg.decode_ok([good, dict(good, shown=3)]))     # αργό = μέτρηση
        self.assertFalse(sg.decode_ok([good, dict(good, shown=0)]))
        self.assertFalse(sg.decode_ok([dict(good, error="x")]))
        self.assertFalse(sg.decode_ok([]))

    def test_over_verdict(self):
        rows = [{"type": "anim", "shown": 120, "late": 0, "failed": False},
                {"type": "spectrum", "shown": 118, "late": 0, "failed": False}]
        good = {"cpu": 20.0, "mode": pp.SPECTRUM, "popup_frames": 120, "gpu_frames": 120,
                "anims": rows, "gaps": 0, "underflows": 0}
        self.assertEqual(sg.over_verdict(good, pp.SPECTRUM, True), (True, ""))
        cases = {
            "underflow": dict(good, underflows=1),
            "Φάσμα": dict(good, gpu_frames=0),
            "κινήθηκε": dict(good, popup_frames=0),
            "αντί": dict(good, mode=pp.SIMPLE),
            "Εφέ φάσματος": dict(good, anims=[rows[0], dict(rows[1], shown=0)]),
            "κινούμενη εικόνα": dict(good, anims=[rows[1]]),
            "CPU": dict(good, cpu=None),
            "κενά": dict(good, gaps=1),
        }
        for needle, over in cases.items():
            ok, problems = sg.over_verdict(over, pp.SPECTRUM, True)
            self.assertFalse(ok, needle)
            self.assertIn(needle, problems)
        self.assertFalse(sg.over_verdict(good, pp.SPECTRUM, False)[0])     # χωρίς φωνή
        simple = dict(good, mode=pp.SIMPLE, gpu_frames=0)                  # χωρίς OpenGL
        self.assertTrue(sg.over_verdict(simple, pp.SIMPLE, True)[0])


if __name__ == "__main__":
    unittest.main()
