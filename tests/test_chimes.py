"""Ζωντανή ανακοίνωση Α2: ήχοι έναρξης/λήξης (Director, Client, μήνυμα)."""
from __future__ import annotations

from pathlib import Path
from unittest import mock
import array
import socket
import tempfile
import threading
import time
import unittest

from client.chimes import ClientChimes
from client.main import pump_frames
from client.sounds import SoundCache
from director.broadcast import AudioBroadcaster
from director.chimes import (PHASE_END, PHASE_IDLE, PHASE_LIVE, PHASE_START,
                             AnnouncementChimes, AnnouncementSequence)
from director.gui import DirectorMicrophone
from director.sounds import SoundStore
from shared import default_sounds as ds
from shared.audio import (BLOCK_BYTES, ControlMessage, Frame, MESSAGE_CHIME, MESSAGE_KEEPALIVE,
                          MESSAGE_STREAM_STOP, decode_chime, encode_chime, receive_message)
from shared.chime import RATE, ChimeError, ChimePlayer
from shared.jitter import DelayTracker

START = ds.default_entry("start")["sha256"]
END = ds.default_entry("end")["sha256"]


class FakeStream:
    """Ψεύτικη έξοδος: τρέχει το callback όταν ζητηθεί (``pull``)."""

    def __init__(self, callback):
        self.callback = callback
        self.active = False
        self.closed = False

    def start(self):
        self.active = True

    def stop(self):
        self.active = False

    def close(self):
        self.closed = True

    def pull(self, frames: int) -> array.array:
        out = bytearray(2 * frames)
        try:
            self.callback(out, frames, None, None)
        except Exception:  # noqa: BLE001 — CallbackStop: τέλος του ήχου
            self.active = False
        return array.array("h", bytes(out))


class FakeOutput:
    def __init__(self):
        self.streams: list[FakeStream] = []

    def __call__(self, callback):
        stream = FakeStream(callback)
        self.streams.append(stream)
        return stream


class MessageTests(unittest.TestCase):
    def test_chime_round_trip_and_rejections(self):
        left, right = socket.socketpair()
        with left, right:
            left.sendall(encode_chime("start", START))
            message = receive_message(right)
        self.assertEqual(message.kind, MESSAGE_CHIME)
        self.assertEqual(decode_chime(message.payload), {"role": "start", "sha256": START})
        for role, digest in (("alarm", START), ("start", "xyz"), ("", START)):
            with self.assertRaises(ValueError):
                encode_chime(role, digest)
        with self.assertRaises(ValueError):
            decode_chime(b'{"role":"start"}')


class ChimePlayerTests(unittest.TestCase):
    def setUp(self):
        self.output = FakeOutput()
        self.player = ChimePlayer(output=self.output)

    def test_play_returns_duration_and_ends(self):
        seconds = self.player.play(ds.default_path("start"))
        self.assertAlmostEqual(seconds, 3.2, delta=0.1)
        stream = self.output.streams[-1]
        self.assertTrue(self.player.busy)
        total = 0
        while stream.active:
            total += len(stream.pull(4800))
        self.assertGreaterEqual(total, int(seconds * RATE))
        self.assertFalse(self.player.busy)
        self.assertTrue(stream.closed)

    def test_greek_name_and_cache(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "λήξη.mp3"
            path.write_bytes(ds.default_path("end").read_bytes())
            first = self.player.samples(path)
            self.assertIs(self.player.samples(path), first)
            self.assertAlmostEqual(self.player.duration(path), 3.4, delta=0.1)

    def test_fade_out_is_gradual_then_silent(self):
        self.player.play(ds.default_path("start"))
        stream = self.output.streams[-1]
        stream.pull(RATE)                              # 1 s με πλήρη ένταση
        self.player.fade_out(0.1)
        faded = stream.pull(RATE // 10)
        quarter = len(faded) // 4
        head = max(abs(v) for v in faded[:quarter])
        tail = max(abs(v) for v in faded[-quarter:])
        self.assertGreater(head, tail * 2)
        stream.pull(480)
        self.assertFalse(stream.active)                # το υπόλοιπο αρχείο δεν παίζει
        self.assertFalse(self.player.busy)

    def test_bad_file_and_missing_output(self):
        with tempfile.TemporaryDirectory() as temp:
            bad = Path(temp) / "x.mp3"
            bad.write_bytes(b"\0" * 100)
            with self.assertRaises(ChimeError):
                self.player.play(bad)

        def broken(_callback):
            raise OSError("no device")
        with self.assertRaisesRegex(ChimeError, "έξοδος ήχου"):
            ChimePlayer(output=broken).play(ds.default_path("start"))


class FakeReport:
    def __init__(self):
        self.events = []

    def event(self, kind, **fields):
        self.events.append((kind, fields))


class ClientChimesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cache = SoundCache(Path(self.temp.name) / "sounds")
        self.output = FakeOutput()
        self.logs = []
        self.report = FakeReport()
        self.chimes = ClientChimes(self.cache, ChimePlayer(output=self.output),
                                   log=self.logs.append, report=self.report)

    def test_resolve_cached_default_and_missing(self):
        data = ds.default_path("start").read_bytes() + b"\0"
        import hashlib
        digest = hashlib.sha256(data).hexdigest()
        self.cache.store(digest, data)
        self.assertEqual(self.chimes.resolve("start", digest), self.cache.path(digest))
        self.assertEqual(self.chimes.resolve("start", START), ds.default_path("start"))
        self.assertEqual(self.logs, [])
        self.assertEqual(self.chimes.resolve("end", "f" * 64), ds.default_path("end"))
        self.assertIn("προκαθορισμένος", self.logs[0])

    def test_start_then_cancel_fades_only_start(self):
        self.chimes.start(START)
        self.assertTrue(self.chimes.busy)
        self.assertEqual(self.report.events[0][0], "chime")
        self.assertEqual(self.report.events[0][1]["role"], "start")
        self.chimes.cancel()
        self.assertEqual(self.report.events[-1][0], "chime-cancel")
        stream = self.output.streams[-1]
        for _ in range(20):
            stream.pull(4800)
        self.assertFalse(self.chimes.busy)

    def test_end_waits_until_voice_drained(self):
        drained = threading.Event()
        self.chimes.end(END, drained.is_set)
        time.sleep(0.1)
        self.assertTrue(self.chimes.busy)
        self.assertEqual(self.output.streams, [])
        drained.set()
        for _ in range(100):
            if self.output.streams:
                break
            time.sleep(0.01)
        self.assertEqual(len(self.output.streams), 1)
        self.assertEqual(self.report.events[-1][1]["role"], "end")

    def test_new_start_cancels_pending_end(self):
        never = threading.Event()
        self.chimes.end(END, never.is_set)
        self.chimes.start(START)
        time.sleep(0.05)
        self.assertEqual([e[1]["role"] for e in self.report.events if e[0] == "chime"], ["start"])
        self.chimes.close()
        self.assertFalse(self.chimes.busy)

    def test_cancel_does_not_touch_end_chime(self):
        self.chimes.end(END, lambda: True)
        for _ in range(100):
            if self.output.streams:
                break
            time.sleep(0.01)
        self.chimes.cancel()
        self.assertNotIn("chime-cancel", [e[0] for e in self.report.events])


class PumpTests(unittest.TestCase):
    """Η σειρά μηνυμάτων στον Client (ίδια FIFO ουρά με τα PCM)."""

    class Connection:
        def gettimeout(self):
            return None

    class Volume:
        def __init__(self):
            self.active = False
            self.events = []

        def begin(self):
            self.active = True
            self.events.append("begin")

        def end(self):
            self.active = False
            self.events.append("end")

    def run_pump(self, messages, chimes, *, idle_after=0.0):
        volume = self.Volume()
        announcement = mock.Mock()
        items = list(messages)

        def receive(_connection, deadline=None):
            if not items:
                raise EOFError
            item = items.pop(0)
            if item == "wait":
                time.sleep(idle_after)
                return ControlMessage(MESSAGE_KEEPALIVE)
            return item

        jitter = mock.Mock(mode="αναμονή", underruns=0, dropped=0)
        with mock.patch("client.main.receive_message", side_effect=receive), \
                mock.patch("client.main.AUDIO_RESTORE_GRACE_SECONDS", 0.0):
            with self.assertRaises(EOFError):
                pump_frames(self.Connection(), jitter, DelayTracker(), volume=volume,
                            announcement=announcement, chimes=chimes)
        return volume, announcement

    @staticmethod
    def chime(role, digest):
        return ControlMessage(MESSAGE_CHIME, encode_chime(role, digest)[20:])

    def test_start_chime_begins_volume_and_stop_without_voice_cancels(self):
        chimes = mock.Mock(busy=False)
        volume, announcement = self.run_pump(
            [self.chime("start", START), ControlMessage(MESSAGE_STREAM_STOP), "wait"], chimes)
        chimes.start.assert_called_once_with(START)
        chimes.cancel.assert_called_once()
        chimes.end.assert_not_called()
        self.assertEqual(volume.events, ["begin", "end"])
        self.assertEqual([c.args[0] for c in announcement.set.call_args_list], [True, False])

    def test_voice_then_end_chime_keeps_volume_until_chime_done(self):
        chimes = mock.Mock(busy=True)
        frame = Frame(0, 0, b"\0" * BLOCK_BYTES)
        volume, _ = self.run_pump(
            [self.chime("start", START), frame, ControlMessage(MESSAGE_STREAM_STOP),
             self.chime("end", END), "wait", "wait"], chimes)
        chimes.cancel.assert_not_called()
        self.assertEqual(chimes.end.call_args.args[0], END)
        self.assertEqual(volume.events, ["begin"])        # ο ήχος λήξης παίζει ακόμη
        chimes.busy = False
        volume, _ = self.run_pump(
            [self.chime("start", START), frame, ControlMessage(MESSAGE_STREAM_STOP),
             self.chime("end", END), "wait"], chimes)
        self.assertEqual(volume.events, ["begin", "end"])

    def test_without_chimes_messages_are_ignored(self):
        volume, _ = self.run_pump([self.chime("start", START), "wait"], None)
        self.assertEqual(volume.events, [])


class FakeTimer:
    def __init__(self, seconds, function):
        self.seconds, self.function = seconds, function
        self.cancelled = False

    def start(self):
        FakeTimer.last = self

    def cancel(self):
        self.cancelled = True

    def fire(self):
        if not self.cancelled:
            self.function()


class SequenceTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.now = 100.0
        calls = self.calls

        class Controls:
            active = False

            def start(self, rooms):
                calls.append(("targets", rooms))
                self.active = True

            def stop(self):
                calls.append(("stop",))
                self.active = False

        class Gate:
            def open(self):
                calls.append(("gate", True))

            def close(self):
                calls.append(("gate", False))

        class Chimes:
            player = None

            def start(self):
                calls.append(("chime", "start"))
                return 3.0

            def end(self):
                calls.append(("chime", "end"))
                return 2.5

            def cancel(self):
                calls.append(("cancel",))

        self.controls = Controls()
        self.sequence = AnnouncementSequence(self.controls, Gate(), Chimes(),
                                             clock=lambda: self.now, timer=FakeTimer)

    def test_full_cycle_order(self):
        self.sequence.start({"Α1"})
        self.assertEqual(self.sequence.phase, PHASE_START)
        self.assertEqual(self.calls, [("targets", {"Α1"}), ("chime", "start")])
        self.assertEqual(FakeTimer.last.seconds, 3.0)
        FakeTimer.last.fire()
        self.assertEqual(self.sequence.phase, PHASE_LIVE)
        self.assertEqual(self.calls[-1], ("gate", True))
        self.calls.clear()
        self.sequence.stop()
        # πύλη → ήχος λήξης (ακόμη επιλεγμένοι) → STREAM_STOP
        self.assertEqual(self.calls, [("gate", False), ("chime", "end"), ("stop",)])
        self.assertEqual(self.sequence.phase, PHASE_END)
        self.assertAlmostEqual(self.sequence.remaining, 2.5)
        self.sequence.start(None)                  # όχι νέα έναρξη στον ήχο λήξης
        self.assertEqual(self.calls[-1], ("stop",))
        self.now += 2.6
        self.assertEqual(self.sequence.phase, PHASE_IDLE)

    def test_stop_during_start_chime_cancels_without_end_chime(self):
        self.sequence.start(None)
        timer = FakeTimer.last
        self.calls.clear()
        self.sequence.stop()
        self.assertTrue(timer.cancelled)
        self.assertEqual(self.calls, [("gate", False), ("stop",), ("cancel",)])
        self.assertEqual(self.sequence.phase, PHASE_IDLE)
        timer.function()                           # αργοπορημένος timer: τίποτα
        self.assertNotIn(("gate", True), self.calls)

    def test_mute_during_start_chime_keeps_gate_closed(self):
        self.sequence.start(None)
        self.sequence.set_voice(False)
        FakeTimer.last.fire()
        self.assertNotIn(("gate", True), self.calls)
        self.sequence.set_voice(True)
        self.assertEqual(self.calls[-1], ("gate", True))

    def test_without_chimes_voice_opens_at_once(self):
        calls = []
        gate = mock.Mock()
        controls = mock.Mock()
        sequence = AnnouncementSequence(controls, gate, None, timer=FakeTimer)
        sequence.start(None)
        gate.open.assert_called_once()
        self.assertEqual(sequence.phase, PHASE_LIVE)
        sequence.stop()
        self.assertEqual(sequence.phase, PHASE_IDLE)
        self.assertEqual(calls, [])


class FakeSession:
    def __init__(self, client_id, room):
        self.client_id, self.room = client_id, room
        self.selected = False
        self.frames = []

    def set_selected(self, selected):
        self.selected = selected

    def enqueue(self, frame):
        self.frames.append(frame)
        return False

    def stop(self):
        pass

    def join(self, timeout):
        pass


class DirectorChimesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = SoundStore(Path(self.temp.name) / "sounds")
        self.broadcaster = AudioBroadcaster(on_event=lambda line: None)
        self.addCleanup(self.broadcaster.close)
        self.a = FakeSession("11111111-1111-1111-1111-111111111111", "Α1")
        self.b = FakeSession("22222222-2222-2222-2222-222222222222", "Β1")
        self.broadcaster._sessions = {self.a.client_id: self.a, self.b.client_id: self.b}

    def test_only_selected_rooms_get_chime_and_local_option(self):
        player = mock.Mock()
        local = {"value": True}
        chimes = AnnouncementChimes(self.store, self.broadcaster, player,
                                    local=lambda: local["value"], log=lambda line: None)
        self.broadcaster.set_targets(rooms={"Α1"})
        seconds = chimes.start()
        self.assertAlmostEqual(seconds, 3.2, delta=0.1)
        self.assertEqual(len(self.a.frames), 1)
        self.assertEqual(self.b.frames, [])
        self.assertEqual(decode_chime(self.a.frames[0][20:]), {"role": "start", "sha256": START})
        player.play.assert_called_once_with(ds.default_path("start"))
        local["value"] = False
        chimes.end()
        self.assertEqual(player.play.call_count, 1)        # «όχι εδώ»
        self.assertEqual(decode_chime(self.a.frames[1][20:])["role"], "end")

    def test_local_failure_never_blocks_announcement(self):
        player = mock.Mock()
        player.play.side_effect = ChimeError("χωρίς ηχεία")
        logs = []
        chimes = AnnouncementChimes(self.store, self.broadcaster, player, log=logs.append)
        self.broadcaster.set_targets(rooms=None)
        self.assertGreater(chimes.start(), 0)
        self.assertEqual(len(self.a.frames) + len(self.b.frames), 2)
        self.assertIn("χωρίς ηχεία", logs[0])

    def test_microphone_phases_with_chimes(self):
        chimes = mock.Mock()
        chimes.start.return_value = 3.0
        chimes.end.return_value = 2.0
        now = [0.0]

        def stream(gate, stop, ready_callback, level_callback, **_):
            ready_callback()
            stop.wait(5)

        mic = DirectorMicrophone(stream, self.broadcaster, chimes=chimes, timer=FakeTimer,
                                 clock=lambda: now[0])
        self.addCleanup(mic.shutdown)
        mic.sequence.clock = lambda: now[0]
        mic.start_announcement(None)
        self.assertTrue(mic.live)
        self.assertEqual(mic.phase, PHASE_START)
        self.assertFalse(mic.gate.is_open)
        FakeTimer.last.fire()
        self.assertTrue(mic.gate.is_open)
        mic.set_muted(True)
        self.assertFalse(mic.gate.is_open)
        mic.set_muted(False)
        mic.stop_announcement()
        self.assertFalse(mic.live)
        self.assertEqual(mic.phase, PHASE_END)
        self.assertFalse(mic.can_start)
        now[0] = 3.0
        self.assertTrue(mic.can_start)


if __name__ == "__main__":
    unittest.main()
