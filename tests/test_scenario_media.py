"""Σενάρια κομμάτι 2: διανομή καταλόγων και αρχείων στους Clients (χωρίς TLS, socketpair)."""
from pathlib import Path
import shutil
import socket
import tempfile
import threading
import unittest

from client.scenario_media import ScenarioCache, ScenarioSync
from director.broadcast import _FrameQueue
from director.scenario_media import ScenarioDistributor
from director.scenarios import ScenarioStore
from director.sounds import SoundStore
from shared.audio import (MESSAGE_PCM, MESSAGE_SCENARIO, MESSAGE_SCENARIOS, decode_scenario,
                          decode_scenarios, encode_control, encode_frame, encode_scenario,
                          encode_scenarios, MESSAGE_KEEPALIVE, BLOCK_BYTES)
from shared.default_sounds import default_path
from tests.test_scenarios_model import png_bytes

ROOM = "C2627-Γ1"


class FakeBroadcaster:
    def __init__(self, online):
        self.online = online
        self.join_hooks = []
        self.sent = []

    def clients_snapshot(self):
        return list(self.online)

    def send_to(self, client_ids, frame):
        self.sent.append((list(client_ids), frame))
        return len(client_ids)


class DistributionTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.sounds = SoundStore(self.dir / "m" / "sounds")
        self.store = ScenarioStore(self.dir / "m" / "scenarios", self.sounds)
        audio, _, _ = self.store.add_file(default_path("alarm"), "audio", "σειρήνα.mp3")
        image_path = self.dir / "big.png"
        image_path.write_bytes(png_bytes((900, 600)))
        image, _, _ = self.store.add_file(image_path, "image")
        self.scenario = self.store.save_scenario({"name": "Άσκηση", "steps": [
            {"type": "chime_start", "start": "run"},
            {"type": "audio", "start": "after", "file": audio, "title": "Σειρήνα"},
            {"type": "image", "start": "with", "file": image}]})
        self.files = {audio, image}
        self.dist = ScenarioDistributor(self.store, room_of=lambda cid: ROOM)
        self.cache = ScenarioCache(self.dir / "c" / "scenarios")

    def sync(self, cache=None):
        cache = cache or self.cache
        server_side, client_side = socket.socketpair()
        stop = threading.Event()
        def serve():
            from shared.update_protocol import parse_scenarios, read_message
            try:
                hello = parse_scenarios(read_message(server_side))
            except (EOFError, OSError):
                return          # «current»: ο Client δεν χρειάστηκε σύνδεση
            self.dist.serve(server_side, hello["client_id"], stop)
        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        sync = ScenarioSync(cache, lambda: "client-1", lambda: None, log=lambda s: None)
        sync._connect = lambda host: client_side
        _, rev, _ = self.dist.catalog(ROOM)
        try:
            return sync.run_once("127.0.0.1", rev)
        finally:
            stop.set()
            client_side.close()
            thread.join(timeout=2)
            server_side.close()

    def test_full_sync_and_report(self):
        self.assertEqual(self.sync(), "downloaded")
        catalog = self.cache.catalog()
        self.assertEqual([s["name"] for s in catalog["scenarios"]], ["Άσκηση"])
        self.assertEqual(self.cache.have(), self.files)
        rev, have = self.dist.report("client-1")
        self.assertEqual(rev, self.dist.catalog(ROOM)[1])
        self.assertEqual(set(have), self.files)
        self.assertEqual(self.dist.missing_rooms(self.scenario, [("client-1", ROOM)]), [])
        self.assertEqual(self.sync(), "current")
        # Ο ήχος έναρξης λύνεται από τους ήχους ανακοινώσεων, δεν κατεβαίνει εδώ.
        chime = catalog["scenarios"][0]["steps"][0]["file"]
        self.assertEqual(catalog["files"][chime]["kind"], "sound")

    def test_manager_restart_gets_report_again(self):
        """Εύρημα review 10/12/2026: Client με πλήρη τοπικά αρχεία ξαναναφέρει σε νέο Manager
        (αλλιώς «Λείπουν αρχεία» για πάντα)."""
        self.assertEqual(self.sync(), "downloaded")
        self.dist = ScenarioDistributor(self.store, room_of=lambda cid: ROOM)   # επανεκκίνηση
        self.assertIsNone(self.dist.report("client-1"))
        self.assertEqual(self.sync(), "current")
        rev, have = self.dist.report("client-1")
        self.assertEqual(rev, self.dist.catalog(ROOM)[1])
        self.assertEqual(set(have), self.files)
        self.assertEqual(self.dist.missing_rooms(self.scenario, [("client-1", ROOM)]), [])

    def test_missing_rooms_only_when_no_pc_has_files(self):
        online = [("a", ROOM), ("b", ROOM), ("c", "C2627-Γ2")]
        self.assertEqual(self.dist.missing_rooms(self.scenario, online), [ROOM, "C2627-Γ2"])
        self.dist.record("a", self.dist.catalog(ROOM)[1], self.files)
        self.assertEqual(self.dist.missing_rooms(self.scenario, online), ["C2627-Γ2"])

    def test_report_for_older_catalog_is_not_ready(self):
        """Review PR 117: άλλαξε μόνο ένα βήμα (ίδια αρχεία)· η αναφορά του Client είναι
        για τον προηγούμενο κατάλογο → «λείπουν» ώσπου να ξαναναφέρει."""
        online = [("a", ROOM)]
        self.dist.record("a", self.dist.catalog(ROOM)[1], self.files)
        self.assertEqual(self.dist.missing_rooms(self.scenario, online), [])
        steps = [dict(step) for step in self.scenario["steps"]]
        steps[1]["title"] = "Σειρήνα (νέος τίτλος)"
        self.scenario = self.store.save_scenario(dict(self.scenario, steps=steps))
        self.assertEqual(self.dist.missing_rooms(self.scenario, online), [ROOM])
        self.dist.record("a", self.dist.catalog(ROOM)[1], self.files)
        self.assertEqual(self.dist.missing_rooms(self.scenario, online), [])

    def test_change_removes_unused_files(self):
        self.sync()
        self.store.delete(self.scenario["id"])
        self.assertEqual(self.sync(), "downloaded")
        self.assertEqual(self.cache.have(), set())
        self.assertEqual(self.cache.catalog()["scenarios"], [])

    def test_poll_pushes_rev_and_join_hook(self):
        broadcaster = FakeBroadcaster([("c1", ROOM)])
        self.dist.attach(broadcaster)
        self.assertEqual(len(broadcaster.sent), 1)
        ids, frame = broadcaster.sent[0]
        self.assertEqual(ids, ["c1"])
        self.assertEqual(decode_scenarios(frame[20:]), self.dist.catalog(ROOM)[1])
        self.dist.poll()
        self.assertEqual(len(broadcaster.sent), 1)          # ίδιο rev: τίποτα νέο
        frames = broadcaster.join_hooks[0]("c2", ROOM)
        self.assertEqual(frames[0][3], MESSAGE_SCENARIOS)
        self.store.save_scenario(dict(self.scenario, name="Νέο όνομα"))
        self.dist.poll()
        self.assertEqual(len(broadcaster.sent), 2)
        self.dist.detach()
        self.assertEqual(broadcaster.join_hooks, [])

    def test_bad_hash_rejected(self):
        self.sync()
        path = next(self.cache.files_dir.iterdir())
        path.write_bytes(b"broken")
        fresh = ScenarioCache(self.cache.folder)
        fresh.verify()
        self.assertNotIn(path.name.split(".")[0], fresh.have())


class ControlQueueTests(unittest.TestCase):
    def test_pcm_dropped_but_never_control(self):
        queue = _FrameQueue(3)
        pcm = [encode_frame(bytes(BLOCK_BYTES), n, n) for n in range(10)]
        control = encode_scenario(op="stop", run="r1", why="stopped")
        queue.put(pcm[0])
        queue.put(control)
        for frame in pcm[1:]:
            queue.put(frame)
        items = queue.queue
        self.assertIn(control, items)
        self.assertEqual(sum(1 for f in items if f[3] == MESSAGE_PCM), 3)
        self.assertEqual(items[-3:], pcm[7:])
        self.assertEqual(queue.get(0.1), control)

    def test_messages_roundtrip(self):
        frame = encode_scenario(op="run", run="r1", sid="0" * 16, srev="a" * 64, seg=1, at=500)
        self.assertEqual(frame[3], MESSAGE_SCENARIO)
        self.assertEqual(decode_scenario(frame[20:])["seg"], 1)
        with self.assertRaises(ValueError):
            encode_scenario(op="duck", run="r1", gain=150)
        with self.assertRaises(ValueError):
            decode_scenarios(b'{"rev":"x"}')
        self.assertEqual(encode_scenarios("b" * 64)[3], MESSAGE_SCENARIOS)
        self.assertEqual(encode_control(MESSAGE_KEEPALIVE)[3], MESSAGE_KEEPALIVE)


if __name__ == "__main__":
    unittest.main()
