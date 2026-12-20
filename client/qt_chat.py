"""Καρτέλα Συζητήσεων του Client."""

import ctypes
import sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QStackedWidget
from shared.chat import FULL
from shared.ui.chat import ChatPanel, CENTER, label, t, icons


def outputs():
    if sys.platform != "win32":
        return len(QApplication.screens())
    # QDC_ONLY_ACTIVE_PATHS μετρά και τα δύο targets του «Διπλότυπο».
    api = ctypes.windll.user32
    paths, modes = ctypes.c_uint(), ctypes.c_uint()
    ref = ctypes.byref
    if api.GetDisplayConfigBufferSizes(2, ref(paths), ref(modes)):
        return 0
    p = ctypes.create_string_buffer(128 * paths.value)
    m = ctypes.create_string_buffer(128 * modes.value)
    if api.QueryDisplayConfig(2, ref(paths), p, ref(modes), m, None):
        return 0
    return paths.value


class ClientChats(QStackedWidget):
    def __init__(self, state):
        super().__init__()
        self.state = state
        self.outputs = outputs
        self.protected = True
        from shared.ui.chat import card

        self.warning, box = card()
        box.addSpacing(42)
        box.setSpacing(3)
        symbol = label("")
        symbol.setPixmap(icons.pixmap("displays", t.PENDING_TEXT, 32))
        box.addWidget(symbol, 0, CENTER)
        for text in (
            "Η οθόνη ίσως προβάλλεται",
            "",
            "Πατήστε Win+P → «Μόνο οθόνη υπολογιστή» ή",
            "απενεργοποιήστε τον προβολέα.",
            "",
            "Τα μηνύματα θα εμφανιστούν μόλις μείνει μία οθόνη.",
        ):
            if not text:
                box.addSpacing(13)
                continue
            title = text.startswith("Η ")
            box.addWidget(label(text, t.TEXT if title else t.TEXT_MUTED, bold=title), 0, CENTER)
        box.addStretch()
        self.addWidget(self.warning)
        self.panel = ClientPanel(state)
        self.addWidget(self.panel)
        app = QApplication.instance()
        app.screenAdded.connect(self.refresh)
        app.screenRemoved.connect(self.refresh)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(500)
        self.refresh()

    def showEvent(self, event):
        self.refresh()
        super().showEvent(event)

    def refresh(self):
        self.protected = self.outputs() != 1
        self.setCurrentIndex(0 if self.protected else 1)
        if not self.protected:
            self.panel.refresh()


class ClientPanel(ChatPanel):
    def __init__(self, state):
        self.state = state
        self.seen = None
        super().__init__()
        self.drafts = state.drafts

    def select(self, key):
        super().select(key)
        self.seen = None
        if key:
            self.state.request("open", key)
            self.refresh()

    def submit(self):
        if self.send.isEnabled() and self.state.request(
            "send", self.key, text=self.edit.toPlainText().strip()
        ):
            self.edit.setReadOnly(True)
            self.send.setEnabled(False)

    def top(self, value):
        page = self.state.pages.get(self.key)
        if not value and not self.loading and page and self.state.more.get(self.key):
            self.loading = self.state.request("more", self.key, before=page[0]["id"])

    def refresh(self):
        s = self.state
        with s.account.lock:
            self.me = s.me
            if self.rows is not s.rows:
                self.rows = s.rows
                self.render_list()
            if self.key == "direct":
                real = next((r["id"] for r in self.rows if r["kind"] == "direct"), None)
                if real and real != "direct":
                    self.select(real)
                    return
            row = next((r for r in self.rows if r["id"] == self.key), None)
            if not row:
                if self.key:
                    self.select(None)
                return
            if self.key in s.reload:
                s.reload.discard(self.key)
                s.request("open", self.key)
            page = s.pages.get(self.key, [])
            if self.signature != s.revision:
                self.signature = s.revision
                detail = (
                    f"{row['members']} μέλη · {row['summary']}"
                    if row["kind"] == "group"
                    else "Ο διευθυντής βλέπει τα μηνύματα στον Manager"
                )
                self.display(
                    row,
                    page,
                    s.read.get(self.key, {}),
                    s.names.get(self.key, {}),
                    detail,
                    s.times.get(self.key),
                    older=self.loading,
                )
                if self.edit.isReadOnly() and ("send", self.key) not in s.pending.values():
                    self.edit.setReadOnly(False)
                    if not s.error:
                        self.edit.clear()
                    self.typing()
                self.error.setVisible(bool(s.error))
                self.error.setText(FULL if s.error == "full" else "Δοκιμάστε ξανά σε λίγο.")
            if (
                page
                and self.isVisible()
                and not self.window().isMinimized()
                and self.seen != page[-1]["id"]
            ):
                if s.request("seen", self.key, upto=page[-1]["id"]):
                    self.seen = page[-1]["id"]
