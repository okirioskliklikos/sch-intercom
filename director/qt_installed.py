"""Προσαρμογή εγκατεστημένου Manager: αιτήματα setup και ειδοποίηση δικτύου."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import time
from pathlib import Path
from PySide6.QtCore import QTimer
from client.install_paths import atomic_write_json
from shared import windows_network


class InstalledControl:
    def __init__(self, runtime):
        self.runtime = runtime
        self.window = runtime.window
        self.data = Path(runtime.args.registry_file).parent
        self.last = None
        self.session = getattr(runtime.args, 'control_session', None)
        self.timer = QTimer(self.window)
        self.timer.timeout.connect(self.poll)
        self.timer.start(250)

    def poll(self):
        try:
            value = json.loads((self.data / 'manager-control.json').read_text(encoding='utf-8'))
            token = value['token']
            if token == self.last or not isinstance(token, str): return
            if value.get('pid') != os.getpid() or value.get('session') != self.session: return
            if float(value['created']) > time.time() + 2 or time.time() - float(value['created']) > 30: return
            action = value['action']
        except (OSError, ValueError, KeyError, TypeError): return
        self.last = token
        w = self.window
        if action == 'show':
            w.showNormal(); w.raise_(); w.activateWindow()
        elif action == 'stop':
            busy = w._announcement_busy() or (self.runtime.runner is not None and self.runtime.runner.active)
            atomic_write_json(self.data / 'manager-control-result.json',
                              {'token': token, 'state': 'busy' if busy else 'stopping'})
            if not busy:
                self.timer.stop()
                self.runtime.quit_app()


class NetworkNotice:
    def __init__(self, bar, button):
        self.bar, self.button = bar, button
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='manager-network')
        self.future = self.pool.submit(windows_network.query)
        self.fixing = False
        self.timer = QTimer(bar)
        self.timer.timeout.connect(self.poll)
        self.timer.start(200)
        button.clicked.connect(self.fix)

    def fix(self):
        if self.future is not None: return
        self.button.setEnabled(False)
        self.fixing = True
        self.future = self.pool.submit(windows_network.make_private)

    def poll(self):
        if self.future is None or not self.future.done(): return
        future, self.future = self.future, None
        try: result = future.result()
        except (OSError, ValueError, RuntimeError):
            result = None
        if self.fixing:
            self.fixing = False
            self.button.setEnabled(True)
            self.future = self.pool.submit(windows_network.query)
        elif isinstance(result, dict):
            self.bar.setVisible(bool(result.get('public')))

    def close(self):
        self.timer.stop()
        self.pool.shutdown(wait=False, cancel_futures=True)
