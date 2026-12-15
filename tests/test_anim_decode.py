"""Κοινή αποκωδικοποίηση κινούμενων εικόνων (FFmpeg/PyAV): shared/anim_decode.py."""
from __future__ import annotations

from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock

from shared import anim_decode
from shared.anim_decode import AnimError, AnimPlayer, THREAD_NAME, fit_size, iter_frames, probe
from shared.anim_selftest import make_gif, make_webm, reencode_webm
from tools.anim_decode_live_test import realtime_verdict


def _decoder_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name == THREAD_NAME and t.is_alive()]


def _wait(predicate, seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return predicate()


class AnimDecodeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory(prefix="sch-anim-test-")
        cls.dir = Path(cls._tmp.name)
        cls.webm = make_webm(cls.dir / "alpha.webm", 96, 64, 10, 25)
        cls.opaque = make_webm(cls.dir / "opaque.webm", 96, 64, 5, 25, alpha=False)
        cls.vp8 = make_webm(cls.dir / "vp8.webm", 96, 64, 5, 25, codec="libvpx")
        cls.gif = make_gif(cls.dir / "var.gif", [5, 20, 50, 10])

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def tearDown(self):
        # Κανένα νήμα αποκωδικοποίησης δεν μένει ζωντανό μετά από κάθε test.
        self.assertTrue(_wait(lambda: not _decoder_threads(), 3), "έμεινε νήμα αποκωδικοποίησης")

    # ------------------------------------------------------------ probe
    def test_probe_webm_alpha(self):
        info = probe(self.webm)
        self.assertEqual((info.fmt, info.codec, info.width, info.height), ("webm", "vp9", 96, 64))
        self.assertTrue(info.has_alpha)
        self.assertAlmostEqual(info.duration, 0.4, places=2)

    def test_probe_opaque_and_vp8(self):
        self.assertFalse(probe(self.opaque).has_alpha)
        info = probe(self.vp8)
        self.assertEqual(info.codec, "vp8")
        self.assertTrue(info.has_alpha)

    def test_probe_gif(self):
        info = probe(self.gif)
        self.assertEqual((info.fmt, info.codec, info.width, info.height), ("gif", "gif", 64, 48))
        self.assertTrue(info.has_alpha)

    def test_probe_decodes_only_first_frame(self):
        seen = []
        original = anim_decode._Source.raw_frames

        def counting(source):
            for item in original(source):
                seen.append(item)
                yield item
        with mock.patch.object(anim_decode._Source, "raw_frames", counting):
            probe(self.webm)
        self.assertEqual(len(seen), 1)

    # ------------------------------------------------------------ καρέ
    def test_semi_transparency_kept(self):
        first = next(iter(iter_frames(self.webm)))
        alpha = first.rgba[..., 3]
        self.assertEqual(first.rgba.shape, (64, 96, 4))
        self.assertLessEqual(int(alpha[1, 60]), 5)            # διάφανη λωρίδα
        self.assertTrue(110 <= int(alpha[30, 10]) <= 146)     # ημιδιαφανές 128
        self.assertGreaterEqual(int(alpha[30, 80]), 250)      # συμπαγές

    def test_native_vp9_decoder_would_drop_alpha(self):
        # Τεκμηρίωση του λόγου για τον libvpx-vp9: ο ενσωματωμένος vp9 δίνει yuv420p.
        import av
        with av.open(str(self.webm)) as container:
            stream = container.streams.video[0]
            frame = next(container.decode(stream))
        self.assertEqual(frame.format.name, "yuv420p")

    def test_gif_variable_durations(self):
        self.assertEqual([round(f.duration, 3) for f in iter_frames(self.gif)],
                         [0.05, 0.2, 0.5, 0.1])

    def test_gif_zero_delay_is_100ms(self):
        path = make_gif(self.dir / "zero.gif", [0, 1, 30])
        self.assertEqual([round(f.duration, 3) for f in iter_frames(path)], [0.1, 0.1, 0.3])

    def test_webm_durations(self):
        frames = list(iter_frames(self.webm))
        self.assertEqual(len(frames), 10)
        self.assertEqual([f.index for f in frames], list(range(10)))
        for frame in frames:
            self.assertAlmostEqual(frame.duration, 0.04, places=3)

    def test_scaled_frames_keep_alpha(self):
        frame = next(iter(iter_frames(self.webm, (48, 32))))
        self.assertEqual(frame.rgba.shape, (32, 48, 4))
        self.assertEqual((frame.width, frame.height), (48, 32))
        self.assertTrue(100 <= int(frame.rgba[10, 5, 3]) <= 156)

    def test_fit_size_only_shrinks(self):
        self.assertEqual(fit_size(960, 528, (480, 480)), (480, 264))
        self.assertEqual(fit_size(100, 50, (800, 600)), (100, 50))
        self.assertEqual(fit_size(100, 50, None), (100, 50))

    # ------------------------------------------------------------ σφάλματα
    def test_missing_file(self):
        with self.assertRaises(AnimError):
            probe(self.dir / "δεν-υπάρχει.webm")

    def test_garbage_file(self):
        bad = self.dir / "bad.webm"
        bad.write_bytes(b"\x1a\x45\xdf\xa3" + b"\x00garbage" * 64)
        with self.assertRaises(AnimError):
            probe(bad)
        with self.assertRaises(AnimError):
            list(iter_frames(bad))
        text = self.dir / "text.gif"
        text.write_text("όχι εικόνα", encoding="utf-8")
        with self.assertRaises(AnimError):
            probe(text)

    def test_unsupported_codec(self):
        import av
        path = self.dir / "ffv1.mkv"
        with av.open(str(path), "w", format="matroska") as out:
            stream = out.add_stream("ffv1", rate=10)
            stream.codec_context.width, stream.codec_context.height = 16, 16
            stream.codec_context.pix_fmt = "yuv420p"
            frame = av.VideoFrame(16, 16, "yuv420p")
            frame.pts = 0
            for packet in stream.encode(frame):
                out.mux(packet)
            for packet in stream.encode():
                out.mux(packet)
        with self.assertRaises(AnimError) as ctx:
            probe(path)
        self.assertIn("VP9", str(ctx.exception))

    def test_truncated_file_never_hangs(self):
        data = self.webm.read_bytes()
        cut = self.dir / "cut.webm"
        cut.write_bytes(data[: len(data) // 2])
        with AnimPlayer(cut, loops=1) as player:
            frames = []
            while (frame := player.get(timeout=5)) is not None:
                frames.append(frame)
            self.assertTrue(player.finished)
        self.assertLess(len(frames), 10)
        self.assertFalse(player.alive)

    def test_player_reports_corrupt_file(self):
        bad = self.dir / "bad2.webm"
        bad.write_bytes(b"not a video at all" * 10)
        player = AnimPlayer(bad)
        self.assertIsNone(player.get(timeout=5))
        self.assertIsInstance(player.error, AnimError)
        self.assertTrue(player.close())

    # ------------------------------------------------------------ κυλιόμενη ουρά
    def test_repeated_loops(self):
        with AnimPlayer(self.gif, loops=3, depth=2) as player:
            frames = []
            while (frame := player.get(timeout=5)) is not None:
                frames.append(frame)
        self.assertEqual(len(frames), 12)
        self.assertEqual([f.loop for f in frames], [0] * 4 + [1] * 4 + [2] * 4)
        clock = 0.0
        for frame in frames:                       # συνεχές χρονολόγιο σε όλες τις λούπες
            self.assertAlmostEqual(frame.start, clock, places=6)
            clock += frame.duration
        self.assertAlmostEqual(clock, 3 * 0.85, places=6)
        self.assertIsNone(player.error)

    def test_endless_loop_until_close(self):
        player = AnimPlayer(self.gif, loops=0, depth=2)
        frames = [player.get(timeout=5) for _ in range(20)]
        self.assertTrue(all(frames))
        self.assertEqual(frames[-1].loop, 4)
        self.assertTrue(player.close())

    def test_queue_never_exceeds_depth(self):
        player = AnimPlayer(self.webm, depth=3, loops=0)
        self.assertTrue(_wait(lambda: player._queue.full()))
        time.sleep(0.2)
        self.assertEqual(player._queue.qsize(), 3)
        self.assertLessEqual(player.decoded, 4)      # 3 στην ουρά + 1 που περιμένει
        self.assertTrue(player.close())

    def test_cancel_with_full_queue(self):
        player = AnimPlayer(self.webm, depth=3, loops=0)
        self.assertTrue(_wait(lambda: player._queue.full()))
        started = time.monotonic()
        self.assertTrue(player.close(timeout=2))
        self.assertLess(time.monotonic() - started, 0.5)
        self.assertFalse(player.alive)
        self.assertEqual(player._queued, 0)                # κανένα καρέ δεν έμεινε στη μνήμη
        self.assertLessEqual(player._queue.qsize(), 1)      # μόνο το σήμα αφύπνισης
        self.assertEqual(_decoder_threads(), [])
        self.assertTrue(player.close())               # δεύτερο close: χωρίς πρόβλημα

    def test_close_before_start(self):
        player = AnimPlayer(self.webm, start=False)
        self.assertFalse(player.ready())
        self.assertTrue(player.close())

    def test_frame_at_skips_late_frames(self):
        with AnimPlayer(self.webm, depth=12, loops=1) as player:
            self.assertTrue(_wait(lambda: player._queue.qsize() == 11))   # 10 καρέ + τέλος
            self.assertEqual(player.frame_at(0.0).index, 0)
            self.assertEqual(player.frame_at(0.01).index, 0)
            self.assertEqual(player.frame_at(0.13).index, 3)     # 0,12–0,16 s
            self.assertEqual(player.frame_at(0.39).index, 9)
            self.assertEqual(player.frame_at(5.0).index, 9)      # τέλος: μένει το τελευταίο
            self.assertTrue(player.finished)
            self.assertEqual(player.underruns, 0)

    def test_frame_at_underrun_keeps_last_frame(self):
        player = AnimPlayer(self.webm, depth=1, loops=0)
        self.assertTrue(_wait(lambda: player._queue.full()))
        first = player.frame_at(0.0)
        with mock.patch.object(player, "_take", return_value=None):
            self.assertIs(player.frame_at(1.0), first)
        self.assertEqual(player.underruns, 1)
        self.assertTrue(player.close())

    def test_two_players_side_by_side(self):
        # Προετοιμασία για μελλοντική ομαλή μετάβαση: δεύτερος player ξεκινά νωρίτερα.
        outgoing = AnimPlayer(self.webm, loops=0)
        incoming = AnimPlayer(self.gif, loops=0, start=False)
        self.assertFalse(incoming.ready())
        incoming.start()
        self.assertTrue(_wait(incoming.ready))
        self.assertEqual(outgoing.frame_at(0.0).width, 96)
        self.assertEqual(incoming.frame_at(0.0).width, 64)
        self.assertEqual(len(_decoder_threads()), 2)
        self.assertTrue(outgoing.close())
        self.assertTrue(incoming.close())

    # ------------------------------------------------------------ διορθώσεις αξιολόγησης #126
    def test_webm_60fps_keeps_real_timing(self):
        # Όχι ελάχιστο 20 ms στα WebM: 60 καρέ στα 60 fps = 1 s, όχι 1,2 s.
        path = make_webm(self.dir / "60fps.webm", 48, 32, 60, 60)
        frames = list(iter_frames(path))
        self.assertEqual(len(frames), 60)
        self.assertAlmostEqual(sum(f.duration for f in frames), 1.0, delta=0.005)
        self.assertTrue(all(f.duration < 0.02 for f in frames))

    def test_reencode_keeps_duration(self):
        small = reencode_webm(self.webm, self.dir / "small.webm", (48, 32))
        self.assertAlmostEqual(probe(small).duration, probe(self.webm).duration, delta=0.002)
        self.assertAlmostEqual(sum(f.duration for f in iter_frames(small)),
                               sum(f.duration for f in iter_frames(self.webm)), delta=0.002)

    def test_ready_false_for_missing_file(self):
        player = AnimPlayer(self.dir / "δεν-υπάρχει.webm")
        self.assertTrue(_wait(lambda: player.error is not None))
        time.sleep(0.05)                             # το σήμα τέλους είναι ήδη στην ουρά
        self.assertFalse(player.ready())
        self.assertIsNone(player.frame_at(0.0))
        self.assertTrue(player.finished)
        self.assertTrue(player.close())

    def test_ready_false_after_all_frames_taken(self):
        with AnimPlayer(self.gif, loops=1, depth=8) as player:
            self.assertTrue(_wait(player.ready))
            frames = [player.get(timeout=5) for _ in range(4)]
            self.assertTrue(all(frames))
            self.assertTrue(_wait(lambda: player._queue.qsize() == 1))   # μόνο το τέλος
            self.assertFalse(player.ready())

    def test_close_wakes_blocked_get(self):
        player = AnimPlayer(self.webm, start=False)      # δεν θα έρθει ποτέ καρέ
        result = {}

        def consumer():
            result["frame"] = player.get()               # χωρίς timeout
        thread = threading.Thread(target=consumer, daemon=True)
        thread.start()
        time.sleep(0.1)
        self.assertTrue(thread.is_alive())
        self.assertTrue(player.close())
        thread.join(1.0)
        self.assertFalse(thread.is_alive(), "η get() έμεινε μπλοκαρισμένη μετά το close()")
        self.assertIsNone(result["frame"])
        self.assertIsNone(player.get())                  # και μετά: αμέσως None
        self.assertFalse(player.ready())

    def test_close_wakes_blocked_get_while_decoding(self):
        player = AnimPlayer(self.webm, loops=0, depth=2)
        self.assertTrue(_wait(lambda: player._queue.full()))
        self.assertTrue(player.close())
        self.assertIsNone(player.get())

    def test_live_benchmark_never_passes_without_frames(self):
        self.assertFalse(realtime_verdict(False, 0, 180, 0, None))   # decoder δεν ξεκίνησε
        self.assertFalse(realtime_verdict(True, 0, 180, 0, None))
        self.assertFalse(realtime_verdict(True, 100, 150, 0, None))  # < 80%
        self.assertFalse(realtime_verdict(True, 150, 150, 3, None))  # > 2 καθυστερήσεις
        self.assertFalse(realtime_verdict(True, 150, 150, 0, AnimError("x")))
        self.assertFalse(realtime_verdict(True, 0, 0, 0, None))
        self.assertTrue(realtime_verdict(True, 145, 150, 2, None))

    def test_frames_are_contiguous_for_qimage(self):
        for size in (None, (49, 31)):
            frame = next(iter(iter_frames(self.webm, size)))
            self.assertTrue(frame.rgba.flags["C_CONTIGUOUS"])
            self.assertEqual(frame.rgba.strides[0], 4 * frame.width)


if __name__ == "__main__":
    unittest.main()


class PositionTests(unittest.TestCase):
    """Θέση έναρξης του AnimPlayer (μεγέθυνση στη μέση της αναπαραγωγής, review 15/12)."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.webm = make_webm(self.dir / "a.webm", 64, 48, 10, 25)     # 10 × 0,04 s = 0,4 s

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir)

    def first(self, position, **kw):
        with AnimPlayer(self.webm, position=position, **kw) as player:
            self.assertTrue(_wait(player.ready))
            return player.frame_at(position), player.decoded

    def test_starts_at_position(self):
        frame, _ = self.first(0.21)
        self.assertEqual((frame.index, frame.loop), (5, 0))
        self.assertAlmostEqual(frame.start, 0.20, places=3)

    def test_whole_loops_skipped_without_decoding(self):
        frame, decoded = self.first(100 * 0.4 + 0.13)        # λούπα 100, καρέ 3
        self.assertEqual((frame.index, frame.loop), (3, 100))
        self.assertLess(decoded, 30)                          # όχι 100 λούπες αποκωδικοποίηση

    def test_skipped_frames_not_converted(self):
        frames = list(iter_frames(self.webm, skip=0.21))
        self.assertEqual([f.rgba is None for f in frames], [True] * 5 + [False] * 5)
        self.assertAlmostEqual(sum(f.duration for f in frames), 0.4, places=3)

    def test_position_with_limited_loops(self):
        frame, _ = self.first(0.4 + 0.13, loops=2)             # 2η λούπα, καρέ 3
        self.assertEqual((frame.index, frame.loop), (3, 1))
        with AnimPlayer(self.webm, position=10.0, loops=2) as player:   # μετά το τέλος
            self.assertTrue(_wait(lambda: player.finished or player.get(0.01) is None))
            self.assertIsNone(player.frame_at(10.0))
            self.assertEqual(player.decoded, 0)

