"""Μικρότερα αντίγραφα κινούμενων εικόνων στον Client (docs/scenarios.md §3.5)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock

from shared import anim_derive
from shared.anim_decode import iter_frames, scan
from shared.anim_derive import DeriveCancelled, derive, target_size
from shared.anim_selftest import make_gif, make_webm


def durations(path: Path) -> list[float]:
    return [round(frame.duration, 3) for frame in iter_frames(path)]


def wait(predicate, seconds: float = 30.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


class DeriveTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)

    def test_target_size(self):
        self.assertEqual(target_size((910, 500), (455, 250)), (454, 250))   # ζυγές διαστάσεις
        self.assertIsNone(target_size((910, 500), (900, 500)))               # κέρδος < 25 %
        self.assertIsNone(target_size((400, 300), (2000, 2000)))             # ποτέ μεγέθυνση
        self.assertEqual(target_size((1920, 1080), (960, 540)), (960, 540))

    def test_webm_keeps_frames_timing_and_alpha(self):
        source = make_webm(self.dir / "a.webm", 640, 384, 12, 25)
        made = derive(source, self.dir / "b.webm", (320, 192))
        self.assertIsNotNone(made)
        info = scan(made.path)
        self.assertEqual((info.fmt, info.width, info.height, info.frames), ("webm", 320, 192, 12))
        self.assertTrue(info.has_alpha)
        self.assertEqual(durations(made.path), durations(source))
        self.assertLess(made.size, source.stat().st_size)
        semi = next(iter(iter_frames(made.path))).rgba[170, 40, 3]          # αριστερό μισό 128
        self.assertTrue(100 <= int(semi) <= 156, int(semi))
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["a.webm", "b.webm"])

    def test_gif_keeps_variable_timing_and_transparency(self):
        source = make_gif(self.dir / "a.gif", [10, 20, 5, 30] * 5, 600, 400)
        made = derive(source, self.dir / "b.gif", (300, 200))
        info = scan(made.path)
        self.assertEqual((info.fmt, info.width, info.frames), ("gif", 300, 20))
        self.assertTrue(info.has_alpha)
        self.assertEqual(durations(made.path), durations(source))
        self.assertLess(made.size, source.stat().st_size)

    def test_not_smaller_in_bytes_is_dropped(self):
        source = make_webm(self.dir / "a.webm", 96, 64, 10, 25)

        def bigger(_source, partial, _size, _cancel, *, alpha):
            make_webm(partial, 640, 480, 10, 25)            # ίδια καρέ, πολύ περισσότερα bytes

        with mock.patch.object(anim_derive, "_webm", bigger):
            self.assertIsNone(derive(source, self.dir / "b.webm", (48, 32)))
        self.assertEqual([p.name for p in self.dir.iterdir()], ["a.webm"])

    def test_cancel_leaves_nothing(self):
        source = make_webm(self.dir / "a.webm", 320, 192, 30, 25)
        calls = []

        def cancel():
            calls.append(1)
            return len(calls) > 3
        with self.assertRaises(DeriveCancelled):
            derive(source, self.dir / "b.webm", (160, 96), cancel=cancel)
        self.assertEqual([p.name for p in self.dir.iterdir()], ["a.webm"])


def webm_opaque_first(path: Path, width=96, height=64, frames=8) -> Path:
    """Review ChatGPT 15/12: 1ο καρέ αδιαφανές, τα επόμενα με διαφάνεια."""
    from fractions import Fraction
    import av
    import numpy as np
    with av.open(str(path), "w", format="webm") as out:
        stream = out.add_stream("libvpx-vp9", rate=25)
        ctx = stream.codec_context
        ctx.width, ctx.height, ctx.pix_fmt = width, height, "yuva420p"
        ctx.options = {"auto-alt-ref": "0", "crf": "20", "b": "0", "deadline": "realtime",
                       "cpu-used": "8"}
        for i in range(frames):
            rgba = np.zeros((height, width, 4), np.uint8)
            rgba[..., 1] = 200
            rgba[..., 3] = 255
            if i > 0:
                rgba[:, : width // 2, 3] = 0
            frame = av.VideoFrame.from_ndarray(rgba, format="rgba")
            frame.pts = i
            frame.time_base = Fraction(1, 25)
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
    return path


class ReviewFixTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)

    def test_alpha_kept_when_first_frame_opaque(self):
        source = webm_opaque_first(self.dir / "a.webm", 192, 128, 8)
        self.assertTrue(scan(source).has_alpha)              # όλα τα καρέ, όχι μόνο το πρώτο
        made = derive(source, self.dir / "b.webm", (96, 64))
        if made is None:                                     # δεν βγήκε μικρότερο: δεν κρίνεται
            self.skipTest("το αντίγραφο δεν βγήκε μικρότερο σε bytes")
        minima = [int(frame.rgba[..., 3].min()) for frame in iter_frames(made.path)]
        self.assertEqual(minima[0], 255)
        self.assertTrue(all(m < 64 for m in minima[1:]), minima)

    def test_scan_cancel_before_start_decodes_nothing(self):
        from shared.anim_decode import Cancelled
        source = make_webm(self.dir / "a.webm", 320, 192, 40, 25)
        calls = []
        with self.assertRaises(Cancelled):
            scan(source, cancel=lambda: calls.append(1) or True)
        self.assertEqual(len(calls), 1)
        with self.assertRaises(DeriveCancelled):
            derive(source, self.dir / "b.webm", (160, 96), cancel=lambda: True)
        self.assertEqual([p.name for p in self.dir.iterdir()], ["a.webm"])

    def test_cancel_during_final_check_keeps_nothing(self):
        source = make_webm(self.dir / "a.webm", 320, 192, 20, 25)
        encoded = threading.Event()
        real = anim_derive._webm

        def then_announce(*args, **kw):
            real(*args, **kw)
            encoded.set()                                    # ανακοίνωση μετά την κωδικοποίηση

        with mock.patch.object(anim_derive, "_webm", then_announce):
            with self.assertRaises(DeriveCancelled):
                derive(source, self.dir / "b.webm", (160, 96), cancel=encoded.is_set)
        self.assertEqual([p.name for p in self.dir.iterdir()], ["a.webm"])


class PlanAndDeriverTests(unittest.TestCase):
    def setUp(self):
        from client.scenario_media import ScenarioCache
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.cache = ScenarioCache(self.dir / "scenarios")
        self.source = make_webm(self.dir / "src.webm", 960, 540, 20, 25)
        self.sha = hashlib.sha256(self.source.read_bytes()).hexdigest()

    def save(self, steps, files=None):
        files = files if files is not None else {
            self.sha: {"kind": "anim", "ext": "webm", "size": self.source.stat().st_size}}
        data = json.dumps({"v": 1, "files": files,
                           "scenarios": [{"id": "s1", "name": "Δοκιμή", "steps": steps}]},
                          ensure_ascii=False).encode("utf-8")
        self.cache.save_catalog(data, hashlib.sha256(data).hexdigest())
        self.cache.files_dir.mkdir(parents=True, exist_ok=True)
        target = self.cache.path(self.sha, "webm")
        if not target.exists():
            shutil.copy(self.source, target)

    def step(self, area, size=100):
        return {"type": "anim", "file": self.sha, "area": area, "size": size,
                "halign": "center", "valign": "middle"}

    def test_plan_takes_largest_appearance(self):
        from client.anim_derive import plan
        catalog = {"files": {self.sha: {"kind": "anim", "ext": "webm"}},
                   "scenarios": [{"steps": [self.step([0, 0, 0, 0]), self.step([0, 0, 1, 1])]}]}
        full_hd = lambda sha: (1920, 1080)                      # noqa: E731
        both = plan(catalog, (1024, 576), full_hd)
        only = plan({**catalog, "scenarios": [{"steps": [self.step([0, 0, 0, 0])]}]},
                    (1024, 576), full_hd)
        self.assertGreater(both[self.sha][0], only[self.sha][0])   # η μεγαλύτερη εμφάνιση
        self.assertLessEqual(only[self.sha][0], 1024 // 3)
        self.assertEqual(plan({**catalog, "scenarios": [{"steps": [self.step([0, 0, 2, 2])]}]},
                              (1920, 1080), full_hd), {})             # δεν αξίζει
        self.assertEqual(plan(catalog, (1024, 576), lambda sha: None), {})

    def deriver(self, **kw):
        from client.anim_derive import Deriver
        logs = []
        deriver = Deriver(self.cache, log=logs.append, **kw).start()
        self.addCleanup(deriver.stop)
        return deriver, logs

    def test_deriver_makes_copy_and_playback_uses_it(self):
        self.save([self.step([0, 0, 0, 0])])
        source = self.cache.path(self.sha, "webm")
        self.assertEqual(self.cache.file_for(self.sha), source)          # πριν: το αρχικό
        deriver, logs = self.deriver()
        deriver.set_stage(1024, 576)
        self.assertTrue(deriver.idle.wait(60), logs)
        derived = self.cache.file_for(self.sha)
        self.assertNotEqual(derived, source)
        self.assertEqual(derived.parent, self.cache.derived_dir)
        self.assertLess(derived.stat().st_size, source.stat().st_size)
        self.assertEqual(scan(derived).frames, 20)
        # Μεγαλύτερη περιοχή σε νέα έκδοση σεναρίου: το παλιό αντίγραφο αντικαθίσταται.
        self.save([self.step([0, 0, 1, 1])])
        deriver.trigger()
        self.assertTrue(deriver.idle.wait(60), logs)
        bigger = self.cache.file_for(self.sha)
        self.assertNotEqual(bigger, derived)
        self.assertFalse(derived.exists())
        self.assertEqual(len(list(self.cache.derived_dir.iterdir())), 1)
        # Το source φεύγει από τον κατάλογο → φεύγει και το αντίγραφο.
        self.save([], files={})
        self.cache.remove_unused()
        self.assertEqual(list(self.cache.derived_dir.iterdir()), [])

    def test_waits_while_busy_and_resumes_after_cancel(self):
        self.save([self.step([0, 0, 0, 0])])
        busy = threading.Event()
        busy.set()                                          # π.χ. παίζει ανακοίνωση
        deriver, logs = self.deriver(busy=busy.is_set)
        deriver.set_stage(1024, 576)
        time.sleep(0.8)
        self.assertFalse(self.cache.derived_dir.exists() and any(self.cache.derived_dir.iterdir()))
        # Ησυχία → ξεκινά· ανακοίνωση στη μέση → διακοπή χωρίς μισό αρχείο.
        real = anim_derive._webm
        started = threading.Event()

        def slow(*args, **kw):
            started.set()
            return real(*args, **kw)

        with mock.patch.object(anim_derive, "_webm", slow), \
                mock.patch.object(anim_derive, "iter_frames",
                                  lambda *a, **k: (time.sleep(0.05) or f
                                                   for f in iter_frames(*a, **k))):
            busy.clear()
            self.assertTrue(started.wait(30))
            busy.set()
            self.assertTrue(wait(lambda: deriver.cancelled >= 1), logs)
            parts = [p for p in self.cache.derived_dir.iterdir()]
            self.assertTrue(wait(lambda: not any(p.exists() for p in parts)))
            busy.clear()
            self.assertTrue(deriver.idle.wait(60), logs)
        self.assertNotEqual(self.cache.file_for(self.sha), self.cache.path(self.sha, "webm"))

    def test_stale_part_removed_and_stop_cancels(self):
        """Client που έκλεισε στη μέση: το .part σβήνεται· ``stop()`` ακυρώνει χωρίς .part."""
        self.save([self.step([0, 0, 0, 0])])
        self.cache.derived_dir.mkdir(parents=True)
        stale = self.cache.derived_dir / f"{self.sha}-10x10.webm.part"
        stale.write_bytes(b"x")
        started = threading.Event()
        real = anim_derive.iter_frames

        def slow(*args, **kw):
            for frame in real(*args, **kw):
                started.set()
                time.sleep(0.05)
                yield frame

        with mock.patch.object(anim_derive, "iter_frames", slow):
            deriver, _logs = self.deriver()
            deriver.set_stage(1024, 576)
            self.assertTrue(started.wait(30))
            self.assertFalse(stale.exists())
            deriver.stop()
        self.assertEqual([p.name for p in self.cache.derived_dir.iterdir()], [])

    def test_skip_marker_when_not_smaller(self):
        self.save([self.step([0, 0, 0, 0])])
        deriver, logs = self.deriver()
        with mock.patch("shared.anim_derive.derive", return_value=None):
            deriver.set_stage(1024, 576)
            self.assertTrue(deriver.idle.wait(30), logs)
        self.assertEqual(self.cache.file_for(self.sha), self.cache.path(self.sha, "webm"))
        names = [p.name for p in self.cache.derived_dir.iterdir()]
        self.assertEqual(len(names), 1)
        self.assertTrue(names[0].endswith(".skip"))
        deriver.trigger()                                   # δεν ξαναδοκιμάζει
        self.assertTrue(deriver.idle.wait(30))
        self.assertEqual(deriver.made, [])


if __name__ == "__main__":
    unittest.main()
