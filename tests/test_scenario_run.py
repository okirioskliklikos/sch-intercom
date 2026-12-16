"""Σενάρια κομμάτι 3: εκτέλεση (Manager runner, Client player, μίκτης) με ψεύτικο ρολόι."""
from pathlib import Path
import shutil
import tempfile
import time
import unittest

import numpy as np

from shared.scenario_player import ScenarioListener, ScenarioPlayer, visible_at
from director.scenario_runner import ScenarioRunner, RunnerError
from director.scenarios import ScenarioStore
from director.sounds import SoundStore
from shared import scenario as sc
from shared.audio import decode_scenario
from shared.default_sounds import default_path
from shared.mixer import Mixer, RATE
from tests.test_scenarios_model import earthquake_steps, png_bytes

ROOM = "C2627-Γ1"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class FakeBroadcaster:
    def __init__(self, online):
        self.online = online
        self.join_hooks = []
        self.join_queued_hooks = []
        self.frames = []

    def connect(self, client_id, room, *, accepted=True):
        """Όπως το AudioBroadcaster.add_client: join_hooks, και join_queued_hooks μόνο αν η
        σύνδεση γίνει δεκτή."""
        frames = [f for hook in self.join_hooks for f in hook(client_id, room)]
        if accepted:
            for hook in self.join_queued_hooks:
                hook(room, frames)
        return frames

    def clients_snapshot(self):
        return list(self.online)

    def send_to(self, client_ids, frame):
        message = decode_scenario(frame[20:])
        self.frames.append((list(client_ids), message))
        return len(client_ids)

    def ops(self):
        return [m["op"] for _, m in self.frames]


class FakeMixer:
    def __init__(self):
        self.calls = []
        self.voices = set()
        self.gain = 1.0

    def play(self, key, path, offset=0.0, **_):
        self.calls.append(("play", key, round(offset, 2)))
        self.voices.add(key)

    def stop_all(self, fade=0.15):
        self.calls.append(("stop_all",))
        self.voices.clear()

    def set_gain(self, gain, ramp=0.3):
        self.gain = gain

    @property
    def busy(self):
        return bool(self.voices)

    def playing(self):
        return list(self.voices)

    def close(self):
        pass


class Recorder(ScenarioListener):
    def __init__(self):
        self.events = []

    def started(self, run, name, phases):
        self.events.append(("started", name, phases))

    def phase(self, number, total, title):
        self.events.append(("phase", number, title))

    def show(self, key, step, path, *, instant=False):
        self.events.append(("show", key, instant))

    def hide(self, key, *, instant=False):
        self.events.append(("hide", key))

    def clear(self, area, *, instant=False):
        self.events.append(("clear", area, instant))

    def waiting(self):
        self.events.append(("waiting",))

    def finished(self, stopped):
        self.events.append(("finished", stopped))


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.store = ScenarioStore(self.dir / "scenarios", SoundStore(self.dir / "sounds"))
        audio, _, _ = self.store.add_file(default_path("alarm"), "audio", "σειρήνα.mp3")
        image_path = self.dir / "θρανίο.png"
        image_path.write_bytes(png_bytes())
        image, _, _ = self.store.add_file(image_path, "image")
        self.audio, self.image = audio, image
        self.quake = self.store.save_scenario({"name": "Άσκηση σεισμού",
                                               "steps": earthquake_steps(audio, audio, image)})
        self.clock = Clock()
        self.broadcaster = FakeBroadcaster([("c1", ROOM), ("c2", "C2627-Γ2")])
        self.runner = ScenarioRunner(self.store, clock=self.clock, thread=False,
                                     log=lambda s: None)
        self.runner.attach(self.broadcaster)


class RunnerTests(Base):
    def test_run_to_end(self):
        status = self.runner.start(self.quake["id"])
        self.assertEqual((status.phase, status.phases), (1, 5))
        ids, message = self.broadcaster.frames[0]
        self.assertEqual((ids, message["op"], message["seg"], message["at"]),
                         (["c1", "c2"], "run", 0, 0))
        with self.assertRaises(RunnerError):
            self.runner.start(self.quake["id"])
        timeline = self.runner.timeline()
        self.clock.now += 50
        self.assertEqual(self.runner.status().phase, 3)
        self.clock.now += timeline.duration
        self.runner.tick()
        self.assertFalse(self.runner.active)
        self.assertEqual(self.broadcaster.frames[-1][1], {"op": "stop", "run": message["run"],
                                                          "why": "done"})

    def test_rooms_only_targets(self):
        scenario = self.store.save_scenario(dict(self.quake, id=None, name="Γ1",
                                                 rooms=[ROOM]))
        self.runner.start(scenario["id"])
        self.assertEqual(self.broadcaster.frames[0][0], ["c1"])
        idle = self.broadcaster.join_hooks[0]("c3", "C2627-Γ2")
        self.assertEqual(decode_scenario(idle[0][20:]), {"op": "idle"})
        self.assertEqual(len(self.broadcaster.join_hooks[0]("c4", ROOM)), 1)

    def test_manual_continue_and_join_position(self):
        scenario = self.store.save_scenario({"name": "Δύο μέρη", "steps": [
            {"type": "audio", "start": "run", "file": self.audio},
            {"type": "manual", "start": "after"},
            {"type": "audio", "start": "after", "file": self.audio}]})
        self.runner.start(scenario["id"])
        self.clock.now += 5
        hook = self.broadcaster.join_hooks[0]
        frame = decode_scenario(hook("late", ROOM)[0][20:])
        self.assertEqual((frame["op"], frame["at"]), ("run", 5000))
        self.clock.now += 100
        self.runner.tick()
        self.assertTrue(self.runner.status().waiting)
        self.assertTrue(self.runner.continue_())
        self.assertEqual(self.broadcaster.frames[-1][1]["seg"], 1)
        self.assertEqual(self.runner.status().phase, 2)
        self.clock.now += 100
        self.runner.tick()
        self.assertFalse(self.runner.active)

    def test_stop_and_announcement_modes(self):
        self.runner.start(self.quake["id"])
        self.runner.announcement_started("duck")
        self.assertEqual(self.broadcaster.frames[-1][1]["gain"], 25)
        self.runner.announcement_ended()
        self.assertEqual(self.broadcaster.frames[-1][1]["gain"], 100)
        self.clock.now += 10
        self.runner.announcement_started("pause")
        self.assertEqual(self.broadcaster.frames[-1][1]["op"], "pause")
        self.clock.now += 30           # η ανακοίνωση κρατά 30 s· το σενάριο δεν προχωρά
        self.assertAlmostEqual(self.runner.status().position, 10)
        self.runner.announcement_ended()
        resumed = self.broadcaster.frames[-1][1]
        self.assertEqual((resumed["op"], resumed["at"]), ("run", 10000))
        self.runner.announcement_started("same")
        self.assertEqual(self.broadcaster.frames[-1][1]["op"], "run")   # τίποτα νέο
        self.assertTrue(self.runner.stop())
        self.assertEqual(self.broadcaster.frames[-1][1]["why"], "stopped")
        self.assertFalse(self.runner.stop())

    def test_only_step_end_is_empty(self):
        """Review PR 136: μόνο «Τέλος βήματος» = κενό σενάριο («Βήμα 0/0»), δεν εκτελείται."""
        empty = self.store.save_scenario({"name": "Μόνο τέλη",
                                          "steps": [{"type": "step_end"}, {"type": "step_end"}]})
        with self.assertRaisesRegex(RunnerError, "δεν έχει βήματα"):
            self.runner.start(empty["id"])
        self.assertIsNone(self.runner.status())

    def test_trailing_manual_needs_no_continue(self):
        """Review PR 136: «Αναμονή, Χειροκίνητη συνέχεια, Τέλος βήματος» στο τέλος: τέλος χωρίς
        «Συνέχεια» για το τίποτα."""
        tail = self.store.save_scenario({"name": "Ουρά", "steps": [
            {"type": "audio", "start": "run", "file": self.audio},
            {"type": "manual"}, {"type": "step_end"}]})
        self.runner.attach(self.broadcaster)
        self.runner.start(tail["id"])
        self.clock.now += 60
        self.runner.tick()
        self.assertIsNone(self.runner.status())

    def test_detach_stops(self):
        self.runner.start(self.quake["id"])
        self.runner.detach()
        self.assertFalse(self.runner.active)
        with self.assertRaises(RunnerError):
            self.runner.start(self.quake["id"])

    def test_history(self):
        from director.announcement_log import AnnouncementLog
        log = AnnouncementLog(self.dir / "log.jsonl")
        self.runner.history = log
        self.runner.start(self.quake["id"])
        self.runner.stop()
        entry = log.all()[-1]
        self.assertEqual((entry["kind"], entry["name"], entry["how"]),
                         ("scenario", "Άσκηση σεισμού", "stopped"))


class RecipientsTests(Base):
    """Ευρήματα review 10/12/2026: 0 αποδέκτες και αίθουσες όπου έφτασε η εντολή."""

    def setUp(self):
        super().setUp()
        from director.announcement_log import AnnouncementLog
        self.log = AnnouncementLog(self.dir / "log.jsonl")
        self.runner.history = self.log
        self.g1 = self.store.save_scenario(dict(self.quake, id=None, name="Γ1 και Γ3",
                                                rooms=[ROOM, "C2627-Γ3"]))

    def test_manual_and_quick_refuse_without_recipients(self):
        from director.scenario_runner import NO_RECIPIENTS
        self.broadcaster.online = []
        for source in ("manual", "quick"):
            with self.assertRaisesRegex(RunnerError, NO_RECIPIENTS):
                self.runner.start(self.quake["id"], source=source)
        self.assertFalse(self.runner.active)
        self.assertEqual(self.broadcaster.frames, [])
        self.assertEqual(self.log.all(), [])

    def test_scheduled_starts_without_recipients_and_late_join_counts(self):
        from director import announcement_log as al
        self.broadcaster.online = []
        self.runner.start(self.g1["id"], source="schedule")
        self.assertTrue(self.runner.active)
        self.clock.now += 5
        self.broadcaster.connect("late", ROOM)              # συνδέθηκε στη μέση
        self.runner.stop()
        entry = self.log.all()[-1]
        self.assertEqual(entry["reached"], [ROOM])
        row = al.scenario_row(entry)
        self.assertTrue(row["rooms"].endswith("Γ3"))
        self.assertIn(" · δεν έφτασε: ", row["rooms"])
        self.assertTrue(row["warn"])
        self.assertNotIn(al.UNREACHED, row["preview"])
        self.assertTrue(row["preview"].endswith("διακόπηκε · δεν έφτασε σε 1 αίθουσα"))

    def test_scheduled_reaching_nobody_is_not_completed(self):
        from director import announcement_log as al
        self.broadcaster.online = []
        self.runner.start(self.g1["id"], source="schedule")
        self.clock.now += self.runner.timeline().duration + 1
        self.runner.tick()
        entry = self.log.all()[-1]
        self.assertEqual((entry["how"], entry["reached"]), ("done", []))
        text = al.scenario_text(entry)
        self.assertIn(al.UNREACHED, text)
        self.assertNotIn("ολοκληρώθηκε", text)
        self.assertTrue(al.scenario_row(entry)["warn"])

    def test_reached_counts_only_actual_delivery(self):
        """Ο υπολογιστής αποσυνδέθηκε ανάμεσα στο στιγμιότυπο και στην αποστολή."""
        class Racing(FakeBroadcaster):
            def send_to_ids(self, client_ids, frame):
                self.frames.append((list(client_ids), decode_scenario(frame[20:])))
                return [(cid, room) for cid, room in self.online
                        if cid in client_ids and cid != "c2"]
        racing = Racing([("c1", ROOM), ("c2", "C2627-Γ3")])
        self.runner.detach()
        self.runner.attach(racing)
        self.runner.start(self.g1["id"])
        self.runner.stop()
        self.assertEqual(self.log.all()[-1]["reached"], [ROOM])

    def test_rejected_connection_is_not_reached(self):
        """Review PR 117: ο Manager απέρριψε τη σύνδεση (π.χ. όριο υπολογιστών) αφού
        ετοίμασε την εντολή· η αίθουσα δεν μετράει «έφτασε»."""
        self.broadcaster.online = []
        self.runner.start(self.g1["id"], source="schedule")
        frames = self.broadcaster.connect("late", ROOM, accepted=False)
        self.assertEqual(decode_scenario(frames[0][20:])["op"], "run")
        self.runner.stop()
        self.assertEqual(self.log.all()[-1]["reached"], [])

    def test_join_counts_for_the_run_in_its_own_frames(self):
        """Review PR 118: δύο συνδέσεις με ίδιο client_id συμπίπτουν με αλλαγή εκτέλεσης· η
        αποδοχή της πρώτης (μήνυμα της παλιάς εκτέλεσης) δεν πιστώνει τη νέα."""
        self.broadcaster.online = []
        self.runner.start(self.g1["id"], source="schedule")
        first = [f for hook in self.broadcaster.join_hooks for f in hook("late", ROOM)]
        self.runner.stop()
        self.runner.start(self.g1["id"], source="schedule")
        [f for hook in self.broadcaster.join_hooks for f in hook("late", ROOM)]  # 2η, απορρίπτεται
        for hook in self.broadcaster.join_queued_hooks:       # δεκτή η 1η σύνδεση
            hook(ROOM, first)
        self.runner.stop()
        self.assertEqual(self.log.all()[-1]["reached"], [])

    def test_real_broadcaster_full_does_not_count(self):
        import socket
        from director.broadcast import AudioBroadcaster
        broadcaster = AudioBroadcaster(max_clients=1, on_event=lambda _e: None)
        self.addCleanup(broadcaster.close)
        self.runner.detach()
        self.runner.attach(broadcaster)

        def connect(client_id, room):
            with socket.create_server(("127.0.0.1", 0)) as server:
                theirs = socket.create_connection(server.getsockname())
                ours, _ = server.accept()
            self.addCleanup(theirs.close)
            return broadcaster.add_client(ours, client_id, room, ("127.0.0.1", 40000))

        a = "11111111-1111-4111-8111-111111111111"
        b = "22222222-2222-4222-8222-222222222222"
        self.assertTrue(connect(a, "C2627-Γ2"))          # πιάνει τη μόνη θέση
        self.runner.start(self.g1["id"], source="schedule")
        self.assertFalse(connect(b, "C2627-Γ3"))         # απορρίπτεται: όριο
        self.runner.stop()
        self.assertEqual(self.log.all()[-1]["reached"], [])
        self.runner.start(self.g1["id"], source="schedule")
        broadcaster.disconnect_client(a)
        self.assertTrue(connect(b, "C2627-Γ3"))          # δεκτή: μετράει
        self.runner.stop()
        self.assertEqual(self.log.all()[-1]["reached"], ["C2627-Γ3"])

    def test_old_entries_without_reached_unchanged(self):
        from director import announcement_log as al
        entry = {"id": "x", "kind": "scenario", "start": 1.0, "end": 5.0, "name": "Π",
                 "rooms": [ROOM], "all": False, "source": "manual", "how": "done"}
        self.assertIn("ολοκληρώθηκε", al.scenario_text(entry))
        self.assertFalse(al.scenario_row(entry)["warn"])


class PlayerTests(Base):
    def setUp(self):
        super().setUp()
        from client.scenario_media import ScenarioCache
        from director.scenario_media import ScenarioDistributor
        dist = ScenarioDistributor(self.store)
        _catalog, rev, data = dist.catalog(ROOM)
        self.cache = ScenarioCache(self.dir / "client")
        self.cache.save_catalog(data, rev)
        self.cache.files_dir.mkdir(parents=True)
        for sha in (self.audio, self.image):
            source = self.store.file_path(sha)
            shutil.copy(source, self.cache.files_dir / source.name)
        self.mixer = FakeMixer()
        self.listener = Recorder()
        self.player = ScenarioPlayer(self.cache, self.mixer, listener=self.listener,
                                     clock=self.clock, thread=False, log=lambda s: None,
                                     end_sound=lambda: default_path("end"))

    def command(self):
        _ids, message = self.broadcaster.frames[-1]
        self.player.command(message)

    def test_plays_steps_in_order(self):
        self.runner.start(self.quake["id"])
        self.command()
        self.player.tick()
        self.assertEqual(self.listener.events[0], ("started", "Άσκηση σεισμού", 5))
        # ήχος έναρξης (από τους ήχους ανακοινώσεων: δεν υπάρχει εδώ → παραλείπεται)
        self.clock.now += 3.5
        self.player.tick()
        self.assertIn(("play", 2, 0.0), self.mixer.calls)
        self.assertIn(("show", 3, False), self.listener.events)
        self.assertIn(("show", 4, False), self.listener.events)
        self.assertIn(("phase", 2, "Έναρξη άσκησης σεισμού"), self.listener.events)
        self.mixer.voices.clear()
        self.clock.now += 200
        for _ in range(5):
            self.player.tick()
            self.mixer.voices.clear()       # οι ήχοι τελείωσαν (ο ψεύτικος μίκτης δεν παίζει)
        self.assertIn(("finished", False), self.listener.events)
        self.assertTrue(any(e[0] == "clear" for e in self.listener.events))

    def test_late_join_restores_state(self):
        self.runner.start(self.quake["id"])
        self.clock.now += 7        # ήχος έναρξης 3,2 s + 3,8 s από τη σειρήνα (6,7 s)
        frame = self.broadcaster.join_hooks[0]("late", ROOM)[0]
        self.player.command(decode_scenario(frame[20:]))
        self.assertIn(("play", 2, 3.8), [c[:3] for c in self.mixer.calls])
        shown = [e for e in self.listener.events if e[0] == "show"]
        self.assertEqual({e[1] for e in shown}, {3, 4})
        self.assertTrue(all(e[2] for e in shown))          # χωρίς animation

    def test_late_join_tick_race_never_restarts_audio(self):
        # Windows live test 9/12/2026: το νήμα του tick έτρεχε ανάμεσα στη νέα εκτέλεση και στο
        # _restore και ξεκινούσε τη σειρήνα από την αρχή (offset 0) αντί από τη μέση.
        self.runner.start(self.quake["id"])
        self.clock.now += 7
        frame = self.broadcaster.join_hooks[0]("late", ROOM)[0]
        original = self.player._restore

        def racing(run, position, fresh):
            self.player.tick()                       # το νήμα προλαβαίνει
            original(run, position, fresh)
        self.player._restore = racing
        self.player.command(decode_scenario(frame[20:]))
        plays = [c[:3] for c in self.mixer.calls if c[0] == "play"]
        self.assertEqual(plays, [("play", 2, 3.8)])

    def test_stop_plays_end_sound(self):
        self.runner.start(self.quake["id"])
        self.command()
        self.runner.stop()
        self.command()
        self.assertIn(("play", "__end__", 0.0), self.mixer.calls)
        self.assertIn(("finished", True), self.listener.events)
        self.assertFalse(self.player.active)

    def test_pause_and_resume(self):
        self.runner.start(self.quake["id"])
        self.command()
        self.clock.now += 6
        self.player.tick()
        self.runner.announcement_started("pause")
        self.command()
        self.assertEqual(self.mixer.calls[-1], ("stop_all",))
        self.clock.now += 30
        self.player.tick()
        self.runner.announcement_ended()
        self.command()
        self.assertIn(("play", 2, 2.8), self.mixer.calls)

    def test_old_version_without_segment_ends_locally(self):
        """Εύρημα review 10/12/2026: η νέα έκδοση έχει «Χειροκίνητη συνέχεια», ο Client έχει
        την παλιά (ένα τμήμα) και παίρνει συνέχεια στο 2ο τμήμα."""
        self.runner.start(self.quake["id"])
        self.command()
        run = self.broadcaster.frames[-1][1]["run"]
        self.assertTrue(self.player.active)
        newer = {"op": "run", "run": run, "sid": self.quake["id"], "srev": "f" * 64,
                 "seg": 1, "at": 0, "name": "Άσκηση σεισμού"}
        self.player.command(newer)
        self.assertFalse(self.player.active)
        self.assertIn(("finished", False), self.listener.events)
        self.assertNotIn(("play", "__end__", 0.0), self.mixer.calls)

    def test_idle_on_join_ends_waiting_run(self):
        """Περίμενε «Συνέχεια», η λήξη χάθηκε όσο ήταν αποσυνδεδεμένος· στη νέα σύνδεση ο
        Manager δεν τρέχει σενάριο → ``idle`` → τέλος εδώ."""
        self.runner.start(self.quake["id"])
        self.command()
        self.assertTrue(self.player.active)
        self.runner.stop()               # η εντολή «stop» δεν φτάνει (αποσυνδεδεμένος)
        frames = self.broadcaster.join_hooks[0]("c1", ROOM)
        self.player.command(decode_scenario(frames[0][20:]))
        self.assertFalse(self.player.active)
        self.assertIn(("finished", False), self.listener.events)
        self.player.command({"op": "idle"})          # χωρίς εκτέλεση: τίποτα
        self.assertEqual(self.listener.events.count(("finished", False)), 1)

    def test_visible_at_clear_and_replace(self):
        timeline = sc.timeline(self.cache.scenario(self.quake["id"])["steps"],
                               [s["dur"] for s in self.cache.scenario(self.quake["id"])["steps"]])
        self.assertEqual({r.index for r in visible_at(timeline, 0, 50)}, {3, 4})
        self.assertEqual({r.index for r in visible_at(timeline, 0, 72)}, set())
        self.assertEqual({r.index for r in visible_at(timeline, 0, 200)}, {12})


class MixerTests(unittest.TestCase):
    class Out:
        def __init__(self, callback):
            self.callback = callback

        def start(self):
            pass

        def stop(self):
            pass

        def close(self):
            pass

    def test_mix_two_and_gain(self):
        mixer = Mixer(output=self.Out)
        self.addCleanup(mixer.close)
        mixer.play("a", default_path("start"))
        mixer.play("b", default_path("end"), 0.4)
        time.sleep(0.3)
        frames = 0
        while mixer.busy and frames < RATE * 20:
            mixer.mix(2048)
            frames += 2048
            time.sleep(0.0005)
        self.assertLess(frames, RATE * 10)
        mixer.play("c", default_path("alarm"))
        mixer.mix(RATE // 2)                        # η σειρήνα αρχίζει με λίγη σιωπή
        time.sleep(0.1)
        loud = np.abs(np.frombuffer(mixer.mix(4800), dtype=np.int16)).max()
        mixer.set_gain(0.25, 0.0)
        mixer.mix(48)
        quiet = np.abs(np.frombuffer(mixer.mix(4800), dtype=np.int16)).max()
        self.assertLess(quiet, loud * 0.5 + 1)
        mixer.pause(0.01)
        mixer.mix(4800)
        self.assertEqual(np.abs(np.frombuffer(mixer.mix(480), dtype=np.int16)).max(), 0)


if __name__ == "__main__":
    unittest.main()
