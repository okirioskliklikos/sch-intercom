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
            self.notified = False
            if root.name in ("demo","demo2"):
                self.tray.showMessage = self.observe_message
            self.start_probe()

        def observe_message(self, title, text, *args):
            self.notified = title=="School Intercom" and text=="Νέο μήνυμα" and not self.window.isVisible()

        def start_probe(self):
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
                if action == "chat-login":
                    window.hide()
                    self.account.request("login",user=root.name,**{"pass":"Test-789"})
                elif action in ("reply","group"):
                    kind = "direct" if action=="reply" else "group"
                    key = next(c["id"] for c in self.account.chat.rows if c["kind"]==kind)
                    panel.refresh()
                    window.show_tab("Μηνύματα")
                    panel.chat.outputs = lambda:1
                    panel.chat.refresh()
                    window.show()
                    panel.chat.panel.select(key)
                    panel.chat.panel.edit.setPlainText("ReplySample")
                    panel.chat.panel.send.click()
                elif action == "grab":
                    window.grab().save(str(root.parent/(root.name+"-chat.png")))
                elif action == "logout":
                    self.account.request("logout")
                elif action in ("projector","single"):
                    panel.chat.outputs = lambda: 2 if action=="projector" else 1
                    window.show_tab("Μηνύματα")
                    window.show()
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
                chat = self.account.chat
                data.update(ready=chat.ready,groups=sum(r["kind"]=="group" for r in chat.rows),
                    notified=self.notified,grabbed=(root.parent/(root.name+"-chat.png")).exists(),empty=not chat.rows and not chat.pages and not chat.drafts,
                    replied=any((r["last"] or {}).get("text")=="ReplySample" for r in chat.rows),
                    seen=any("manager" in v for v in chat.read.values()),
                    protected=bool(getattr(getattr(panel,"chat",None),"protected",False)))
                (root / "probe.tmp").write_text(json.dumps(data))
                (root / "probe.tmp").replace(root / "probe")
            except OSError:
                pass

    qt_client.ClientTray = TestTray
    runpy.run_module("client.main", run_name="__main__")


if __name__ == "__main__":
    main()
