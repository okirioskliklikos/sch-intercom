"""Κανονικό κλείσιμο του Client κατά αίτημα του supervisor (εικονίδια-φαντάσματα, VM 29/11/2026)."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from client import stop_request
from client.install_paths import Layout
from client.supervisor import Supervisor

ROOT = Path(__file__).resolve().parents[1]

# Client δοκιμής: περιμένει το αίτημα όπως ο πραγματικός (watch) και βγαίνει με 0.
# Η έξοδος του Client τη διαβάζει ο supervisor (log), οπότε τα σημάδια γράφονται σε αρχεία.
OBEYS = ("import threading, sys, pathlib\n"
         "from client.stop_request import watch\n"
         "marks = pathlib.Path(sys.argv[1])\n"
         "done = threading.Event()\n"
         "watch(done.set, threading.Event())\n"
         "(marks / 'ready').touch()\n"
         "if done.wait(30):\n"
         "    (marks / 'closed').touch()\n"
         "sys.exit(0)\n")
IGNORES = ("import time, sys, pathlib\n"
           "(pathlib.Path(sys.argv[1]) / 'ready').touch()\n"
           "time.sleep(30)\n")


class StopRequestFileTests(unittest.TestCase):
    def test_request_only_for_matching_pid(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / stop_request.STOP_FILE
            self.assertFalse(stop_request.requested(path))
            self.assertTrue(stop_request.request(path, 4242))
            self.assertTrue(stop_request.requested(path, 4242))
            self.assertFalse(stop_request.requested(path))           # άλλο PID (αυτή η διεργασία)
            stop_request.clear(path)
            self.assertFalse(path.exists())
            path.write_text("{broken", encoding="utf-8")
            self.assertFalse(stop_request.requested(path, 4242))

    def test_watch_calls_stop_once(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / stop_request.STOP_FILE
            calls, done = [], threading.Event()
            thread = stop_request.watch(lambda: calls.append(1), done, path=path, poll=0.02)
            time.sleep(0.1)
            self.assertEqual(calls, [])
            stop_request.request(path, os.getpid())
            thread.join(2)
            self.assertEqual(calls, [1])
            done.set()

    def test_without_supervisor_no_watcher(self):
        env = os.environ.pop(stop_request.STOP_ENV, None)
        try:
            self.assertIsNone(stop_request.watch(lambda: None, threading.Event()))
        finally:
            if env is not None:
                os.environ[stop_request.STOP_ENV] = env


class SupervisorGracefulStopTests(unittest.TestCase):
    def run_child(self, code: str, graceful: float):
        with tempfile.TemporaryDirectory() as folder:
            layout = Layout(Path(folder) / "home", Path(folder) / "data")
            layout.logs.mkdir(parents=True)
            spawned = []

            def spawn(command, env, cwd):
                env = dict(env, PYTHONPATH=str(ROOT))
                child = subprocess.Popen([sys.executable, "-c", code, folder], env=env,
                                         cwd=str(ROOT))
                spawned.append((env, child))
                return child

            supervisor = Supervisor(layout, spawn=spawn, graceful_seconds=graceful)
            try:
                supervisor._start_child()
                env, child = spawned[0]
                deadline = time.monotonic() + 15
                while not (Path(folder) / "ready").exists() and time.monotonic() < deadline:
                    time.sleep(0.02)
                self.assertTrue((Path(folder) / "ready").exists())
                self.assertEqual(env[stop_request.STOP_ENV],
                                 str(layout.home / stop_request.STOP_FILE))
                started = time.monotonic()
                supervisor._stop_child()
                elapsed = time.monotonic() - started
                output = (Path(folder) / "closed").exists()
                left = (layout.home / stop_request.STOP_FILE).exists()
            finally:
                supervisor.close()
            return child.returncode, elapsed, output, left

    def test_client_that_obeys_closes_cleanly(self):
        code, elapsed, output, left = self.run_child(OBEYS, 3.0)
        self.assertEqual(code, 0)
        self.assertTrue(output)
        self.assertLess(elapsed, 2.5)
        self.assertFalse(left)

    def test_client_that_ignores_is_terminated_after_grace(self):
        code, elapsed, _, left = self.run_child(IGNORES, 0.5)
        self.assertNotEqual(code, 0)
        self.assertGreaterEqual(elapsed, 0.45)
        self.assertLess(elapsed, 4.0)
        self.assertFalse(left)


if __name__ == "__main__":
    unittest.main()
