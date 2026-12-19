"""Οδηγός Qt της δοκιμής loopback. Δεν φορτώνεται στην κανονική εφαρμογή."""
import json
from pathlib import Path
import runpy
import sys

from shared.ui.offscreen import use_offscreen


def main():
    use_offscreen()
    # Χωρίς συσκευή ήχου. Η σύνδεση και το heartbeat παραμένουν πραγματικά.
    from unittest.mock import MagicMock
    audio = MagicMock()
    audio.query_devices.return_value = {"name": "Loopback"}
    output = audio.RawOutputStream.return_value.__enter__.return_value
    output.latency, output.device = 0.01, 0
    sys.modules["sounddevice"] = audio
    from PySide6.QtCore import QTimer, Qt, QEvent
    from PySide6.QtWidgets import QApplication, QPushButton
    from client import qt_client

    root = Path(sys.argv.pop(1))
    original = qt_client.ClientTray

    class TestTray(original):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.background_show = False
            self.window.installEventFilter(self)
            self.probe = QTimer(self.window)
            self.probe.timeout.connect(self.check)
            self.probe.start(100)

        def eventFilter(self, obj, event):
            if obj is self.window and event.type() == QEvent.Type.Show:
                self.background_show = obj.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            return super().eventFilter(obj, event)

        def check(self):
            window = self.window
            panel = window.account_panel
            state = self.account.snapshot()
            command = root / "action"
            if command.exists():
                action = command.read_text()
                command.unlink()
                if action == "login":
                    window.show_tab("Μηνύματα")
                    panel.user.setText("demo")
                    panel.password.setText("Test-789")
                    panel.password.returnPressed.emit()
                    window.hide()
                elif action == "stay":
                    for button in panel.findChildren(QPushButton):
                        if button.isVisible() and button.text() == "Παραμονή":
                            button.click()
                            break
                elif action == "quit":
                    QApplication.quit()
                    return
            data = dict(tab=not window.tab_buttons["Μηνύματα"].isHidden(),
                        inside=bool(state["me"]), connected=state["connected"],
                        ask=bool(state["ask"]) and window.isVisible() and self.background_show,
                        stay=bool(state["notice"] and state["notice"][0] == "stay"),
                        pending=state["pending"])
            try:
                (root / "probe.tmp").write_text(json.dumps(data))
                (root / "probe.tmp").replace(root / "probe")
            except OSError:
                pass

    qt_client.ClientTray = TestTray
    runpy.run_module("client.main", run_name="__main__")


if __name__ == "__main__":
    main()
