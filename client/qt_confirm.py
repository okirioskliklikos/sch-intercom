"""Παράθυρο «Επιβεβαίωση ακρόασης» του Client (mockup ``epivevaiosi/v7`` #c-ask/#c-thanks).

Αποφάσεις χρήστη 10/12/2026: τίτλος «Επιβεβαίωση ακρόασης», ερώτηση «Παρακαλώ, ακούσατε την
τελευταία ανακοίνωση;», μόνο κουμπί «Ναι», κάτω αριστερά «Κλείνει σε 1:24». Αν είναι ακόμη
ανοιχτό το παράθυρο ανακοίνωσης με κείμενο, αυτό βγαίνει **από πάνω** του (πάντα στην κορυφή).
Μετά το «Ναι»: «✓ Καταγράφηκε · 10:59» και κλείσιμο σε λίγα δευτερόλεπτα. ✕ = κρύβεται
(η ερώτηση μένει αναπάντητη).
"""
from __future__ import annotations

from collections.abc import Callable
import time

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from client import confirm as cf
from shared.confirm import TITLE, countdown
from shared.ui import icons, theme

YES = "Ναι"
CLOSES_IN = "Κλείνει σε {}"
CLOSING = "Κλείνει σε λίγα δευτερόλεπτα"
RECORDED = "Καταγράφηκε · {}"
WIDTH = 660
HEADING_FONT = 1.35


class ConfirmWindow(QWidget):
    closed = Signal()

    def __init__(self, on_answer: Callable[[str], object], *, scale: float = 1.0,
                 clock: Callable[[], float] = time.time):
        flags = (Qt.WindowType.Window | Qt.WindowType.CustomizeWindowHint |
                 Qt.WindowType.WindowTitleHint | Qt.WindowType.WindowCloseButtonHint |
                 Qt.WindowType.WindowStaysOnTopHint)
        super().__init__(None, flags)
        self.setObjectName("confirmWindow")
        self.setWindowTitle(TITLE)
        self.setWindowIcon(icons.app_icon())
        self.on_answer = on_answer
        self.scale = scale
        self.clock = clock
        self.data: dict | None = None
        self.shown_for: str | None = None
        #: Πόσες φορές πατήθηκε το ✕ (για τις δοκιμές).
        self.dismissed = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(self.px(28), self.px(20), self.px(28), self.px(22))
        layout.setSpacing(self.px(18))
        # Μεγέθη με stylesheet (το QSS της εφαρμογής υπερισχύει του setFont)· γράμματα του
        # Client × 1.35, άρα ακολουθούν μόνο την «Κλίμακα».
        pt = QApplication.font().pointSizeF() * HEADING_FONT
        self.setStyleSheet(f"QWidget#confirmWindow {{ background: {theme.CARD_BG}; }}")
        self.heading = QLabel(TITLE)
        self.heading.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.heading.setStyleSheet(f"font-size: {pt:.1f}pt; font-weight: 600;")
        self.question = QLabel()
        self.question.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.question.setWordWrap(True)
        self.question.setStyleSheet(f"font-size: {pt:.1f}pt; font-weight: 600;")
        self.done = QWidget()
        done_row = QHBoxLayout(self.done)
        done_row.setContentsMargins(0, self.px(6), 0, 0)
        done_row.setSpacing(self.px(10))
        self.done_icon = QLabel()
        self.done_icon.setPixmap(icons.pixmap("check_circle", theme.OK_TEXT, self.px(24)))
        self.done_text = QLabel()
        self.done_text.setStyleSheet(f"color: {theme.OK_TEXT}; font-size: {pt * 0.92:.1f}pt;"
                                     " font-weight: 600;")
        done_row.addStretch(1)
        done_row.addWidget(self.done_icon)
        done_row.addWidget(self.done_text)
        done_row.addStretch(1)
        self.done.hide()
        row = QHBoxLayout()
        row.setSpacing(self.px(12))
        self.note = QLabel()
        self.note.setObjectName("muted")
        self.yes = QPushButton(YES)
        self.yes.setObjectName("primaryAction")
        self.yes.setCursor(Qt.CursorShape.PointingHandCursor)
        self.yes.setMinimumWidth(self.px(120))
        self.yes.clicked.connect(self._yes)
        row.addWidget(self.note, 1)
        row.addWidget(self.yes)
        layout.addWidget(self.heading)
        layout.addWidget(self.question)
        layout.addWidget(self.done)
        layout.addLayout(row)
        self.setFixedWidth(self.px(WIDTH))
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self._tick)

    def px(self, value: float) -> int:
        return max(1, round(value * self.scale))

    # --- κατάσταση ---------------------------------------------------------------------
    def update(self, data: dict | None) -> None:
        """Από το ``confirm`` της κατάστασης (ClientTray.refresh)."""
        self.data = None if data is None else dict(data)
        state = (data or {}).get("state")
        if data is None or state in (cf.OTHER, cf.EXPIRED):
            if self.isVisible():
                self.hide()
                self.timer.stop()
                self.closed.emit()
            return
        if state == cf.ASK:
            self.question.setText(data["question"])
            self.question.show()
            self.done.hide()
            self.yes.show()
            self.yes.setEnabled(True)
            self._tick()
            if self.shown_for != data["id"]:
                self.shown_for = data["id"]
                self._show()
        elif state == cf.YES:
            when = time.strftime("%H:%M", time.localtime(data.get("answered") or self.clock()))
            self.done_text.setText(RECORDED.format(when))
            self.done.show()
            self.question.hide()
            self.yes.hide()
            self.note.setText(CLOSING)
        self.adjustSize()

    def _show(self) -> None:
        self.adjustSize()
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            self.move(area.x() + (area.width() - self.width()) // 2,
                      area.y() + int((area.height() - self.height()) * 0.52))
        self.show()
        self.raise_()
        self.activateWindow()
        from client.qt_popup import _force_foreground
        _force_foreground(self)
        self.timer.start()

    def _tick(self) -> None:
        if self.data is None or self.data.get("state") != cf.ASK:
            return
        self.note.setText(CLOSES_IN.format(countdown(self.data["deadline"] - self.clock())))

    def _yes(self) -> None:
        if self.data is None or self.data.get("state") != cf.ASK:
            return
        self.yes.setEnabled(False)
        if self.on_answer(self.data["id"]) is False:
            self.yes.setEnabled(True)

    def closeEvent(self, event) -> None:   # noqa: N802 (Qt)
        """✕: κρύβεται· η ερώτηση μένει αναπάντητη μέχρι να λήξει."""
        event.ignore()
        if self.isVisible():
            self.dismissed += 1
            self.hide()
            self.timer.stop()
            self.closed.emit()

    def dump(self) -> dict:
        return {"visible": self.isVisible(), "title": self.windowTitle(),
                "heading": self.heading.text(),
                "question": "" if self.question.isHidden() else self.question.text(),
                "done": "" if self.done.isHidden() else self.done_text.text(),
                "note": self.note.text(), "yes": not self.yes.isHidden() and self.yes.isEnabled(),
                "on_top": bool(self.windowFlags() & Qt.WindowType.WindowStaysOnTopHint),
                "dismissed": self.dismissed}


__all__ = ["ConfirmWindow"]
