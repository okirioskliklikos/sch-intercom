"""Σενάρια κομμάτι 7: προγραμματισμός (docs/scenarios.md §8)."""
from datetime import date, datetime, timedelta
from pathlib import Path
import json
import shutil
import tempfile
import unittest

from director.scenario_runner import RunnerError
from director.scenarios import ScenarioStore
from director.scheduler import ScenarioScheduler, events_between, runs_on

BELL = [{"type": "wait", "start": "run", "seconds": 5}]


class Clock:
    def __init__(self, start: datetime):
        self.t = start

    def __call__(self):
        return self.t

    def go(self, **delta):
        self.t += timedelta(**delta)


class FakeHistory:
    def __init__(self):
        self.skipped = []

    def scenario_skipped(self, name, rooms, reason):
        self.skipped.append((name, reason))


class FakeRunner:
    def __init__(self):
        self.active = False
        self.live_announcement = False
        self.serving = True
        self.started = []
        self.history = FakeHistory()

    def start(self, scenario_id, *, source="manual"):
        if not self.serving:
            raise RunnerError("Ο Manager δεν εξυπηρετεί αυτή τη στιγμή.")
        self.started.append((scenario_id, source))


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.store = ScenarioStore(self.dir / "scenarios")
        self.store.save_exceptions([{"id": "aaaa0001", "from": "24/12", "to": "07/01",
                                     "text": "Χριστούγεννα"}])
        self.bell = self.store.save_scenario({
            "name": "Κουδούνι", "mode": "scheduled", "steps": BELL,
            "schedule": {"days": [0, 1, 2, 3, 4], "times": ["09:00", "10:00"]}})
        # Τετάρτη 9/12/2026, 08:59:50
        self.clock = Clock(datetime(2026, 12, 9, 8, 59, 50))
        self.runner = FakeRunner()
        self.logs = []

    def scheduler(self):
        return ScenarioScheduler(self.store, self.runner, now=self.clock,
                                 log=self.logs.append, thread=False)

    def test_global_pause_cancels_waiting_and_does_not_catch_up_after_resume(self):
        scheduler = self.scheduler()
        self.runner.live_announcement = True
        self.clock.go(seconds=11)
        scheduler.poll()
        self.assertEqual(len(scheduler.waiting), 1)
        scheduler.automatic.toggle(self.clock)
        self.clock.go(seconds=1)
        scheduler.automatic.toggle(self.clock)
        self.runner.live_announcement = False
        scheduler.poll()
        self.assertEqual(scheduler.waiting, [])
        self.assertEqual(self.runner.started, [])
        self.clock.go(minutes=59, seconds=58)
        scheduler.poll()
        self.assertEqual(self.runner.started, [(self.bell["id"], "schedule")])

    def test_global_pause_leaves_manual_and_individual_pause_available(self):
        scheduler = self.scheduler()
        self.store.set_paused(self.bell["id"], "forever")
        scheduler.automatic.toggle(self.clock)
        self.runner.start(self.bell["id"])
        self.clock.go(seconds=11)
        scheduler.poll()
        scheduler.automatic.toggle(self.clock)
        self.clock.go(minutes=59, seconds=59)
        scheduler.poll()
        self.assertEqual(self.runner.started, [(self.bell["id"], "manual")])
        self.assertEqual(self.store.get(self.bell["id"])["schedule"]["paused"], "forever")

    def test_fires_once_on_time(self):
        scheduler = self.scheduler()
        scheduler.poll()
        self.assertEqual(self.runner.started, [])
        self.clock.go(seconds=11)
        scheduler.poll()
        self.assertEqual(self.runner.started, [(self.bell["id"], "schedule")])
        self.clock.go(seconds=1)
        scheduler.poll()
        self.assertEqual(len(self.runner.started), 1)
        saved = json.loads((self.dir / "scenarios" / "fired.json").read_text("utf-8"))
        self.assertEqual(saved["fired"], {f"{self.bell['id']}|2026-12-09|09:00": "run"})

    def test_restart_within_tolerance_runs_and_never_twice(self):
        self.clock.t = datetime(2026, 12, 9, 9, 0, 10)    # ξεκίνησε 10 s μετά
        self.scheduler().poll()
        self.assertEqual(len(self.runner.started), 1)
        again = self.scheduler()                          # νέα εκκίνηση στο ίδιο λεπτό
        again.poll()
        self.assertEqual(len(self.runner.started), 1)

    def test_start_later_than_tolerance_ignores_old_events(self):
        self.clock.t = datetime(2026, 12, 9, 9, 0, 20)
        self.scheduler().poll()
        self.assertEqual(self.runner.started, [])
        self.assertEqual(self.runner.history.skipped, [])

    def test_suspend_skips_and_logs(self):
        scheduler = self.scheduler()
        scheduler.poll()
        self.clock.go(minutes=5)                          # αναστολή 08:59:50 → 09:04:50
        scheduler.poll()
        self.assertEqual(self.runner.started, [])
        self.assertEqual(self.runner.history.skipped[0][0], "Κουδούνι")
        self.assertIn("15 s", self.runner.history.skipped[0][1])

    def test_clock_going_back_does_not_repeat(self):
        scheduler = self.scheduler()
        scheduler.poll()
        self.clock.go(seconds=11)
        scheduler.poll()
        self.clock.go(seconds=-30)
        scheduler.poll()
        self.clock.go(seconds=25)
        scheduler.poll()
        self.assertEqual(len(self.runner.started), 1)

    def test_busy_runner_skips(self):
        self.runner.active = True
        scheduler = self.scheduler()
        scheduler.poll()
        self.clock.go(seconds=11)
        scheduler.poll()
        self.assertEqual(self.runner.started, [])
        self.assertEqual(self.runner.history.skipped[0][1], "Έτρεχε ήδη άλλο σενάριο")

    def test_waits_for_announcement_then_runs(self):
        self.runner.live_announcement = True
        scheduler = self.scheduler()
        scheduler.poll()
        self.clock.go(seconds=11)
        scheduler.poll()
        self.clock.go(seconds=30)
        scheduler.poll()
        self.assertEqual(self.runner.started, [])
        self.runner.live_announcement = False
        self.clock.go(seconds=1)
        scheduler.poll()
        self.assertEqual(len(self.runner.started), 1)

    def test_announcement_longer_than_60s_skips(self):
        self.runner.live_announcement = True
        scheduler = self.scheduler()
        scheduler.poll()
        for _ in range(8):
            self.clock.go(seconds=10)
            scheduler.poll()
        self.assertEqual(self.runner.started, [])
        self.assertIn("60 s", self.runner.history.skipped[0][1])

    def _wait_for_announcement(self):
        """Το συμβάν των 09:00 μπαίνει στην ουρά αναμονής της ανακοίνωσης."""
        self.runner.live_announcement = True
        scheduler = self.scheduler()
        scheduler.poll()
        self.clock.go(seconds=11)
        scheduler.poll()
        self.assertEqual(len(scheduler.waiting), 1)
        return scheduler

    def test_paused_while_waiting_does_not_run(self):
        """Εύρημα review 10/12/2026: παύση όσο περίμενε την ανακοίνωση."""
        scheduler = self._wait_for_announcement()
        self.store.set_paused(self.bell["id"], "forever")
        self.runner.live_announcement = False
        self.clock.go(seconds=1)
        scheduler.poll()
        self.assertEqual(self.runner.started, [])
        self.assertEqual(scheduler.waiting, [])
        self.assertEqual(self.runner.history.skipped, [])
        self.assertEqual(scheduler.fired(f"{self.bell['id']}|2026-12-09|09:00"), "cancelled")
        self.clock.go(seconds=1)
        scheduler.poll()
        self.assertEqual(self.runner.started, [])

    def test_changed_or_deleted_while_waiting_does_not_run(self):
        scheduler = self._wait_for_announcement()
        changed = dict(self.store.get(self.bell["id"]))
        changed["schedule"] = dict(changed["schedule"], times=["10:00"])
        self.store.save_scenario(changed)
        self.runner.live_announcement = False
        self.clock.go(seconds=1)
        scheduler.poll()
        self.assertEqual(self.runner.started, [])

    def test_announcement_ending_after_60s_skips_not_runs(self):
        """Εύρημα review: η ανακοίνωση τελειώνει μεταξύ δύο ελέγχων, μετά τα 60 s."""
        scheduler = self._wait_for_announcement()     # 09:00:01
        self.clock.go(seconds=50)
        scheduler.poll()                                # 09:00:51, ακόμη ανακοίνωση
        self.runner.live_announcement = False
        self.clock.go(seconds=15)                       # 09:01:06 (π.χ. μετά από αναστολή)
        scheduler.poll()
        self.assertEqual(self.runner.started, [])
        self.assertIn("60 s", self.runner.history.skipped[0][1])

    def test_not_serving_is_not_a_skip(self):
        self.runner.serving = False
        scheduler = self.scheduler()
        scheduler.poll()
        self.clock.go(seconds=11)
        scheduler.poll()
        self.assertEqual(self.runner.history.skipped, [])
        self.assertTrue(any("δεν εκτελέστηκε" in line for line in self.logs))

    def test_days_valid_paused_and_exceptions(self):
        exceptions = {e["id"]: e for e in self.store.exceptions()}
        scenario = self.store.get(self.bell["id"])
        self.assertTrue(runs_on(scenario, date(2026, 12, 9), exceptions))
        self.assertFalse(runs_on(scenario, date(2026, 12, 12), exceptions))   # Σάββατο
        scenario["schedule"]["exceptions"] = ["aaaa0001"]
        self.assertFalse(runs_on(scenario, date(2026, 12, 28), exceptions))
        self.assertFalse(runs_on(scenario, date(2027, 1, 5), exceptions))    # αλλαγή χρονιάς
        self.assertTrue(runs_on(scenario, date(2027, 1, 8), exceptions))
        scenario["schedule"]["from"] = "11/01/2027"
        self.assertFalse(runs_on(scenario, date(2027, 1, 8), exceptions))
        scenario["schedule"]["from"] = None
        scenario["schedule"]["to"] = "10/12/2026"
        self.assertFalse(runs_on(scenario, date(2026, 12, 11), exceptions))
        scenario["schedule"]["to"] = None
        scenario["schedule"]["paused"] = "2026-12-10"
        self.assertFalse(runs_on(scenario, date(2026, 12, 10), exceptions))
        self.assertTrue(runs_on(scenario, date(2026, 12, 11), exceptions))
        scenario["schedule"]["paused"] = "forever"
        self.assertFalse(runs_on(scenario, date(2027, 6, 1), exceptions))

    def test_events_between_and_next_event(self):
        doc = self.store.doc()
        events = events_between(doc["scenarios"], doc["exceptions"],
                                datetime(2026, 12, 9, 8, 0), datetime(2026, 12, 10, 23, 0))
        self.assertEqual([e[0].strftime("%d %H:%M") for e in events],
                         ["09 09:00", "09 10:00", "10 09:00", "10 10:00"])
        self.clock.t = datetime(2026, 12, 11, 10, 30)                 # Παρασκευή
        self.assertEqual(self.scheduler().next_event(self.bell["id"]),
                         datetime(2026, 12, 14, 9, 0))                 # Δευτέρα

    def test_old_fired_entries_pruned(self):
        path = self.dir / "scenarios" / "fired.json"
        path.write_text(json.dumps({"fired": {"x|2026-11-01|09:00": "run"}}), "utf-8")
        scheduler = self.scheduler()
        scheduler.poll()
        self.clock.go(seconds=11)
        scheduler.poll()
        saved = json.loads(path.read_text("utf-8"))["fired"]
        self.assertNotIn("x|2026-11-01|09:00", saved)


if __name__ == "__main__":
    unittest.main()
