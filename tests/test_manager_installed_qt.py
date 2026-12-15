from pathlib import Path
from types import SimpleNamespace
import os
import tempfile
import time
import unittest
from unittest import mock
from PySide6.QtWidgets import QApplication, QWidget
from director.qt_installed import InstalledControl
from client.install_paths import atomic_write_json


class ControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.data=Path(self.temp.name);self.window=QWidget();self.addCleanup(self.window.close)
        self.window._announcement_busy=lambda:False
        self.quit=mock.Mock()
        self.runtime=SimpleNamespace(window=self.window,runner=None,quit_app=self.quit,
            args=SimpleNamespace(registry_file=self.data/'clients-registry.json'))
        self.control=InstalledControl(self.runtime);self.addCleanup(self.control.timer.stop)
    def send(self,action):
        atomic_write_json(self.data/'manager-control.json',dict(action=action,token='test',created=time.time(),pid=os.getpid(),session=self.control.session))
        self.control.poll()
    def test_idle_stops(self):self.send('stop');self.quit.assert_called_once()
    def test_live_refuses_stop(self):
        self.window._announcement_busy=lambda:True
        self.send('stop');self.quit.assert_not_called()
    def test_scenario_refuses_stop(self):
        self.runtime.runner=SimpleNamespace(active=True)
        self.send('stop');self.quit.assert_not_called()
    def test_show_raises_existing_window(self):
        self.send('show');self.assertTrue(self.window.isVisible())
    def test_stale_request_does_not_close_new_runtime(self):
        atomic_write_json(self.data/'manager-control.json',dict(action='stop',token='test',created=1))
        self.control.poll();self.quit.assert_not_called()

    def test_request_for_another_session_is_ignored(self):
        atomic_write_json(self.data/'manager-control.json',dict(action='stop',token='test',
            created=time.time(),pid=os.getpid(),session='previous'))
        self.control.poll();self.quit.assert_not_called()
