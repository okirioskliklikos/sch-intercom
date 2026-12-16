"""Έλεγχος γραφικών του Client (#125): προφίλ, κείμενα, διεργασία με όριο χρόνου/διακοπή."""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path
import sys
import tempfile
import textwrap
import time
from unittest import TestCase, skipUnless

from client import graphics_check as gc
from client import popup as pp
from client import status as st

NOW = dt.datetime(2026, 12, 15, 22, 31)


def fake_child(body: str) -> list[str]:
    """Εντολή που παίζει τη διεργασία ελέγχου: ``out`` είναι η διαδρομή του --out."""
    script = Path(tempfile.mkdtemp()) / "child.py"
    script.write_text("import json, sys, time\nout = sys.argv[sys.argv.index('--out') + 1]\n"
                      + textwrap.dedent(body), encoding="utf-8")
    return [sys.executable, str(script)]


class ProfileTests(TestCase):
    def test_software_renderers(self):
        for name in ("llvmpipe (LLVM 15.0.7, 256 bits)", "softpipe", "Microsoft Basic Render Driver",
                     "Google SwiftShader", "GDI Generic", "Mesa X11 swrast"):
            self.assertTrue(gc.is_software({"renderer": name, "vendor": ""}), name)
        for name in ("Intel(R) UHD Graphics 620", "AMD Radeon RX 6600", "NVIDIA GeForce GT 710",
                     "Mesa Intel(R) HD Graphics 530 (SKL GT2)"):
            self.assertFalse(gc.is_software({"renderer": name, "vendor": "Mesa"}), name)
        self.assertFalse(gc.is_software(None))

    def test_profile_from_results(self):
        base = {"renderer": "Intel UHD 620", "vendor": "Intel"}
        ok = gc.profile_from({"result": "measured", "percent": 24.96, **base}, limit=25, now=NOW)
        self.assertEqual(ok, {"result": "ok", "date": "2026-12-15T22:31",
                              "renderer": "Intel UHD 620", "vendor": "Intel", "percent": 25.0,
                              "software": False})
        heavy = gc.profile_from({"result": "measured", "percent": 31.2, **base}, limit=25)
        self.assertEqual((heavy["result"], heavy["percent"]), ("cpu", 31.2))
        soft = gc.profile_from({"result": "nogl", "software": True, "renderer": "llvmpipe"},
                               limit=25)
        self.assertEqual((soft["result"], soft["software"]), ("nogl", True))
        for kind in ("timeout", "crash"):
            self.assertEqual(gc.profile_from({"result": kind}, limit=25)["result"], kind)
        self.assertEqual(gc.profile_from({"result": "?"}, limit=25)["result"], "nogl")
        self.assertEqual(st.graphics_suggestion(heavy), pp.SIMPLE)
        self.assertEqual(st.graphics_suggestion(ok), pp.SPECTRUM)
        self.assertEqual(st.graphics_suggestion(gc.profile_from({"result": "timeout"},
                                                                limit=25)), pp.SIMPLE)
        self.assertFalse(st.gl_missing(gc.profile_from({"result": "timeout"}, limit=25)))
        # Ανασκόπηση PR 133 #2: «μέτρησε» χωρίς έγκυρο ποσοστό δεν γίνεται «ok 0%».
        for bad in (None, "9", True, -3):
            got = gc.profile_from({"result": "measured", "percent": bad, **base}, limit=25)
            self.assertEqual((got["result"], got["percent"]), ("crash", None), bad)
        got = gc.profile_from({"result": "measured", **base}, limit=25)
        self.assertEqual(got["result"], "crash")
        self.assertIn("ο οδηγός γραφικών σταμάτησε", gc.result_text(got, limit=25))
        self.assertTrue(st.gl_missing(gc.profile_from({"result": "crash"}, limit=25)))

    def test_texts_as_mockup(self):
        """Κείμενα της κάρτας «Έλεγχος γραφικών» (mockup 5-grafika d1–d6)."""
        base = {"renderer": "Intel UHD Graphics 620", "vendor": "Intel", "date": NOW.isoformat()}
        ok = st.clean_graphics({"result": "ok", "percent": 9.0, **base})
        self.assertEqual(gc.result_text(ok, limit=25), "Κάρτα γραφικών Intel UHD Graphics 620 · "
                                                       "«Φάσμα» 9% CPU. Προτείνεται «Φάσμα».")
        heavy = st.clean_graphics({**base, "result": "cpu", "percent": 31.0,
                                   "renderer": "Intel HD Graphics 2500"})
        self.assertEqual(gc.result_text(heavy, limit=25),
                         "Κάρτα γραφικών Intel HD Graphics 2500 · «Φάσμα» 31% CPU (όριο 25%). "
                         "Προτείνεται «Απλό».")
        soft = st.clean_graphics({**base, "result": "nogl", "software": True,
                                  "renderer": "llvmpipe"})
        self.assertEqual(gc.result_text(soft, limit=25),
                         "Απουσία OpenGL: υπάρχει μόνο OpenGL λογισμικού (llvmpipe). "
                         "Προτείνεται «Απλό».")
        crash = st.clean_graphics({**base, "result": "crash"})
        self.assertIn("ο οδηγός γραφικών σταμάτησε", gc.result_text(crash, limit=25))
        self.assertEqual(gc.date_text(ok), " · 15/12/2026 22:31")
        self.assertEqual(gc.date_text(None), "")
        self.assertIn("Ισχύει ο προηγούμενος έλεγχος: «Φάσμα» 9% CPU.", gc.stopped_text(ok))
        self.assertIn("επόμενη εκκίνηση", gc.stopped_text(None))
        self.assertEqual(gc.result_text(None, limit=25), "Δεν έχει γίνει ακόμη έλεγχος.")

    def test_limit_is_25(self):
        self.assertEqual(pp.CPU_LIMIT, 25.0)     # απόφαση χρήστη 15/12/2026


class RunnerTests(TestCase):
    def make(self, body: str, **kwargs):
        self.saved = []
        choice = pp.AnimationChoice({}, save=lambda **f: self.saved.append(f))
        self.states = []
        choice.on_change = lambda: self.states.append(choice.check)
        check = gc.GraphicsCheck(choice, command=fake_child(body), **kwargs)
        return choice, check

    def test_measured_result_becomes_profile(self):
        choice, check = self.make("""
            json.dump({"result": "measured", "percent": 31.5, "renderer": "GPU X",
                       "vendor": "V", "fps": 25.0}, open(out, "w"))
        """)
        self.assertTrue(check.start("first"))
        self.assertFalse(check.start("first"))              # ένας έλεγχος κάθε φορά
        check.wait(20)
        self.assertEqual(choice.graphics["result"], "cpu")
        self.assertEqual(choice.mode, pp.SIMPLE)
        self.assertEqual(self.states[0], st.CHECK_RUNNING)
        self.assertIsNone(choice.check)
        self.assertEqual(self.saved[-1]["graphics"]["percent"], 31.5)
        self.assertEqual(check.last["reason"], "first")

    def test_crash_means_no_opengl(self):
        choice, check = self.make("sys.exit(-11)\n")
        check.start("manual")
        check.wait(20)
        self.assertEqual(choice.graphics["result"], st.GRAPHICS_CRASH)
        self.assertTrue(choice.gl_missing)

    def test_timeout(self):
        choice, check = self.make("time.sleep(30)\n", timeout=0.8)
        started = time.monotonic()
        check.start("manual")
        check.wait(20)
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(choice.graphics["result"], st.GRAPHICS_TIMEOUT)
        self.assertEqual(choice.mode, pp.SIMPLE)

    def test_cancel_keeps_previous_profile(self):
        choice, check = self.make("time.sleep(30)\n")
        choice.set_graphics({"result": "ok", "percent": 9.0})
        saved = len(self.saved)
        check.start("manual")
        time.sleep(0.5)
        self.assertTrue(check.cancel())
        check.wait(10)
        self.assertFalse(check.running)
        self.assertEqual(choice.check, st.CHECK_STOPPED)
        self.assertEqual(choice.graphics["result"], "ok")
        self.assertEqual(len(self.saved), saved)
        self.assertFalse(check.cancel())

    def test_announcement_stops_check_and_first_check_repeats_next_start(self):
        busy = {"value": False}
        choice, check = self.make("time.sleep(30)\n", busy=lambda: busy["value"])
        check.start("first")
        time.sleep(0.5)
        busy["value"] = True
        check.wait(10)
        self.assertEqual(choice.check, st.CHECK_STOPPED)
        self.assertTrue(choice.needs_check)                # χωρίς προφίλ: ξανά στην εκκίνηση
        self.assertEqual(check.last, {"reason": "first", "stopped": True})

    def test_busy_during_delay_does_not_start_process(self):
        choice, check = self.make("open(out + '.started', 'w').close()\n",
                                  busy=lambda: True)
        check.start("first", delay=0.3)
        check.wait(10)
        self.assertEqual(choice.check, st.CHECK_STOPPED)


try:
    from PySide6.QtGui import QGuiApplication  # noqa: F401
    HAVE_QT = True
except ImportError:
    HAVE_QT = False
HAVE_DISPLAY = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
                    or sys.platform == "win32")


@skipUnless(HAVE_QT and HAVE_DISPLAY, "χρειάζεται Qt και οθόνη (Xvfb στο .sh)")
class RealChildTests(TestCase):
    """Η πραγματική διεργασία ελέγχου (κρυφή επιφάνεια OpenGL)."""

    def test_real_child_reports(self):
        choice = pp.AnimationChoice({})
        check = gc.GraphicsCheck(choice, seconds=2.0, extra_env={gc.SOFTWARE_OK_ENV: "1"})
        check.start("manual")
        check.wait(40)
        raw = check.last["raw"]
        if raw["result"] == "nogl" and not raw.get("renderer"):
            self.skipTest("χωρίς OpenGL εδώ")
        self.assertEqual(raw["result"], "measured", raw)
        self.assertGreater(raw["fps"], 15)
        self.assertIn(choice.graphics["result"], ("ok", "cpu"))
        self.assertEqual(raw["mode"], "hidden")

    def test_software_gl_is_no_opengl(self):
        choice = pp.AnimationChoice({})
        check = gc.GraphicsCheck(choice, seconds=1.0)
        old = os.environ.pop(gc.SOFTWARE_OK_ENV, None)
        try:
            check.start("manual")
            check.wait(40)
        finally:
            if old is not None:
                os.environ[gc.SOFTWARE_OK_ENV] = old
        raw = check.last["raw"]
        if not raw.get("software"):
            self.skipTest(f"εδώ υπάρχει κάρτα γραφικών: {raw.get('renderer')}")
        self.assertEqual(choice.graphics["result"], st.GRAPHICS_NO_GL)
        self.assertTrue(choice.gl_missing)

    def test_result_file_is_json(self):
        out = Path(tempfile.mkdtemp()) / "r.json"
        import subprocess
        env = dict(os.environ, **{gc.SOFTWARE_OK_ENV: "1"})
        subprocess.run([sys.executable, "-m", "client.graphics_check", "--out", str(out),
                        "--seconds", "1"], env=env, timeout=60, check=True,
                       cwd=str(Path(__file__).resolve().parents[1]),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.assertIn(json.loads(out.read_text(encoding="utf-8"))["result"],
                      ("measured", "nogl"))
