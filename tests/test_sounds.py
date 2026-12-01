"""Ζωντανή ανακοίνωση Α1: ήχοι ανακοινώσεων (αποθήκευση, έλεγχος MP3, διανομή στους Clients)."""
from __future__ import annotations

from pathlib import Path
import socket
import tempfile
import threading
import unittest
from unittest import mock
import uuid

from client.main import pump_frames
from client.sounds import SoundCache, SoundSync
from director.sounds import (SoundDistributor, SoundError, SoundStore, check_mp3,
                             main as sounds_main, sounds_dir)
from shared import default_sounds as ds
from shared.audio import (MESSAGE_SOUNDS, ControlMessage, decode_sounds, encode_sounds,
                          receive_message)
from shared.device_identity import create_device_identity
from shared.jitter import DelayTracker
from shared.transport_security import client_context
from shared.update_protocol import UpdateProtocolError, parse_sounds, sounds_message
from tests.test_failure_scenarios import ROOM, wait_until
from tests.test_updates import ServerFixture


def _audio_frames(data: bytes) -> bytes:
    """Τα frames ήχου ενός MP3 χωρίς ID3 και χωρίς το πρώτο frame «Info» (το οποίο δηλώνει
    το πλήθος frames και σταματά τον αποκωδικοποιητή). Μόνο MPEG-1 Layer III (όπως οι δικοί μας)."""
    start = 0
    if data[:3] == b"ID3":
        start = 10 + ((data[6] & 0x7F) << 21 | (data[7] & 0x7F) << 14
                      | (data[8] & 0x7F) << 7 | (data[9] & 0x7F))
    header = data[start:start + 4]
    bitrates = (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)
    rates = (44100, 48000, 32000)
    length = (144 * bitrates[header[2] >> 4] * 1000 // rates[(header[2] >> 2) & 3]
              + ((header[2] >> 1) & 1))
    return data[start + length:]


def long_mp3(folder: Path, repeats: int, name: str = "long.mp3") -> Path:
    """MP3 μεγαλύτερης διάρκειας: ο συναγερμός (6,5 s) ``repeats`` φορές στη σειρά."""
    path = Path(folder) / name
    data = ds.default_path("alarm").read_bytes()
    path.write_bytes(_audio_frames(data) * repeats)
    return path


class DefaultSoundsTests(unittest.TestCase):
    def test_defaults_exist_and_are_valid_mp3(self):
        for role in ds.ROLES:
            seconds = check_mp3(ds.default_path(role), role)
            self.assertGreater(seconds, 1.0)
            self.assertLessEqual(seconds, ds.MAX_SECONDS[role])
        self.assertEqual(len(ds.default_hashes()), 3)

    def test_manifest_check_ignores_unknown_roles(self):
        entry = {"sha256": "a" * 64, "size": 10}
        self.assertEqual(ds.check_manifest({"start": entry, "future": entry}), {"start": entry})
        for bad in ({"start": {"sha256": "x", "size": 1}},
                    {"end": {"sha256": "a" * 64, "size": ds.MAX_BYTES + 1}}, []):
            with self.assertRaises(ValueError):
                ds.check_manifest(bad)
        self.assertEqual(ds.duration_text(3.2), "0:03")
        self.assertEqual(ds.duration_text(48), "0:48")

    def test_sounds_message_round_trip_fits_control_limit(self):
        manifest = {role: ds.default_entry(role) for role in ds.ROLES}
        frame = encode_sounds(manifest)
        left, right = socket.socketpair()
        with left, right:
            left.sendall(frame)
            message = receive_message(right)
        self.assertEqual(message.kind, MESSAGE_SOUNDS)
        self.assertEqual(decode_sounds(message.payload), manifest)


class CheckMp3Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_rejections_have_user_messages(self):
        wav = self.root / "x.wav"
        wav.write_bytes(b"RIFF....")
        with self.assertRaisesRegex(SoundError, "δεν είναι MP3"):
            check_mp3(wav, "start")
        garbage = self.root / "garbage.mp3"
        garbage.write_bytes(bytes(range(256)) * 40)
        with self.assertRaisesRegex(SoundError, "δεν διαβάζεται ως MP3"):
            check_mp3(garbage, "start")
        big = self.root / "big.mp3"
        big.write_bytes(b"\0" * (ds.MAX_BYTES + 1))
        with self.assertRaisesRegex(SoundError, r"2,0 MB \(όριο 2 MB\)"):
            check_mp3(big, "start")
        long = long_mp3(self.root, 3)       # ~19,5 s
        with self.assertRaisesRegex(SoundError, r"διαρκεί 0:\d\d \(όριο 0:15\)"):
            check_mp3(long, "end")
        self.assertGreater(check_mp3(long, "alarm"), 15)   # ο συναγερμός έχει όριο 60 s


    def test_greek_file_name_is_decoded_from_memory(self):
        """Windows: το miniaudio δεν ανοίγει διαδρομές με ελληνικά· διαβάζουμε τα bytes εμείς."""
        import miniaudio
        path = self.root / "λήξη-σχολική.mp3"
        path.write_bytes(ds.default_path("end").read_bytes())
        refuse = mock.Mock(side_effect=miniaudio.DecodeError("cannot load/decode file"))
        with mock.patch.object(miniaudio, "mp3_read_file_s16", refuse), \
                mock.patch.object(miniaudio, "decode_file", refuse):
            self.assertGreater(check_mp3(path, "end"), 1.0)
            from director.sounds_view import LocalPlayer
            with mock.patch("sounddevice.RawOutputStream") as stream:
                player = LocalPlayer()
                player.play(path)
                player.stop()
            stream.assert_called_once()
        refuse.assert_not_called()


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = SoundStore(sounds_dir(self.root))

    def custom(self, name="ληξη-σχολικη.mp3") -> Path:
        path = self.root / name
        path.write_bytes(ds.default_path("start").read_bytes() * 2)
        return path

    def test_defaults_then_custom_then_default_again(self):
        self.assertTrue(all(item.default for item in self.store.all()))
        self.assertEqual(self.store.manifest()["end"], ds.default_entry("end"))
        info = self.store.set_custom("end", self.custom())
        self.assertFalse(info.default)
        self.assertEqual(info.name, "ληξη-σχολικη.mp3")
        self.assertEqual(self.store.manifest()["end"]["sha256"], info.sha256)
        self.assertEqual(self.store.path_for_hash(info.sha256), info.path)
        self.assertTrue(info.path.is_file())
        back = self.store.set_default("end")
        self.assertTrue(back.default)
        self.assertFalse(info.path.exists())          # αχρησιμοποίητο αρχείο σβήνεται
        self.assertIsNone(self.store.path_for_hash(info.sha256))

    def test_rejected_file_keeps_previous(self):
        first = self.store.set_custom("start", self.custom("a.mp3"))
        with self.assertRaises(SoundError):
            self.store.set_custom("start", long_mp3(self.root, 3))
        self.assertEqual(self.store.info("start").sha256, first.sha256)

    def test_missing_custom_file_falls_back_to_default(self):
        info = self.store.set_custom("alarm", self.custom())
        info.path.unlink()
        current = self.store.info("alarm")
        self.assertTrue(current.default)
        self.assertIn("Λείπει", current.error)

    def test_cli_changes_are_seen_by_running_store(self):
        registry = self.root / "clients-registry.json"
        self.store.manifest()
        with mock.patch("sys.stdout"):
            self.assertEqual(sounds_main(["--registry-file", str(registry), "set", "start",
                                          str(self.custom())]), 0)
        self.assertFalse(self.store.info("start").default)
        with mock.patch("sys.stdout"), mock.patch("sys.stderr"):
            self.assertEqual(sounds_main(["--registry-file", str(registry), "set", "end",
                                          str(long_mp3(self.root, 3))]), 2)
            self.assertEqual(sounds_main(["--registry-file", str(registry), "default",
                                          "start"]), 0)
        self.assertTrue(self.store.info("start").default)


class DistributorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = SoundStore(Path(self.temp.name) / "sounds")
        self.now = [0.0]
        self.logs = []
        self.distributor = SoundDistributor(self.store, log=self.logs.append,
                                            repush_seconds=60, clock=lambda: self.now[0])
        self.broadcaster = mock.Mock()
        self.broadcaster.clients_snapshot.return_value = [("a", "R1"), ("b", "R1"), ("c", "R2")]

    def test_push_on_attach_and_change_repush_to_lagging(self):
        self.distributor.attach(self.broadcaster)
        frame = self.broadcaster.set_sounds.call_args.args[0]
        self.assertEqual(decode_sounds(frame[20:]), self.store.manifest())
        all_hashes = [entry["sha256"] for entry in self.store.manifest().values()]
        self.distributor.record("a", all_hashes)
        self.distributor.record("b", all_hashes)
        self.distributor.poll()
        self.now[0] = 61
        self.distributor.poll()
        self.broadcaster.resend_sounds.assert_called_once_with(["c"])
        # Αλλαγή ήχου: νέα λίστα σε όλους.
        custom = Path(self.temp.name) / "c.mp3"
        custom.write_bytes(ds.default_path("end").read_bytes() * 2)
        self.store.set_custom("start", custom)
        self.distributor.poll()
        self.assertEqual(self.broadcaster.set_sounds.call_count, 2)
        self.assertTrue(any("Νέοι ήχοι" in line for line in self.logs))
        self.distributor.detach()
        self.broadcaster.clear_sounds.assert_called_once()

    def test_coverage_counts_only_active_rooms(self):
        manifest = self.store.manifest()
        hashes = [entry["sha256"] for entry in manifest.values()]
        self.distributor.record("a", hashes)
        self.distributor.record("b", [manifest["start"]["sha256"]])
        self.distributor.record("c", hashes)
        coverage = self.distributor.coverage([("a", "R1"), ("b", "R1"), ("c", "R2")])
        self.assertEqual((coverage["start"].ok, coverage["start"].total), (2, 2))
        self.assertEqual((coverage["end"].ok, coverage["end"].total, coverage["end"].missing),
                         (1, 2, ("R1",)))
        # Ο b αποσυνδέθηκε: η R1 μετρά μόνο τον a.
        coverage = self.distributor.coverage([("a", "R1"), ("c", "R2")])
        self.assertEqual((coverage["end"].ok, coverage["end"].total), (2, 2))
        self.assertEqual(self.distributor.coverage([])["end"].total, 0)


class ClientMessageTests(unittest.TestCase):
    def test_pump_frames_passes_sounds_and_ignores_invalid(self):
        manifest = {role: ds.default_entry(role) for role in ds.ROLES}
        received = []
        left, right = socket.socketpair()
        with left, right:
            right.settimeout(2)
            left.sendall(encode_sounds(manifest))
            bad = encode_sounds(manifest)[:20]
            import struct
            payload = b'{"start":{"sha256":"zz","size":1}}'
            left.sendall(bad[:4] + struct.pack("!I", len(payload)) + bad[8:20] + payload)
            left.sendall(encode_sounds({"start": manifest["start"]}))
            left.close()
            jitter = mock.Mock(mode="αναμονή")
            with mock.patch("builtins.print"):
                with self.assertRaises(EOFError):
                    pump_frames(right, jitter, DelayTracker(), sounds=received.append)
        self.assertEqual(received, [manifest, {"start": manifest["start"]}])

    def test_hello_message_checks(self):
        message = sounds_message("id", ["a" * 64, "a" * 64])
        self.assertEqual(parse_sounds(message)["have"], ["a" * 64])
        with self.assertRaises(UpdateProtocolError):
            parse_sounds({**message, "have": ["nothex"]})


class SoundTransferTests(ServerFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        root = Path(self._tls_temp.name)
        self.sounds = SoundStore(root / "manager-sounds")
        self.custom = root / "ληξη.mp3"
        self.custom.write_bytes(ds.default_path("start").read_bytes() * 6)   # >256 KB: 2 κομμάτια

    def open_with_sounds(self, **options):
        self.distributor = SoundDistributor(self.sounds, log=self.logs.append, **options)
        from director.main import RegistryTrust
        self.trust = RegistryTrust(self.registry, self.director_cert, self.director_key)
        from director.updates import UpdateServer
        self.updates = UpdateServer(self.trust, self.store, self.status, host="127.0.0.1",
                                    port=0, log=self.logs.append, watch_seconds=0.05)
        self.updates.sounds = self.distributor
        self.assertTrue(self.updates.open(push=self.pushed.append))
        self.addCleanup(self.updates.stop)

    def sync(self, label="pc", approve=True):
        client_id = str(uuid.uuid4())
        folder = Path(self._tls_temp.name) / label
        cert, key, password = create_device_identity(folder / "credentials", client_id)
        if approve:
            self.trust.approve(client_id, ROOM, cert.read_bytes())
        context = client_context(self.director_cert, certfile=cert, keyfile=key,
                                 password=password)
        cache = SoundCache(folder / "sounds")
        return client_id, SoundSync(cache, lambda: client_id, lambda: context,
                                    port=self.updates.port, log=self.logs.append,
                                    retry_seconds=0.05)

    def test_download_verify_store_and_report(self):
        info = self.sounds.set_custom("end", self.custom)
        self.open_with_sounds()
        client_id, sync = self.sync()
        manifest = self.sounds.manifest()
        self.assertEqual(sync.run_once("127.0.0.1", manifest), "downloaded")
        cached = sync.cache.file_for(info.sha256)
        self.assertEqual(cached.read_bytes(), self.custom.read_bytes())
        self.assertEqual(sync.cache.assignment(), manifest)
        self.assertEqual(sync.cache.file_for_role("end"), cached)
        self.assertEqual(sync.cache.file_for_role("start"), ds.default_path("start"))
        self.assertTrue(set(e["sha256"] for e in manifest.values())
                        <= self.distributor.have(client_id))
        coverage = self.distributor.coverage([(client_id, ROOM)])
        self.assertEqual((coverage["end"].ok, coverage["end"].total), (1, 1))
        # Δεύτερη φορά: τίποτα να κατέβει. Μετά «Προεπιλογή»: το δικό μας σβήνεται τοπικά.
        self.assertEqual(sync.run_once("127.0.0.1", manifest), "current")
        self.sounds.set_default("end")
        self.assertEqual(sync.run_once("127.0.0.1", self.sounds.manifest()), "current")
        self.assertFalse(cached.exists())

    def test_thread_retries_after_busy_and_unknown_client_is_refused(self):
        self.sounds.set_custom("start", self.custom)
        self.open_with_sounds(max_transfers=1)
        # Κρατάμε τη μοναδική θέση λήψης: ο Client παίρνει «busy» και ξαναδοκιμάζει.
        self.distributor._transfers.acquire()
        _, sync = self.sync()
        with mock.patch("director.sounds.random.randint", return_value=1):
            sync.start()
            self.addCleanup(sync.stop)
            sync.trigger("127.0.0.1", self.sounds.manifest())
            wait_until(lambda: sync.last_result == "busy")
            self.distributor._transfers.release()
            wait_until(lambda: sync.completed.is_set(), timeout=5)
        self.assertEqual(sync.last_result, "downloaded")
        _, stranger = self.sync("stranger", approve=False)
        with self.assertRaises((OSError, EOFError)):
            stranger.run_once("127.0.0.1", self.sounds.manifest())

    def test_cache_verify_removes_corrupted_files(self):
        self.open_with_sounds()
        _, sync = self.sync()
        digest = "b" * 64
        sync.cache.folder.mkdir(parents=True)
        sync.cache.path(digest).write_bytes(b"not it")
        sync.cache.verify()
        self.assertFalse(sync.cache.path(digest).exists())
        with self.assertRaises(ValueError):
            sync.cache.store(digest, b"other")


class SoundsBackupTests(unittest.TestCase):
    """Οι δικοί μας ήχοι μπαίνουν στο κρυπτογραφημένο backup και επανέρχονται."""

    def setUp(self):
        from tests.test_backup import BackupTests
        fixture = BackupTests("test_roundtrip_identity_registry_optional_files")
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        self.store = SoundStore(sounds_dir(fixture.old))
        custom = fixture.root / "λήξη.mp3"
        custom.write_bytes(ds.default_path("start").read_bytes() * 2)
        self.info = self.store.set_custom("end", custom)

    def test_custom_sound_round_trip_and_old_backup_resets_to_defaults(self):
        from director.backup import inspect
        from tests.test_backup import PASSWORD
        self.fixture.make()
        summary = inspect(self.fixture.backup, PASSWORD)["summary"]
        self.assertEqual(summary["sounds"], ["end"])
        # Στον νέο υπολογιστή υπάρχει ήδη άλλος δικός μας ήχος έναρξης: αντικαθίσταται.
        target = SoundStore(sounds_dir(self.fixture.new))
        other = self.fixture.root / "άλλο.mp3"
        other.write_bytes(ds.default_path("end").read_bytes() * 2)
        target.set_custom("start", other)
        self.fixture.transfer(replace_identity=True)
        restored = SoundStore(sounds_dir(self.fixture.new))
        self.assertTrue(restored.info("start").default)
        end = restored.info("end")
        self.assertFalse(end.default)
        self.assertEqual((end.sha256, end.name), (self.info.sha256, "λήξη.mp3"))
        self.assertEqual(end.path.read_bytes(), self.info.path.read_bytes())
        # Backup χωρίς δικούς μας ήχους: η επαναφορά τους επιστρέφει στους προκαθορισμένους.
        self.store.set_default("end")
        self.fixture.backup.unlink()
        self.fixture.make()
        self.fixture.transfer(accept_older=True)
        self.assertTrue(all(item.default for item in SoundStore(
            sounds_dir(self.fixture.new)).all()))

    def test_tampered_sound_section_is_rejected(self):
        from director.backup import _sounds_section, _valid_sounds
        section = _sounds_section(self.fixture.old)
        self.assertIsNotNone(section)
        self.assertTrue(_valid_sounds(section))
        name = self.info.path.name
        bad = {**section, "files": {name: section["files"][name][:-8] + "AAAAAAA="}}
        self.assertFalse(_valid_sounds(bad))
        self.assertFalse(_valid_sounds({**section, "files": {}}))


class BroadcasterSoundsTests(unittest.TestCase):
    def test_new_connection_gets_latest_list_first(self):
        from director.broadcast import AudioBroadcaster
        broadcaster = AudioBroadcaster()
        self.addCleanup(broadcaster.close)
        manifest = {role: ds.default_entry(role) for role in ds.ROLES}
        broadcaster.set_sounds(encode_sounds(manifest))
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)
        client_side = socket.create_connection(listener.getsockname())
        self.addCleanup(client_side.close)
        director_side, _ = listener.accept()
        client_id = str(uuid.uuid4())
        self.assertTrue(broadcaster.add_client(director_side, client_id, ROOM))
        client_side.settimeout(2)
        message = receive_message(client_side)
        self.assertIsInstance(message, ControlMessage)
        self.assertEqual(decode_sounds(message.payload), manifest)
        self.assertEqual(broadcaster.resend_sounds([client_id, "other"]), 1)
        self.assertEqual(receive_message(client_side).kind, MESSAGE_SOUNDS)
        broadcaster.clear_sounds()
        self.assertEqual(broadcaster.resend_sounds([client_id]), 0)


if __name__ == "__main__":
    unittest.main()
