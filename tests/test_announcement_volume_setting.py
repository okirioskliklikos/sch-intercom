"""Ένταση ανακοινώσεων από τις Ρυθμίσεις → Ήχοι του Manager (απόφαση χρήστη 07/12/2026).

Προεπιλογή 95%, όρια 40–100%, μήνυμα MESSAGE_ANNOUNCEMENT_VOLUME σε κάθε σύνδεση και σε
κάθε αλλαγή, ο Client κρατά την τελευταία τιμή και την εφαρμόζει από την επόμενη ανακοίνωση.
Χωρίς Windows: ψεύτική έξοδος ήχου (tests.test_announcement_volume.FakeMaster).
"""
from __future__ import annotations

import io
from contextlib import redirect_stdout
from pathlib import Path
import socket
import tempfile
import unittest
from unittest import mock
import uuid

from client.main import pump_frames
from client.windows_volume import AnnouncementVolume, AudioPolicyWorker
from director.sounds import SoundDistributor, SoundStore, main as sounds_main, sounds_dir
from shared import announcement_volume as av
from shared.audio import (BLOCK_BYTES, MESSAGE_ANNOUNCEMENT_VOLUME, MESSAGE_SOUNDS,
                          MESSAGE_STREAM_STOP, ControlMessage, decode_announcement_volume,
                          encode_announcement_volume, encode_control, encode_frame,
                          receive_message)
from shared.jitter import DelayTracker, JitterBuffer
from tests.test_announcement_volume import FakeMaster

ROOM = "C2627-Γ1"


class PayloadTests(unittest.TestCase):
    def test_defaults_and_limits(self):
        self.assertEqual((av.DEFAULT, av.MINIMUM, av.MAXIMUM, av.STEP), (95, 40, 100, 5))
        self.assertEqual(av.snap(72), 70)
        self.assertEqual(av.snap(10), 40)
        self.assertEqual(av.snap(130), 100)

    def test_round_trip_and_rejects_bad_values(self):
        frame = encode_announcement_volume(80)
        self.assertEqual(frame[3], MESSAGE_ANNOUNCEMENT_VOLUME)
        self.assertEqual(decode_announcement_volume(frame[20:]), 80)
        for bad in (39, 101, "80", 80.0, True):
            with self.assertRaises(ValueError):
                encode_announcement_volume(bad)
        for payload in (b"{}", b'{"volume":30}', b'{"volume":80,"x":1}', b"\xff"):
            with self.assertRaises(ValueError):
                decode_announcement_volume(payload)


class ClientVolumeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / av.CLIENT_FILE

    def test_default_then_persisted_value(self):
        setting = av.ClientVolume(self.path)
        self.assertEqual(setting.value, 95)
        self.assertTrue(setting.set(60))
        self.assertFalse(setting.set(60))
        self.assertEqual(av.ClientVolume(self.path).value, 60)

    def test_corrupt_file_means_default_and_fixed_ignores_manager(self):
        self.path.write_text("{χαλασμένο", encoding="utf-8")
        self.assertEqual(av.ClientVolume(self.path).value, 95)
        fixed = av.ClientVolume(self.path, fixed=60)
        self.assertFalse(fixed.set(80))
        self.assertEqual(fixed.value, 60)


class ManagerStoreTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = SoundStore(sounds_dir(self.root))

    def test_store_default_set_and_reload(self):
        self.assertEqual(self.store.volume(), 95)
        self.store.set_volume(60)
        self.assertEqual(SoundStore(sounds_dir(self.root)).volume(), 60)
        with self.assertRaises(ValueError):
            self.store.set_volume(35)
        self.assertEqual(self.store.volume(), 60)

    def test_distributor_sends_on_attach_and_only_on_change(self):
        broadcaster = mock.Mock()
        broadcaster.clients_snapshot.return_value = []
        logs = []
        distributor = SoundDistributor(self.store, log=logs.append)
        distributor.attach(broadcaster)
        frame = broadcaster.set_volume.call_args.args[0]
        self.assertEqual(decode_announcement_volume(frame[20:]), 95)
        distributor.poll()
        self.assertEqual(broadcaster.set_volume.call_count, 1)
        self.store.set_volume(70)
        distributor.poll()
        self.assertEqual(decode_announcement_volume(
            broadcaster.set_volume.call_args.args[0][20:]), 70)
        self.assertTrue(any("70%" in line for line in logs))
        distributor.detach()
        broadcaster.clear_volume.assert_called_once()

    def test_cli_shows_and_sets(self):
        registry = self.root / "clients-registry.json"
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(sounds_main(["--registry-file", str(registry), "volume", "55"]), 0)
            self.assertEqual(sounds_main(["--registry-file", str(registry), "volume"]), 0)
        self.assertIn("Ένταση ανακοινώσεων: 55%", out.getvalue())
        self.assertEqual(self.store.volume(), 55)
        with redirect_stdout(io.StringIO()), mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(sounds_main(["--registry-file", str(registry), "volume", "20"]), 2)


class BroadcasterTests(unittest.TestCase):
    def test_new_connection_gets_volume_and_changes_reach_everyone(self):
        from director.broadcast import AudioBroadcaster
        broadcaster = AudioBroadcaster()
        self.addCleanup(broadcaster.close)
        broadcaster.set_volume(encode_announcement_volume(95))
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)
        client_side = socket.create_connection(listener.getsockname())
        self.addCleanup(client_side.close)
        director_side, _ = listener.accept()
        self.assertTrue(broadcaster.add_client(director_side, str(uuid.uuid4()), ROOM))
        client_side.settimeout(2)
        message = receive_message(client_side)
        self.assertIsInstance(message, ControlMessage)
        self.assertEqual((message.kind, decode_announcement_volume(message.payload)),
                         (MESSAGE_ANNOUNCEMENT_VOLUME, 95))
        self.assertEqual(broadcaster.set_volume(encode_announcement_volume(60)), 1)
        message = receive_message(client_side)
        self.assertEqual(decode_announcement_volume(message.payload), 60)
        broadcaster.clear_volume()


class ClientApplyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_pump_frames_reports_volume_and_old_client_ignores(self):
        sender, receiver = socket.socketpair()
        self.addCleanup(receiver.close)
        sender.sendall(encode_announcement_volume(70))
        newer = encode_announcement_volume(70)
        sender.sendall(newer[:3] + bytes([99]) + newer[4:])   # μήνυμα νεότερου Manager
        sender.close()
        jitter = JitterBuffer(10, BLOCK_BYTES, prefill_blocks=1)
        seen = []
        with self.assertRaises(EOFError), redirect_stdout(io.StringIO()):
            pump_frames(receiver, jitter, DelayTracker(), announcement_volume=seen.append)
        self.assertEqual(seen, [70])         # το άγνωστο μήνυμα 99 αγνοήθηκε

    def test_new_value_applies_from_next_announcement_not_during(self):
        master = FakeMaster(volume=0.2)
        controller = AnnouncementVolume(master, self.root / "recovery.json",
                                        target_percent=95, log=lambda _: None, ramp_ms=0)
        worker = AudioPolicyWorker(lambda: controller, log=lambda _: None)
        self.addCleanup(worker.close)
        worker.begin()
        self.assertTrue(worker.wait_idle())
        self.assertAlmostEqual(master.volume, 0.95)
        worker.set_target(60)               # στη μέση ανακοίνωσης: καμία αλλαγή τώρα
        self.assertAlmostEqual(master.volume, 0.95)
        worker.end()
        self.assertTrue(worker.wait_idle())
        self.assertAlmostEqual(master.volume, 0.2)
        worker.begin()
        self.assertTrue(worker.wait_idle())
        self.assertAlmostEqual(master.volume, 0.6)
        worker.end()
        self.assertTrue(worker.wait_idle())
        self.assertAlmostEqual(master.volume, 0.2)

    def test_end_to_end_message_then_announcement_uses_new_volume(self):
        master = FakeMaster(volume=0.3)
        controller = AnnouncementVolume(master, self.root / "recovery.json",
                                        target_percent=95, log=lambda _: None, ramp_ms=0)
        worker = AudioPolicyWorker(lambda: controller, log=lambda _: None)
        self.addCleanup(worker.close)
        setting = av.ClientVolume(self.root / av.CLIENT_FILE)

        def on_volume(level):
            if setting.set(level):
                worker.set_target(level)

        sender, receiver = socket.socketpair()
        self.addCleanup(receiver.close)
        sender.sendall(encode_announcement_volume(50))
        for seq in range(3):
            sender.sendall(encode_frame(bytes(BLOCK_BYTES), seq, 0))
        sender.close()
        jitter = JitterBuffer(10, BLOCK_BYTES, prefill_blocks=1)
        jitter.standby()
        with self.assertRaises(EOFError), redirect_stdout(io.StringIO()):
            pump_frames(receiver, jitter, DelayTracker(), volume=worker,
                        announcement_volume=on_volume)
        self.assertTrue(worker.wait_idle())
        self.assertAlmostEqual(master.volume, 0.5)
        self.assertEqual(av.ClientVolume(self.root / av.CLIENT_FILE).value, 50)


class BackupTests(unittest.TestCase):
    def setUp(self):
        from tests.test_backup import BackupTests as Base
        fixture = Base("test_roundtrip_identity_registry_optional_files")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture

    def test_volume_round_trip_and_old_backup_means_default(self):
        from director.backup import _sounds_section, _valid_sounds
        self.assertIsNone(_sounds_section(self.fixture.old))     # όλα προκαθορισμένα
        SoundStore(sounds_dir(self.fixture.old)).set_volume(60)
        section = _sounds_section(self.fixture.old)
        self.assertTrue(_valid_sounds(section))
        self.assertFalse(_valid_sounds({**section, "config": {**section["config"], "volume": 20}}))
        self.fixture.make()
        self.fixture.transfer(replace_identity=True)
        self.assertEqual(SoundStore(sounds_dir(self.fixture.new)).volume(), 60)
        # Backup με προκαθορισμένη ένταση: η επαναφορά δίνει 95%.
        SoundStore(sounds_dir(self.fixture.old)).set_volume(95)
        self.fixture.backup.unlink()
        self.fixture.make()
        self.fixture.transfer(accept_older=True)
        self.assertEqual(SoundStore(sounds_dir(self.fixture.new)).volume(), 95)


if __name__ == "__main__":
    unittest.main()
