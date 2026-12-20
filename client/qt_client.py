"""5C1: εικονίδιο tray και παράθυρο του Client (PySide6).

Το Qt τρέχει στο κύριο thread· η σύνδεση και ο ήχος σε thread εργασίας (client.main).
Οι αλλαγές κατάστασης έρχονται με σήμα Qt (queued), όχι με polling· χωρίς timer
animation (docs/development.md §8). Εμφάνιση: docs/ui-style.md §10, λειτουργία:
docs/phase5.md §6. 5C2: αριστερή μπάρα όπως ο Director, «Αλλαγή…» για αίθουσα/όνομα και
κλίμακα που ισχύει αμέσως (χωρίς διακοπή της σύνδεσης).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import signal
import threading
import time
from collections.abc import Callable

from shared.ui import tray
from shared.ui.tray import taskbar_is_dark, tray_svg

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QAction, QColor, QFont, QFontDatabase, QFontMetrics, QIcon,
                           QPainter, QPixmap)
from PySide6.QtWidgets import (QApplication, QButtonGroup, QDialog, QFrame,
                               QGraphicsOpacityEffect, QGridLayout, QHBoxLayout, QLabel, QLayout, QLineEdit, QMenu, QPushButton,
                               QScrollArea, QSizePolicy, QStackedWidget, QSystemTrayIcon,
                               QVBoxLayout, QWidget)

from client import status as st
from shared import third_party
from shared.ui import app_id, icons, theme
from shared.ui.about import AboutPanel
from shared.ui.app_id import set_app_id
from shared.ui.style import app_style

APP_NAME = "School Intercom"
TAB_HISTORY = "Ιστορικό"
TAB_INFO = "Ρυθμίσεις"
#: Άδειες, εικονίδια και λογισμικό τρίτων (απόφαση χρήστη 6/12/2026, shared/ui/about.py).
TAB_ABOUT = "Πληροφορίες"
#: Η σειρά των καρτελών· μια ακόμη (π.χ. «Μηνύματα», phase5.md §6) μπαίνει εδώ.
TABS = (TAB_HISTORY, TAB_INFO, TAB_ABOUT)
NAV_ICONS = ("logs", "settings", "info")
#: Βάρος γραμμάτων των τιμών στις Ρυθμίσεις (medium· απόφαση χρήστη 4/12/2026).
VALUE_WEIGHT = 500
#: Υπότιτλος κάτω από το «School Intercom» (ο Director γράφει «Director»).
BRAND_SUB = "Client"
HISTORY_RANGE = "Τελευταίες 30 ημέρες"
#: Μενού tray (5C2, απόφαση χρήστη 28/11/2026): κατευθείαν στην καρτέλα· το πρώτο (έντονο)
#: είναι και αυτό που ανοίγει με κλικ/διπλό κλικ στο εικονίδιο.
MENU_HISTORY = "Ιστορικό…"
MENU_INFO = "Ρυθμίσεις…"
TONE_COLORS = {"ok": theme.ONLINE, "wait": theme.PENDING, "bad": theme.LIVE}

_metrics = theme.metrics_for(None)


def px(value: float) -> int:
    return _metrics.px(value)


def setup_application(argv: list[str] | None = None, *, base_pt: float | None = None,
                      ui_scale: int | None = None) -> QApplication:
    """QApplication με το κοινό στυλ (όπως ο Director, χωρίς εξάρτηση από αυτόν)."""
    global _metrics
    set_app_id(app_id.CLIENT)   # εικονίδιο στη γραμμή εργασιών, όχι της Python (Windows)
    app = QApplication.instance() or QApplication(argv or [APP_NAME])
    app.setApplicationName(APP_NAME)
    app.setStyle(app_style())  # Fusion + «Άκυρο» τέρμα δεξιά (shared/ui/style.py)
    app.setQuitOnLastWindowClosed(False)   # το ✕ κρύβει στο tray
    scale = ui_scale or theme.default_ui_scale()
    system_pt = app.property("schSystemFontPt")
    if system_pt is None:
        font = app.font()
        system_pt = font.pointSizeF() if font.pointSizeF() > 0 else 0.0
        app.setProperty("schSystemFontPt", system_pt)
    _metrics = (theme.Metrics(base_pt * scale / 100) if base_pt else
                theme.metrics_for(system_pt or None, scale))
    font = app.font()
    font.setPointSizeF(_metrics.font_pt())
    app.setFont(font)
    app.setStyleSheet(theme.stylesheet(_metrics))
    app.setWindowIcon(icons.app_icon())
    return app


def mono_family() -> str:
    return QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()


def _repolish(widget: QWidget, **properties) -> None:
    changed = False
    for name, value in properties.items():
        if widget.property(name) != value:
            widget.setProperty(name, value)
            changed = True
    if changed:
        widget.style().unpolish(widget)
        widget.style().polish(widget)


# --- Εικονίδιο tray ---------------------------------------------------------------------
def _tray_colors(tone: str | None, dark: bool) -> tuple[str, str | None]:
    glyph = theme.TRAY_GLYPH_DARK if dark else theme.TRAY_GLYPH_LIGHT
    return glyph, TONE_COLORS[tone] if tone is not None else None


def tray_pixmap(size: int, tone: str | None, dark: bool = False) -> QPixmap:
    return tray.tray_pixmap(size, *_tray_colors(tone, dark))


def menu_dot_icon(tone: str) -> QIcon:
    return tray.menu_dot_icon(TONE_COLORS[tone])


def tray_icon(tone: str | None, dark: bool = False) -> QIcon:
    return tray.tray_icon(*_tray_colors(tone, dark))


# --- Γέφυρα thread εργασίας → Qt ----------------------------------------------------------
class _Bridge(QObject):
    changed = Signal()
    finished = Signal()


# --- Μέρη του παραθύρου ---------------------------------------------------------------------
class _Bar(QFrame):
    """Μπάρα ειδοποίησης (κόκκινη: ανάκληση/πρόβλημα, μπλε: αναμονή), όπως ui-style §4."""

    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.setObjectName({"alarm": "alarmBar", "ok": "okBar"}.get(kind, "infoBar"))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(px(16), px(9), px(14), px(9))
        layout.setSpacing(px(14))
        color = {"alarm": theme.LIVE, "ok": theme.OK_TEXT}.get(kind, theme.PRIMARY)
        icon = QLabel()
        icon.setPixmap(icons.pixmap({"alarm": "alert", "ok": "check", "chat": "messages"}.get(kind, "info"), color,
                                    px(20), stroke_width=2.4 if kind == "ok" else 2.0))
        icon.setStyleSheet("background: transparent;")
        self.text = QLabel()
        self.text.setObjectName("barText")
        self.text.setWordWrap(True)
        layout.addWidget(icon, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.text, 1)
        self.hide()


class CodeBoxes(QWidget):
    """Κωδικός εγκατάστασης σε 3 κουτάκια των 4 (παύλες έξω από τα κουτάκια).

    Κεφαλαία αυτόματα, μόνο τα 32 σύμβολα του κωδικού, μετάβαση στο επόμενο κουτάκι και
    επικόλληση ολόκληρου του κωδικού στο πρώτο (μοιράζεται στα τρία).
    """

    changed = Signal()
    submitted = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        from shared.install_code import ALPHABET, GROUP
        self.alphabet, self.group = ALPHABET, GROUP
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(px(8))
        self.boxes: list[QLineEdit] = []
        for index in range(3):
            if index:
                dash = QLabel("–")
                dash.setObjectName("codeDash")
                layout.addWidget(dash)
            box = QLineEdit()
            box.setObjectName("codeBox")
            box.setAlignment(Qt.AlignmentFlag.AlignCenter)
            box.setPlaceholderText("····")
            box.setFixedWidth(px(92))
            box.setStyleSheet(f'font-family: "{mono_family()}";')
            box.textEdited.connect(lambda text, i=index: self._edited(i, text))
            box.returnPressed.connect(self.submitted.emit)
            self.boxes.append(box)
            layout.addWidget(box)

    def _clean(self, text: str) -> str:
        return "".join(ch for ch in text.upper() if ch in self.alphabet)

    def _edited(self, index: int, text: str) -> None:
        clean = self._clean(text)
        if len(clean) > self.group:
            # Επικόλληση: ό,τι περισσεύει πάει στα επόμενα κουτάκια.
            self.set_code("".join(box.text() for box in self.boxes[:index]) + clean)
        else:
            self.boxes[index].setText(clean)
            if len(clean) == self.group and index < 2:
                self.boxes[index + 1].setFocus()
                self.boxes[index + 1].selectAll()
        self.changed.emit()

    def set_code(self, code: str) -> None:
        clean = self._clean(code)[:3 * self.group]
        for index, box in enumerate(self.boxes):
            box.setText(clean[index * self.group:(index + 1) * self.group])
        target = min(len(clean) // self.group, 2)
        self.boxes[target].setFocus()
        self.changed.emit()

    def code(self) -> str:
        return "".join(box.text() for box in self.boxes)

    def complete(self) -> bool:
        return len(self.code()) == 3 * self.group

    def set_bad(self, bad: bool) -> None:
        for box in self.boxes:
            _repolish(box, bad=bad)

    def clear(self) -> None:
        for box in self.boxes:
            box.clear()


class _EnrollCard(QFrame):
    """Δ: «Επανεγγραφή» / «Εγγραφή» με τον κωδικό εγκατάστασης (ο κωδικός δεν αποθηκεύεται)."""

    def __init__(self, on_code: Callable[[str], object] | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.on_code = on_code
        layout = QVBoxLayout(self)
        layout.setContentsMargins(px(18), px(14), px(18), px(14))
        layout.setSpacing(px(10))
        head = QHBoxLayout()
        head.setSpacing(px(8))
        lock = QLabel()
        lock.setPixmap(icons.pixmap("lock", theme.TEXT_MUTED, px(theme.ICON)))
        self.title = QLabel()
        self.title.setObjectName("cardTitle")
        head.addWidget(lock)
        head.addWidget(self.title, 1)
        layout.addLayout(head)
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(self.text)
        row = QHBoxLayout()
        row.setSpacing(px(8))
        self.boxes = CodeBoxes()
        self.boxes.changed.connect(self._update_button)
        self.boxes.submitted.connect(self._send)
        self.button = QPushButton()
        self.button.setObjectName("primaryAction")
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.clicked.connect(self._send)
        row.addWidget(self.boxes)
        row.addStretch(1)
        row.addWidget(self.button)
        layout.addLayout(row)
        self.status = QLabel()
        self.status.setObjectName("muted")
        layout.addWidget(self.status)
        self.busy = False
        self.hide()

    def set_card(self, card: dict | None) -> None:
        if card is None:
            if not self.isHidden():
                self.boxes.clear()
            self.hide()
            return
        self.title.setText(card["title"])
        self.button.setText(card["button"])
        if self.text.text() != card["text"]:
            self.text.setText(card["text"])
        self.busy = card["tone"] == "busy"
        if card["status"]:
            self.status.setObjectName("warnText" if card["tone"] == "bad" else "muted")
            self.status.setText(card["status"])
        else:
            self.status.setObjectName("muted")
            self.status.setText(st.REENROLL_NOTE)
        _repolish(self.status)
        self.boxes.set_bad(card["tone"] == "bad" and card["status"] == st.REENROLL_WRONG)
        for box in self.boxes.boxes:
            box.setEnabled(not self.busy)
        self._update_button()
        self.show()

    def _update_button(self) -> None:
        self.button.setEnabled(self.boxes.complete() and not self.busy)

    def _send(self) -> None:
        if not self.boxes.complete() or self.busy or self.on_code is None:
            return
        self.busy = True
        self.button.setEnabled(False)
        self.on_code(self.boxes.code())


class _NamingCard(QFrame):
    """5C3: κλώνος· Αίθουσα (από το πρότυπο) / Υπολογιστής (όνομα Windows) και «Αποστολή».

    Αν κανείς δεν απαντήσει, ο Client στέλνει μόνος του στη λήξη (``deadline``)· εδώ μόνο η
    αντίστροφη μέτρηση (timer 1 s μόνο όσο φαίνεται η κάρτα).
    """

    def __init__(self, on_send: Callable[[str, str], object] | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.on_send = on_send
        self.deadline: float | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(px(18), px(14), px(18), px(14))
        layout.setSpacing(px(12))
        fields = QHBoxLayout()
        fields.setSpacing(px(12))
        self.room = self._field(fields, "Αίθουσα")
        self.name = self._field(fields, "Υπολογιστής")
        layout.addLayout(fields)
        self.error = QLabel()
        self.error.setObjectName("warnText")
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)
        foot = QHBoxLayout()
        self.countdown = QLabel()
        self.countdown.setObjectName("muted")
        self.countdown.setTextFormat(Qt.TextFormat.RichText)
        self.send = QPushButton(st.NAME_SEND)
        self.send.setObjectName("primaryAction")
        self.send.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send.clicked.connect(self._send)
        foot.addWidget(self.countdown, 1)
        foot.addWidget(self.send)
        layout.addLayout(foot)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.hide()

    def _field(self, row: QHBoxLayout, label: str) -> QLineEdit:
        box = QVBoxLayout()
        box.setSpacing(px(4))
        caption = QLabel(label)
        caption.setObjectName("fieldLabel")
        edit = QLineEdit()
        edit.setObjectName("field")
        edit.setMaxLength(64)
        box.addWidget(caption)
        box.addWidget(edit)
        row.addLayout(box, 1)
        return edit

    def set_naming(self, naming: dict | None) -> None:
        """Νέες προτεινόμενες τιμές μόνο σε νέα αναμονή (δεν σβήνει ό,τι γράφει ο χρήστης)."""
        if naming is None:
            self.deadline = None
            self.timer.stop()
            self.hide()
            return
        if naming.get("deadline") != self.deadline:
            self.deadline = naming.get("deadline")
            self.room.setText(naming.get("room") or "")
            self.name.setText(naming.get("name") or "")
            self.error.hide()
            self.send.setEnabled(True)
            self.name.setFocus()
        self.show()
        self.tick()
        if not self.timer.isActive():
            self.timer.start(1000)

    def tick(self) -> None:
        if self.deadline is not None:
            self.countdown.setText(st.naming_countdown(self.deadline))

    def _send(self) -> None:
        try:
            room, name = clean_values(self.room.text(), self.name.text())
        except ValueError as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        self.error.hide()
        self.send.setEnabled(False)
        if self.on_send is not None:
            self.on_send(room, name)


class _HistoryView(QScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet("QScrollArea { background: transparent; }")
        self.signature = None
        self.rows: list[dict] = []
        #: Α4: ποιες γραμμές με κείμενο είναι ανοιχτές (κλικ).
        self.opened: set = set()
        self._groups: list[dict] = []
        self.render([])

    def render(self, groups: list[dict]) -> None:
        signature = json.dumps(groups, ensure_ascii=False, sort_keys=True)
        if signature == self.signature:
            return
        self.signature = signature
        self._groups = groups
        position = self.verticalScrollBar().value()
        holder = QWidget()
        holder.setObjectName("page")
        outer = QVBoxLayout(holder)
        outer.setContentsMargins(0, 0, 0, 0)
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(px(18), px(12), px(18), px(12))
        layout.setSpacing(0)
        self.rows = []
        if not groups:
            empty = QLabel(st.EMPTY_HISTORY)
            empty.setObjectName("muted")
            layout.addWidget(empty)
            self.rows.append({"empty": st.EMPTY_HISTORY})
        for index, group in enumerate(groups):
            day = QLabel(group["day"])
            day.setObjectName("historyDay")
            day.setContentsMargins(0, px(10) if index else 0, 0, px(4))
            layout.addWidget(day)
            for row in group["rows"]:
                layout.addWidget(self._row({"day": group["day"], **row}))
                key = (row["time"], group["day"], (row.get("text") or "")[:40])
                self.rows.append({"day": group["day"], **row,
                                  "open": bool(row.get("text")) and key in self.opened})
        outer.addWidget(card)
        outer.addStretch(1)
        self.setWidget(holder)
        self.verticalScrollBar().setValue(position)

    def _row(self, row: dict) -> QWidget:
        widget = QWidget()
        line = QHBoxLayout(widget)
        line.setContentsMargins(0, px(4), 0, px(4))
        line.setSpacing(px(12))
        when = QLabel(row["time"])
        when.setMinimumWidth(px(46))
        icon = QLabel()
        color = theme.LIVE if row["live"] else theme.TEXT_MUTED
        confirm = row.get("confirm")
        if confirm:
            # Επιβεβαίωση ακρόασης (mockup v7): μπλε ✓ σε κύκλο για «Ναι», γκρι χωρίς απάντηση.
            color = theme.TEXT_MUTED if confirm == "expired" else theme.PRIMARY
        icon.setPixmap(icons.pixmap("check_circle" if confirm else
                                    ("announcements" if row["known"] else "info"), color,
                                    px(theme.ICON)))
        text = row.get("text") or ""
        if text:
            # Α4 (απόφαση χρήστη 2/12/2026): το κείμενο στη θέση του τίτλου, έως 2 γραμμές
            # με «…»· κλικ → ολόκληρο (και ξανά κλικ → 2 γραμμές).
            key = (row["time"], row.get("day", ""), text[:40])
            kind = _ClampLabel(text, expanded=key in self.opened,
                               on_toggle=lambda k=key: self._toggle(k))
        else:
            kind = QLabel(row["kind"])
            if confirm == "expired":
                kind.setObjectName("muted")
        kind.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        line.addWidget(when, 0, Qt.AlignmentFlag.AlignTop)
        line.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        line.addWidget(kind, 1)
        if row["live"]:
            right = QLabel("● σε εξέλιξη")
            right.setObjectName("historyLive")
        else:
            right = QLabel(row["duration"])
            right.setObjectName("muted")
        line.addWidget(right, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        return widget

    def _toggle(self, key) -> None:
        if key in self.opened:
            self.opened.discard(key)
        else:
            self.opened.add(key)
        groups, self.signature = self._groups, None
        self.render(groups)


class _ClampLabel(QLabel):
    """Κείμενο έως ``LINES`` γραμμές με «…» στο τέλος· κλικ → ολόκληρο."""

    LINES = 2

    def __init__(self, text: str, *, expanded: bool = False,
                 on_toggle: Callable[[], None] | None = None, parent=None):
        super().__init__(parent)
        self.full_text = text
        self.expanded = expanded
        self.on_toggle = on_toggle
        self.setWordWrap(True)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumWidth(1)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setText(text if expanded else " ".join(text.split()))

    def mousePressEvent(self, event) -> None:   # noqa: N802 (Qt)
        if event.button() == Qt.MouseButton.LeftButton and self.on_toggle is not None:
            self.on_toggle()
            return
        super().mousePressEvent(event)

    def resizeEvent(self, event) -> None:   # noqa: N802 (Qt)
        super().resizeEvent(event)
        if not self.expanded:
            self._clamp()

    def _clamp(self) -> None:
        width = self.contentsRect().width()
        if width <= 1:
            return
        clamped = clamp_lines(" ".join(self.full_text.split()), self.fontMetrics(), width,
                              self.LINES)
        if clamped != self.text():
            self.setText(clamped)

    @property
    def clamped(self) -> bool:
        return not self.expanded and self.text() != " ".join(self.full_text.split())


def clamp_lines(text: str, metrics, width: int, lines: int) -> str:
    """Λέξεις σε ``lines`` γραμμές πλάτους ``width``· αν περισσεύουν, «…» στην τελευταία."""
    words = text.split()
    result: list[str] = []
    current = ""
    index = 0
    while index < len(words) and len(result) < lines:
        candidate = f"{current} {words[index]}".strip()
        if metrics.horizontalAdvance(candidate) <= width or not current:
            current = candidate
            index += 1
            continue
        result.append(current)
        current = ""
    if current and len(result) < lines:
        result.append(current)
        current = ""
    if index >= len(words) and not current:
        return "\n".join(result)
    last = result[-1] if result else ""
    result[-1:] = [metrics.elidedText(last + " " + " ".join(words[index:]),
                                      Qt.TextElideMode.ElideRight, width)]
    return "\n".join(result)


class _InfoView(QWidget):
    """Πίνακας ετικέτα/τιμή· 5C2: τρίτη στήλη με «Αλλαγή…» τέρμα δεξιά (row["action"])."""

    def __init__(self, on_action: Callable[[str], None] | None = None, parent=None):
        super().__init__(parent)
        self.on_action = on_action
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.card = QFrame()
        self.card.setObjectName("card")
        self.grid = QGridLayout(self.card)
        self.grid.setContentsMargins(px(18), px(12), px(18), px(12))
        self.grid.setHorizontalSpacing(px(theme.KV_GAP) + px(12))
        self.grid.setVerticalSpacing(px(8))
        self.grid.setColumnStretch(1, 1)
        outer.addWidget(self.card)
        outer.addStretch(1)
        self.labels: list[tuple[QLabel, QLabel, QPushButton]] = []
        self.rows: list[dict] = []

    def _button(self, index: int) -> QPushButton:
        button = QPushButton(st.CHANGE_BUTTON)
        button.setObjectName("pillSmall")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setIcon(icons.icon("edit", theme.TEXT, size=px(theme.ICON)))
        button.setIconSize(QSize(px(theme.ICON), px(theme.ICON)))
        button.clicked.connect(lambda _=False, i=index: self._clicked(i))
        return button

    def _clicked(self, index: int) -> None:
        if index < len(self.rows) and self.rows[index]["action"] and self.on_action:
            self.on_action(self.rows[index]["action"])

    def action_button(self, action: str) -> QPushButton | None:
        for row, (_, _, button) in zip(self.rows, self.labels):
            if row["action"] == action:
                return button
        return None

    def render(self, rows: list[dict]) -> None:
        self.rows = rows
        while len(self.labels) < len(rows):
            label, value = QLabel(), QLabel()
            label.setObjectName("kvLabel")
            value.setObjectName("kvValue")
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            value.setWordWrap(True)
            index = len(self.labels)
            button = self._button(index)
            self.grid.addWidget(label, index, 0, Qt.AlignmentFlag.AlignVCenter)
            self.grid.addWidget(value, index, 1)
            self.grid.addWidget(button, index, 2, Qt.AlignmentFlag.AlignRight |
                                Qt.AlignmentFlag.AlignVCenter)
            self.labels.append((label, value, button))
        mono = mono_family()
        small = f"{_metrics.font_pt(theme.FONT_SMALL)}pt"
        for index, (label, value, button) in enumerate(self.labels):
            visible = index < len(rows)
            label.setVisible(visible)
            value.setVisible(visible)
            button.setVisible(visible and bool(rows[index]["action"]) if visible else False)
            if not visible:
                continue
            row = rows[index]
            label.setText(row["label"])
            text = (_dot(row["tone"]) if row["dot"] else "") + _escape(row["value"])
            if row["note"]:
                # Α3: κίτρινη σημείωση για αυτόματο «Απλό» (mockup info-auto).
                color = NOTE_COLORS.get(row.get("note_tone", ""), theme.TEXT_MUTED)
                text += (f' <span style="color:{color}; font-size:{small}; font-weight:400">'
                         f'{_escape(row["note"])}</span>')
            value.setTextFormat(Qt.TextFormat.RichText)
            value.setText(text)
            # Τιμές πιο έντονες, ίδιο μέγεθος (απόφαση χρήστη 4/12/2026, ui-style §10).
            weight = f"font-weight: {VALUE_WEIGHT};"
            value.setStyleSheet(f'font-family: "{mono}"; font-size: {small}; {weight}'
                                if row["mono"] else weight)
            value.setWordWrap(not row["mono"])   # ID/αποτύπωμα σε μία γραμμή (mockup)
            tone = row["tone"]
            if row["dot"]:
                tone = "state_" + tone
            _repolish(value, tone=tone or "")


#: Η κουκκίδα κατάστασης· η κίτρινη πιο φωτεινή από το κείμενο (mockup #c-pending).
DOT_COLORS = {"ok": theme.CONNECTED, "wait": theme.PENDING, "bad": theme.LIVE}
NOTE_COLORS = {"wait": theme.PENDING_TEXT}


def _dot(tone: str) -> str:
    color = DOT_COLORS.get(tone)
    return f'<span style="color:{color}">●</span> ' if color else "● "


def _escape(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


# --- Διάλογοι (5C2) ------------------------------------------------------------------------
class _Dialog(QDialog):
    """Βάση των διαλόγων του Client: εικονίδιο εφαρμογής στη γραμμή τίτλου (απόφαση
    χρήστη 28/11/2026), ίδιο φόντο/κουμπιά με τους διαλόγους του Director."""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("maintenanceDialog")
        self.setWindowTitle(title)
        self.setWindowIcon(icons.app_icon())
        self.setModal(True)
        self.body = QVBoxLayout(self)
        self.body.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        self.body.addStrut(px(theme.DIALOG_WIDTH) - 2 * px(15))
        self.body.setContentsMargins(px(15), px(14), px(15), px(15))
        self.body.setSpacing(px(11))

    def text(self, text: str, name: str | None = None) -> QLabel:
        label = QLabel(text)
        label.setWordWrap(True)
        if name:
            label.setObjectName(name)
        self.body.addWidget(label)
        return label

    def footer(self, accept_text: str) -> tuple[QPushButton, QPushButton]:
        """«Άκυρο» τέρμα δεξιά (κανόνας χρήστη 1/12/2026, όλοι οι διάλογοι)."""
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("Άκυρο")
        cancel.setObjectName("secondaryAction")
        accept = QPushButton(accept_text)
        accept.setObjectName("primaryAction")
        for button in (accept, cancel):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            row.addWidget(button)
        cancel.clicked.connect(self.reject)
        self.body.addLayout(row)
        return cancel, accept


class ChangeDialog(_Dialog):
    """«Αλλαγή…» στον Υπολογιστή: αίθουσα και όνομα· το κείμενο ανάλογα με την κατάσταση."""

    def __init__(self, mode: str, room: str, name: str, parent=None):
        super().__init__(st.CHANGE_TITLE, parent)
        self.mode = mode
        intro, accept_text = st.CHANGE_DIALOG[mode]
        self.intro = self.text(intro)
        fields = QHBoxLayout()
        fields.setSpacing(px(12))
        self.room = self._field(fields, "Αίθουσα", room)
        self.name = self._field(fields, "Υπολογιστής", name)
        self.body.addLayout(fields)
        self.error = self.text("", "warnText")
        self.error.hide()
        self.cancel, self.accept_button = self.footer(accept_text)
        self.accept_button.setDefault(True)
        self.accept_button.clicked.connect(self._accept)
        self.room.setFocus()

    def _field(self, row: QHBoxLayout, label: str, value: str) -> QLineEdit:
        box = QVBoxLayout()
        box.setSpacing(px(4))
        caption = QLabel(label)
        caption.setObjectName("fieldLabel")
        edit = QLineEdit(value)
        edit.setObjectName("field")
        edit.setMaxLength(64)
        box.addWidget(caption)
        box.addWidget(edit)
        row.addLayout(box, 1)
        return edit

    def values(self) -> tuple[str, str]:
        return clean_values(self.room.text(), self.name.text())

    def _accept(self) -> None:
        try:
            self.values()
        except ValueError as exc:
            self.error.setText(str(exc))
            self.error.show()
            return
        self.accept()


def clean_values(room: str, name: str) -> tuple[str, str]:
    from shared.change_request import clean
    return clean(room, name)


class ScaleDialog(_Dialog):
    """Κλίμακα του παραθύρου: 70–135%, επιλογές στο κέντρο· ισχύει αμέσως."""

    def __init__(self, current: int | None, parent=None):
        super().__init__(st.SCALE_TITLE, parent)
        self.text(st.SCALE_INTRO)
        row = QHBoxLayout()
        row.setSpacing(px(8))
        row.addStretch(1)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[int, QPushButton] = {}
        self.chosen = current if current in theme.UI_SCALES else theme.default_ui_scale()
        for value in theme.UI_SCALES:
            button = QPushButton(f"{value}%")
            button.setObjectName("tab")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            _fit_tab(button)
            button.setChecked(value == self.chosen)
            self.group.addButton(button, value)
            self.buttons[value] = button
            row.addWidget(button)
        row.addStretch(1)
        self.group.idClicked.connect(self._choose)
        self.body.addLayout(row)
        self.text(st.SCALE_NOTE, "muted")
        self.cancel, self.accept_button = self.footer(st.SCALE_APPLY)
        self.accept_button.setDefault(True)
        self.accept_button.clicked.connect(self.accept)

    def _choose(self, value: int) -> None:
        self.chosen = value


class _ChoiceCard(QFrame):
    """Κάρτα επιλογής με εικονίδιο (καρέ του animation), τίτλο και περιγραφή."""

    def __init__(self, mode: str, on_click: Callable[[str], None], parent=None):
        super().__init__(parent)
        self.setObjectName("choiceCard")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode = mode
        self.on_click = on_click
        row = QHBoxLayout(self)
        row.setContentsMargins(px(14), px(12), px(14), px(12))
        row.setSpacing(px(14))
        self.icon = QLabel()
        from client.qt_popup import preview_pixmap
        self.icon.setPixmap(preview_pixmap(mode, px(CHOICE_ICON)))
        self.icon.setFixedSize(px(CHOICE_ICON), px(CHOICE_ICON))
        texts = QVBoxLayout()
        texts.setSpacing(px(2))
        from client import popup as pp
        self.title = QLabel(pp.LABELS[mode])
        self.title.setObjectName("choiceTitle")
        self.text = QLabel(pp.DESCRIPTIONS[mode])
        self.text.setObjectName("choiceText")
        self.text.setWordWrap(True)
        texts.addWidget(self.title)
        texts.addWidget(self.text)
        row.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addLayout(texts, 1)

        self.available = True
        self._description = self.text.text()

    def set_selected(self, selected: bool) -> None:
        _repolish(self, selected=selected)
        for label in (self.title, self.text):
            _repolish(label)

    def set_available(self, available: bool, reason: str = "") -> None:
        """#125: χωρίς OpenGL η κάρτα «Φάσμα» είναι γκρι και δεν πατιέται (mockup d4)."""
        self.available = available
        self.setCursor(Qt.CursorShape.PointingHandCursor if available
                       else Qt.CursorShape.ArrowCursor)
        self.text.setText(self._description if available else reason)
        if available:
            self.icon.setGraphicsEffect(None)
        else:
            effect = QGraphicsOpacityEffect(self.icon)
            effect.setOpacity(0.35)
            self.icon.setGraphicsEffect(effect)
        _repolish(self, unavailable=not available)
        for label in (self.title, self.text):
            _repolish(label)

    def mousePressEvent(self, event) -> None:   # noqa: N802 (Qt)
        if self.available:
            self.on_click(self.mode)
        super().mousePressEvent(event)


#: Εικονίδιο κάρτας επιλογής animation (px του mockup· mockup 44, λίγο μεγαλύτερο για το καρέ).
CHOICE_ICON = 48


class AnimationDialog(_Dialog):
    """Α3 + #125: «Φάσμα» / «Απλό» και η κάρτα «Έλεγχος γραφικών» με «Επανέλεγχος»
    (mockup 5-grafika d1–d6). Η χειροκίνητη επιλογή κερδίζει πάντα την πρόταση· χωρίς
    OpenGL η κάρτα «Φάσμα» δεν πατιέται."""

    def __init__(self, snapshot: dict, parent=None, *,
                 on_recheck: Callable[[], None] | None = None,
                 limit: float | None = None):
        from client import popup as pp
        super().__init__(pp.DIALOG_TITLE, parent)
        self.limit = pp.CPU_LIMIT if limit is None else limit
        self.on_recheck = on_recheck
        self.text(pp.DIALOG_INTRO)
        row = QHBoxLayout()
        row.setSpacing(px(12))
        self.cards = {mode: _ChoiceCard(mode, self._pick) for mode in pp.MODES}
        for card in self.cards.values():
            row.addWidget(card, 1)
        self.body.addLayout(row)
        # Κάρτα «Έλεγχος γραφικών»: εικονίδιο, τίτλος + ημερομηνία, αποτέλεσμα, «Επανέλεγχος».
        self.check_card = QFrame()
        self.check_card.setObjectName("graphicsCard")
        line = QHBoxLayout(self.check_card)
        line.setContentsMargins(px(12), px(10), px(12), px(10))
        line.setSpacing(px(10))
        self.check_icon = QLabel()
        texts = QVBoxLayout()
        texts.setSpacing(px(2))
        self.check_title = QLabel()
        self.check_title.setTextFormat(Qt.TextFormat.RichText)
        self.check_text = QLabel()
        self.check_text.setObjectName("graphicsResult")
        self.check_text.setWordWrap(True)
        texts.addWidget(self.check_title)
        texts.addWidget(self.check_text)
        self.recheck = QPushButton(GRAPHICS_RECHECK)
        self.recheck.setObjectName("pillSmall")
        self.recheck.setCursor(Qt.CursorShape.PointingHandCursor)
        self.recheck.setIconSize(QSize(px(theme.ICON), px(theme.ICON)))
        self.recheck.clicked.connect(self._recheck)
        line.addWidget(self.check_icon, 0, Qt.AlignmentFlag.AlignTop)
        line.addLayout(texts, 1)
        line.addWidget(self.recheck, 0, Qt.AlignmentFlag.AlignVCenter)
        self.body.addWidget(self.check_card)
        # Κίτρινη σημείωση μόνο όταν η επιλογή διαφέρει από την πρόταση (mockup d3).
        self.note = QFrame()
        self.note.setObjectName("autoNote")
        note_line = QHBoxLayout(self.note)
        note_line.setContentsMargins(px(12), px(9), px(12), px(9))
        note_line.setSpacing(px(10))
        note_icon = QLabel()
        note_icon.setPixmap(icons.pixmap("info", theme.PENDING_TEXT, px(theme.ICON),
                                         stroke_width=2))
        self.note_text = QLabel()
        self.note_text.setWordWrap(True)
        note_line.addWidget(note_icon, 0, Qt.AlignmentFlag.AlignTop)
        note_line.addWidget(self.note_text, 1)
        self.body.addWidget(self.note)
        self.text(pp.DIALOG_NOTE, "muted")
        self.snapshot = dict(snapshot)
        self.chosen = snapshot.get("mode") if snapshot.get("mode") in pp.MODES \
            else pp.SPECTRUM
        #: True μόνο όταν ο χρήστης πάτησε κάρτα· αλλιώς ο διάλογος ακολουθεί την τρέχουσα
        #: κατάσταση (π.χ. μετά από «Επανέλεγχος») και το «Εφαρμογή» δεν αποθηκεύει τίποτα.
        self.user_chosen = False
        #: Η κάρτα που πάτησε ο χρήστης (None: δεν πάτησε). Κρατιέται χωριστά από το
        #: ``chosen`` (ό,τι δείχνει ο διάλογος), γιατί ένα «Απουσία OpenGL» στον επανέλεγχο
        #: δείχνει προσωρινά «Απλό» χωρίς να σβήνει την επιλογή «Φάσμα».
        self.picked: str | None = None
        self.cancel, self.accept_button = self.footer(pp.DIALOG_APPLY)
        self.accept_button.setDefault(True)
        self.accept_button.clicked.connect(self.accept)
        self.render(snapshot)

    def _recheck(self) -> None:
        if self.on_recheck is not None:
            self.on_recheck()

    def render(self, snapshot: dict) -> None:
        """Νέα κατάσταση (αποτέλεσμα ελέγχου, έλεγχος σε εξέλιξη/διακοπή)."""
        from client import graphics_check as gc
        from client import popup as pp
        self.snapshot = dict(snapshot)
        profile = snapshot.get("graphics")
        check = snapshot.get("check")
        missing = st.gl_missing(profile)
        self.cards[pp.SPECTRUM].set_available(not missing, st.NO_GL_TEXT)
        if self.user_chosen:
            self.chosen = self.picked
        elif snapshot.get("mode") in pp.MODES:
            self.chosen = snapshot["mode"]
        if missing and self.chosen == pp.SPECTRUM:
            self.chosen = pp.SIMPLE
        result = profile["result"] if profile else None
        if check == st.CHECK_RUNNING:
            icon, color = "restart", theme.PRIMARY
            date, text, tone = "", GRAPHICS_RUNNING.format(seconds=gc.TIMEOUT), ""
        elif check == st.CHECK_STOPPED:
            icon, color = "info", theme.PENDING_TEXT
            date, text, tone = gc.date_text(profile), gc.stopped_text(profile), "wait"
        else:
            icon = "check_circle" if result == st.GRAPHICS_OK else "info"
            color = theme.CONNECTED if result == st.GRAPHICS_OK else theme.TEXT_MUTED
            date, text, tone = gc.date_text(profile), gc.result_text(profile,
                                                                   limit=self.limit), ""
        self.check_icon.setPixmap(icons.pixmap(icon, color, px(theme.ICON), stroke_width=2))
        self.check_title.setText(f"<b>{GRAPHICS_TITLE}</b><span style=\"color:"
                                 f"{theme.TEXT_MUTED}\">{_escape(date)}</span>")
        self.check_text.setText(text)
        _repolish(self.check_text, tone=tone)
        running = check == st.CHECK_RUNNING
        self.recheck.setEnabled(not running and self.on_recheck is not None)
        self.recheck.setIcon(icons.icon("restart", theme.TEXT_MUTED if running else theme.TEXT,
                                        size=px(theme.ICON)))
        self._choose(self.chosen)

    def _pick(self, mode: str) -> None:
        """Πάτημα κάρτας από τον χρήστη."""
        self.user_chosen = True
        self.picked = mode
        self._choose(mode)

    def _choose(self, mode: str) -> None:
        from client import popup as pp
        self.chosen = mode
        for key, card in self.cards.items():
            card.set_selected(key == mode)
        profile = self.snapshot.get("graphics")
        suggestion = st.graphics_suggestion(profile)
        differs = bool(suggestion) and mode != suggestion and not st.gl_missing(profile) \
            and self.snapshot.get("check") != st.CHECK_RUNNING
        if differs:
            self.note_text.setText(GRAPHICS_DIFFERS.format(label=pp.LABELS[suggestion]))
        self.note.setVisible(differs)

    def dump(self) -> dict:
        return {"chosen": self.chosen, "user_chosen": self.user_chosen, "picked": self.picked,
                "spectrum_available": self.cards["spectrum"].available,
                "title": self.check_title.text(), "text": self.check_text.text(),
                "recheck_enabled": self.recheck.isEnabled(),
                "note": self.note_text.text() if not self.note.isHidden() else ""}


#: #125: κείμενα της κάρτας «Έλεγχος γραφικών» (mockup 5-grafika).
GRAPHICS_TITLE = "Έλεγχος γραφικών"
GRAPHICS_RECHECK = "Επανέλεγχος"
GRAPHICS_RUNNING = "Έλεγχος σε εξέλιξη… (έως {seconds:.0f} s)"
GRAPHICS_DIFFERS = ("Ο έλεγχος προτείνει «{label}». Κρατιέται η επιλογή σας· ο επανέλεγχος "
                    "δεν την αλλάζει.")


# --- Παράθυρο ------------------------------------------------------------------------------
class ClientWindow(QWidget):
    """Όπως ο Director (5C2): αριστερή μπάρα με εικονίδιο, «School Intercom»/«Client»,
    Ιστορικό/Ρυθμίσεις και «αίθουσα · PC» κάτω· δεξιά τίτλος ενότητας και κατάσταση."""

    def __init__(self, *, hide_on_close: bool = True,
                 on_action: Callable[[str], None] | None = None,
                 on_name: Callable[[str, str], object] | None = None,
                 on_code: Callable[[str], object] | None = None, account=None):
        super().__init__()
        self.setObjectName("page")
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(icons.app_icon())
        self.hide_on_close = hide_on_close
        self.account = account
        self.tabs = TABS + (("Μηνύματα",) if account is not None else ())
        self.resize(px(theme.CLIENT_WINDOW_W), px(theme.CLIENT_WINDOW_H))
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_sidebar())
        content = QWidget()
        content.setObjectName("page")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(px(18), px(14), px(18), px(16))
        layout.setSpacing(px(12))
        header = QHBoxLayout()
        self.page_title = QLabel()
        self.page_title.setObjectName("pageTitle")
        self.status = QLabel()
        self.status.setObjectName("clientStatus")
        header.addWidget(self.page_title, 1)
        header.addWidget(self.status, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(header)
        self.alarm = _Bar("alarm")
        self.info_bar = _Bar("info")
        self.ok_bar = _Bar("ok")
        self.enroll_card = _EnrollCard(on_code)
        self.naming_card = _NamingCard(on_name)
        layout.addWidget(self.alarm)
        layout.addWidget(self.info_bar)
        self.chat_bar = _Bar("chat")
        self.chat_bar.text.setText("Νέο μήνυμα")
        open_chat = QPushButton("Άνοιγμα")
        open_chat.setObjectName("pillSmall")
        open_chat.clicked.connect(self.open_chat)
        self.chat_bar.layout().addWidget(open_chat)
        layout.addWidget(self.chat_bar)
        layout.addWidget(self.ok_bar)
        layout.addWidget(self.enroll_card)
        layout.addWidget(self.naming_card)
        self.range = QLabel(HISTORY_RANGE)
        self.range.setObjectName("small")
        self.range.setAlignment(Qt.AlignmentFlag.AlignRight)
        layout.addWidget(self.range)
        self.pages = QStackedWidget()
        self.history = _HistoryView()
        self.info = _InfoView(on_action)
        self.about = AboutPanel(third_party.CLIENT, px)
        about_scroll = QScrollArea()
        about_scroll.setObjectName("aboutScroll")
        about_scroll.setWidgetResizable(True)
        about_scroll.setFrameShape(QFrame.Shape.NoFrame)
        about_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        about_scroll.setWidget(self.about)
        self.pages.addWidget(self.history)
        self.pages.addWidget(self.info)
        self.pages.addWidget(about_scroll)
        self.account_panel = None
        if account is not None:
            from client.qt_account import AccountPanel
            self.account_panel = AccountPanel(account, self)
            self.pages.addWidget(self.account_panel)
        layout.addWidget(self.pages, 1)
        root.addWidget(content, 1)
        self.show_tab(TAB_HISTORY)

    def _build_sidebar(self) -> QWidget:
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(px(theme.SIDEBAR_WIDTH))
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(px(10), px(14), px(10), px(14))
        layout.setSpacing(px(theme.NAV_SPACING))
        brand = QHBoxLayout()
        brand.setContentsMargins(px(4), px(2), px(4), px(14))
        brand.setSpacing(px(8))
        logo = QLabel()
        logo.setPixmap(icons.app_pixmap(px(theme.BRAND_ICON)))
        names = QVBoxLayout()
        names.setSpacing(0)
        name = QLabel(APP_NAME)
        name.setObjectName("brand")
        self.brand_sub = QLabel(BRAND_SUB)
        self.brand_sub.setObjectName("brandSub")
        names.addWidget(name)
        names.addWidget(self.brand_sub)
        brand.addWidget(logo, 0, Qt.AlignmentFlag.AlignVCenter)
        brand.addLayout(names, 1)
        layout.addLayout(brand)
        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)
        self.tab_buttons: dict[str, QPushButton] = {}
        for index, (name_text, icon) in enumerate(zip(TABS, NAV_ICONS)):
            button = QPushButton(name_text)
            button.setObjectName("navItem")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setIcon(icons.icon(icon, theme.TEXT, selected_color=theme.PRIMARY,
                                      disabled_color=theme.TEXT_MUTED, size=px(theme.ICON)))
            button.setIconSize(QSize(px(theme.ICON), px(theme.ICON)))
            self.tab_group.addButton(button, index)
            self.tab_buttons[name_text] = button
            layout.addWidget(button)
        self.tab_group.idClicked.connect(self.show_tab_index)
        if self.account is not None:
            b = QPushButton("Μηνύματα")
            b.setObjectName("navItem")
            b.setCheckable(True)
            b.setIcon(icons.icon("messages", theme.TEXT, selected_color=theme.PRIMARY, size=px(theme.ICON)))
            b.setIconSize(QSize(px(theme.ICON), px(theme.ICON)))
            self.tab_group.addButton(b, len(TABS))
            self.tab_buttons["Μηνύματα"] = b
            layout.insertWidget(1, b)
            b.hide()
        layout.addStretch(1)
        rule = QFrame()
        rule.setObjectName("sidebarRule")
        rule.setFixedHeight(1)
        layout.addWidget(rule)
        self.who = QLabel()
        self.who.setObjectName("sidebarWho")
        self.who.setContentsMargins(px(6), px(8), px(4), 0)
        layout.addWidget(self.who)
        return sidebar

    @property
    def current_tab(self) -> str:
        return self.tabs[self.pages.currentIndex()]

    def open_chat(self):
        self.show_tab("Μηνύματα")
        if getattr(self.account_panel,"chat",None):
            self.account_panel.switch(0)
        self.chat_bar.hide()

    def show_tab(self, name: str) -> None:
        self.show_tab_index(self.tabs.index(name))

    def show_tab_index(self, index: int) -> None:
        self.tab_group.button(index).setChecked(True)
        self.pages.setCurrentIndex(index)
        self.page_title.setText(self.tabs[index])
        self.range.setVisible(self.tabs[index] == TAB_HISTORY)

    def set_account_visible(self, visible):
        if "Μηνύματα" not in self.tab_buttons:
            return
        self.tab_buttons["Μηνύματα"].setVisible(visible)
        if not visible and self.current_tab == "Μηνύματα":
            self.show_tab(TAB_HISTORY)

    def render(self, snap: dict, events: list[dict]) -> None:
        who = st.title(snap)
        self.who.setText(who)
        self.setWindowTitle(window_title(snap))
        self.status.setTextFormat(Qt.TextFormat.RichText)
        self.status.setText(_dot(st.tone_name(snap)) + _escape(st.status_label(snap)))
        _repolish(self.status, tone=st.tone_name(snap))
        alarm, info = st.window_bars(snap)
        for bar, text in ((self.alarm, alarm), (self.info_bar, info), (self.ok_bar, st.ok_bar(snap))):
            bar.setVisible(text is not None)
            if text is not None and bar.text.text() != text:
                bar.text.setTextFormat(Qt.TextFormat.RichText)
                bar.text.setText(text)
        self.enroll_card.set_card(st.code_card(snap))
        self.naming_card.set_naming(snap.get("naming") if snap["state"] == st.NAMING else None)
        self.history.render(st.history_groups(events))
        self.info.render(st.info_rows(snap))
        self.about.set_version(snap.get("version") or "")

    def closeEvent(self, event) -> None:   # noqa: N802 (Qt)
        if self.hide_on_close:
            event.ignore()
            self.hide()
        else:
            super().closeEvent(event)

    def dump(self) -> dict:
        """Τι δείχνει το παράθυρο (για τα live tests 5C1/5C2), από τα ίδια τα widgets."""
        return {
            "visible": self.isVisible(),
            "title": self.who.text(),
            "window_title": self.windowTitle(),
            "page_title": self.page_title.text(),
            "brand_sub": self.brand_sub.text(),
            "status": "● " + self.status.text().rsplit("</span> ", 1)[-1]
            if "</span>" in self.status.text() else self.status.text(),
            "status_tone": self.status.property("tone"),
            "alarm": _plain(self.alarm.text.text()) if not self.alarm.isHidden() else None,
            "info": _plain(self.info_bar.text.text()) if not self.info_bar.isHidden() else None,
            "ok": _plain(self.ok_bar.text.text()) if not self.ok_bar.isHidden() else None,
            "enroll": {"title": self.enroll_card.title.text(),
                       "button": self.enroll_card.button.text(),
                       "enabled": self.enroll_card.button.isEnabled(),
                       "status": self.enroll_card.status.text()}
            if not self.enroll_card.isHidden() else None,
            "naming": {"room": self.naming_card.room.text(),
                       "name": self.naming_card.name.text(),
                       "countdown": _plain(self.naming_card.countdown.text())}
            if not self.naming_card.isHidden() else None,
            "tabs": [button.text() for button in self.tab_buttons.values()],
            "tab": self.current_tab,
            "history": self.history.rows,
            "info_rows": [{"label": row["label"], "value": row["value"],
                           "note": row["note"], "note_tone": row.get("note_tone", ""),
                           "action": row["action"]}
                          for row in self.info.rows],
            "about": self.about.dump(),
        }


def window_title(snap: dict) -> str:
    """«School Intercom — C2627-Γ1 · Board1» (απόφαση χρήστη 28/11/2026)."""
    if snap.get("room") and snap.get("name"):
        return f"{APP_NAME} — {st.title(snap)}"
    return APP_NAME


def _plain(text: str) -> str:
    return text.replace("<b>", "").replace("</b>", "").replace("&amp;", "&") \
        .replace("&lt;", "<").replace("&gt;", ">")


def _fit_tab(button: QPushButton) -> None:
    """Πλάτος για το έντονο κείμενο της επιλεγμένης καρτέλας (όπως qt_gui.fit_tab_text)."""
    button.ensurePolished()
    bold = QFont(button.font())
    bold.setWeight(QFont.Weight.DemiBold)
    width = QFontMetrics(bold).horizontalAdvance(button.text())
    button.setMinimumWidth(width + 2 * px(16) + 2 + px(4))


def window_bars(snap: dict) -> tuple[str | None, str | None]:
    """Συμβατότητα: οι μπάρες είναι πλέον στο client.status (χωρίς Qt)."""
    return st.window_bars(snap)


# --- Tray και εφαρμογή -----------------------------------------------------------------------
class ClientTray(QObject):
    """Συνδέει ClientStatus/History με το tray και το παράθυρο."""

    def __init__(self, status: st.ClientStatus, history: st.History, *,
                 dump_file: Path | None = None, tray_available: bool | None = None,
                 on_change: Callable[[str, str], object] | None = None,
                 on_scale: Callable[[int], None] | None = None,
                 dialog_hook: Callable[[QDialog], int] | None = None,
                 popup: dict | None = None,
                 on_code: Callable[[str], object] | None = None,
                 scenario: dict | None = None,
                 on_confirm: Callable[[str], object] | None = None, account=None):
        super().__init__()
        self.status = status
        self.account = account
        self.history = history
        self.dump_file = dump_file
        self.on_change = on_change
        self.on_code = on_code
        self.on_scale = on_scale
        #: Δοκιμές: αντί για exec() του διαλόγου (όπως dialog_hook στη «Συντήρηση»).
        self.dialog_hook = dialog_hook
        self.dialog: QDialog | None = None
        app = QApplication.instance()
        if tray_available is None:
            tray_available = QSystemTrayIcon.isSystemTrayAvailable()
        # Χωρίς tray (π.χ. επιφάνεια εργασίας Linux χωρίς περιοχή ειδοποιήσεων) το παράθυρο
        # είναι ο μόνος τρόπος εμφάνισης: δεν κρύβεται στο ✕. Στο offscreen (δοκιμές)
        # συμπεριφέρεται σαν να υπάρχει tray.
        offscreen = app is not None and app.platformName() == "offscreen"
        self.tray_available = tray_available or offscreen
        self.window = ClientWindow(hide_on_close=self.tray_available, on_action=self.action,
                                   on_name=self.send_name, on_code=self.send_code, account=self.account)
        self.tray = QSystemTrayIcon()
        self.chat_timer = QTimer(self.tray)
        self.chat_timer.timeout.connect(self.chat_notice)
        if self.account is not None:
            self.chat_timer.start(500)
        self.chat_dot = False
        self.menu = QMenu()
        # 4/12/2026: μία γκρι γραμμή «αίθουσα · PC» με κουκκίδα κατάστασης (η κατάσταση
        # ως κείμενο μένει στο tooltip)· «Ιστορικό…»/«Ρυθμίσεις…» με τα εικονίδια του παραθύρου.
        self.menu_title = QAction(self.menu)
        self.menu_title.setEnabled(False)
        self.menu.addAction(self.menu_title)
        self._menu_tone: str | None = None
        self.menu.addSeparator()
        self.open_action = QAction(MENU_HISTORY, self.menu)
        self.open_action.setIcon(icons.icon(NAV_ICONS[0], theme.TEXT, size=px(theme.ICON)))
        bold = QFont(self.open_action.font())
        bold.setBold(True)
        self.open_action.setFont(bold)
        self.open_action.triggered.connect(lambda: self.open_window(TAB_HISTORY))
        self.menu.addAction(self.open_action)
        self.menu.setDefaultAction(self.open_action)
        self.info_action = QAction(MENU_INFO, self.menu)
        self.info_action.setIcon(icons.icon(NAV_ICONS[1], theme.TEXT, size=px(theme.ICON)))
        self.info_action.triggered.connect(lambda: self.open_window(TAB_INFO))
        self.menu.addAction(self.info_action)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._activated)
        self._icon: tuple[str | None, bool] | None = None
        # Θέμα γραμμής εργασιών: αλλαγή στα Windows χωρίς σήμα του Qt → ανάγνωση της
        # ρύθμισης κάθε λίγα δευτερόλεπτα (μία τιμή μητρώου, όχι animation).
        self.taskbar_dark = taskbar_is_dark
        self._theme_timer = QTimer()
        self._theme_timer.timeout.connect(self.notify)
        self._theme_timer.start(theme.TRAY_THEME_POLL_MS)
        if app is not None:
            app.styleHints().colorSchemeChanged.connect(lambda *_: self.notify())
        self._opened_for: str | None = None
        self._dirty = False
        self.bridge = _Bridge()
        self.bridge.changed.connect(self.refresh, Qt.ConnectionType.QueuedConnection)
        # Α3: παράθυρο ανακοίνωσης (μόνο αν υπάρχουν τα μέρη του: GUI + numpy).
        self.popup_parts = popup if popup and popup.get("choice") is not None else None
        self.scenario_window = None
        self.confirm_window = None
        self.popup = None
        self.popup_controller = None
        self.gl: dict | None = None
        self.graphics = None
        self.animation_dialog_open: AnimationDialog | None = None
        if self.popup_parts is not None:
            choice = self.popup_parts["choice"]
            choice.on_change = self._animation_changed
            self._make_popup()
            # Μόνο για το log/τις δοκιμές· την απόφαση την παίρνει ο έλεγχος γραφικών (#125).
            self.gl = self.popup.gl_probe()
            if self.gl is None:
                print("[Client] OpenGL: δεν υπάρχει", flush=True)
            else:
                print(f"[Client] OpenGL: {self.gl['renderer']} ({self.gl['vendor']}, "
                      f"{self.gl['version']})", flush=True)
            # #125: έλεγχος γραφικών στην πρώτη εκκίνηση (χωρίς προφίλ) σε ξεχωριστή διεργασία.
            self.graphics = self.popup_parts.get("graphics")
            if self.graphics is not None:
                self.graphics.scale = lambda: _metrics.scale
                if choice.needs_check:
                    self.graphics.start("first", delay=self.popup_parts.get("graphics_delay", 0))
        # Σενάρια: παράθυρο σεναρίου (το ScenarioPlayer στέλνει τα γεγονότα του με σήμα).
        if scenario is not None and scenario.get("player") is not None:
            from client.qt_scenario import QtScenarioListener, ScenarioWindow, connect
            self.scenario_window = ScenarioWindow(levels=scenario.get("levels"))
            self.scenario_listener = QtScenarioListener()
            connect(self.scenario_window, self.scenario_listener)
            self.scenario_listener.event.connect(lambda *_: self.write_dump(),
                                                 Qt.ConnectionType.QueuedConnection)
            scenario["player"].listener = self.scenario_listener
            self.scenario_window.closed.connect(self.write_dump)
            if self.popup_controller is not None:
                self.popup_controller.host = self._scenario_host
            if scenario.get("stage") is not None:      # μικρότερα αντίγραφα (client.anim_derive)
                scenario["stage"](*self.scenario_window.physical_stage())
        # Επιβεβαίωση ακρόασης: παράθυρο με «Ναι» (client.qt_confirm).
        self.confirm_window = None
        if on_confirm is not None:
            from client.qt_confirm import ConfirmWindow
            self.confirm_window = ConfirmWindow(on_confirm, scale=_metrics.scale)
            self.confirm_window.closed.connect(self.write_dump)
        status.add_listener(self.notify)
        self.refresh()
        if tray_available:
            self.tray.show()
        elif not offscreen:
            self.window.show()

    def _make_popup(self) -> None:
        from client.qt_popup import AnnouncementPopup, PopupController
        parts = self.popup_parts
        self.popup = AnnouncementPopup(parts["taps"], parts["choice"], parts["presence"],
                                       scale=_metrics.scale, gl=parts.get("gl"))
        shown_for = self.popup_controller._shown_for if self.popup_controller else None
        self.popup_controller = PopupController(self.popup, host=self._scenario_host)
        self.popup_controller._shown_for = shown_for
        self.popup.closed.connect(self.write_dump)
        # Για τις πραγματικές δοκιμές: dump μία φορά το δευτερόλεπτο όσο φαίνεται.
        self.popup.timer.timeout.connect(self._popup_tick)

    def _scenario_host(self):
        """Σενάρια (c1): το παράθυρο σεναρίου δέχεται την ανακοίνωση όσο φαίνεται."""
        window = getattr(self, "scenario_window", None)
        return window if window is not None and window.wants_announcement() else None

    def _popup_tick(self) -> None:
        from client.popup import FPS
        if self.dump_file is not None and self.popup is not None and \
                self.popup.frames % FPS == 0:
            self.write_dump()

    def _publish_animation(self) -> None:
        """Από οποιοδήποτε thread (ο έλεγχος γραφικών τελειώνει σε δικό του): η κατάσταση
        ειδοποιεί το GUI, που ανανεώνει Ρυθμίσεις και ανοιχτό διάλογο στο refresh."""
        choice = self.popup_parts["choice"]
        self.status.update(animation=choice.snapshot())

    def _animation_changed(self) -> None:
        self._publish_animation()
        self.write_dump()

    def notify(self) -> None:
        """Από οποιοδήποτε thread· πολλές αλλαγές μαζί → ένα refresh."""
        if not self._dirty:
            self._dirty = True
            self.bridge.changed.emit()

    def _activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self.open_window(TAB_HISTORY)

    def open_window(self, tab: str | None = None) -> None:
        """``tab``: από το μενού/εικονίδιο tray· None = όπου ήταν (π.χ. κωδικός εγγραφής)."""
        if tab is not None:
            self.window.show_tab(tab)
        self.window.show()
        self.window.setWindowState(self.window.windowState() & ~Qt.WindowState.WindowMinimized)
        self.window.raise_()
        self.window.activateWindow()
        self.write_dump()

    def chat_notice(self):
        if not self.account or not hasattr(self.account, "chat"):
            return
        chat = self.account.chat
        with self.account.lock:
            count = sum(r["unread"] for r in chat.rows)
            notice, chat.notice = chat.notice, None
        window = self.window
        from shared.ui.chat import badge

        badge(window.tab_buttons["Μηνύματα"], count)
        hidden = not window.isVisible() or window.isMinimized()
        if (
            not count
            or window.current_tab == "Μηνύματα"
            and getattr(window.account_panel, "chat", None)
            and window.account_panel.chat.isVisible()
        ):
            window.chat_bar.hide()
        if notice:
            if hidden:
                self.tray.showMessage(
                    "School Intercom", "Νέο μήνυμα", QSystemTrayIcon.MessageIcon.NoIcon
                )
            elif (
                not getattr(window.account_panel, "chat", None)
                or not window.account_panel.chat.isVisible()
            ):
                window.chat_bar.show()
        dot = bool(count and hidden)
        if dot != self.chat_dot:
            self.chat_dot = dot
            self._icon = None
            self.refresh()

    def refresh(self) -> None:
        self._dirty = False
        snap = self.status.snapshot()
        tone = st.tone(snap)
        icon = (tone, bool(self.taskbar_dark()))
        if icon != self._icon:
            self._icon = icon
            image = tray_icon(*icon)
            if self.chat_dot:
                pix = image.pixmap(32, 32)
                painter = QPainter(pix)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(theme.PRIMARY))
                painter.drawEllipse(21, 0, 11, 11)
                painter.end()
                image = QIcon(pix)
            self.tray.setIcon(image)
        self.tray.setToolTip(st.tooltip(snap))
        self.menu_title.setText(st.menu_title(snap))
        if tone != self._menu_tone:
            self._menu_tone = tone
            self.menu_title.setIcon(menu_dot_icon(tone))
        self.window.render(snap, self.history.all())
        if self.popup_controller is not None and not self.popup_parts.get("no_window"):
            self.popup_controller.update(snap.get("live_since"), snap.get("live_text"))
        if self.confirm_window is not None:
            self.confirm_window.update(snap.get("confirm"))
        if self.animation_dialog_open is not None and snap.get("animation"):
            self.animation_dialog_open.render(snap["animation"])
        # Δ: ανάκληση / χωρίς εγγραφή· το παράθυρο ανοίγει μόνο του μία φορά στις
        # Ρυθμίσεις, με την κάρτα του κωδικού εγκατάστασης.
        if st.code_card(snap) is not None and self._opened_for != f"code-{snap['state']}":
            self._opened_for = f"code-{snap['state']}"
            self.open_window(TAB_INFO)
        # 5C3: κλώνος· το παράθυρο ανοίγει μόνο του στις Ρυθμίσεις για το όνομα.
        naming = snap.get("naming") if snap["state"] == st.NAMING else None
        if naming and f"naming-{naming.get('deadline')}" != self._opened_for:
            self._opened_for = f"naming-{naming.get('deadline')}"
            self.open_window(TAB_INFO)
        self.write_dump()

    # --- 5C2: «Αλλαγή…» -------------------------------------------------------------
    def action(self, action: str) -> None:
        if action == st.ACTION_CHANGE:
            self.change_dialog()
        elif action == st.ACTION_SCALE:
            self.scale_dialog()
        elif action == st.ACTION_ANIMATION:
            self.animation_dialog()

    def _run(self, dialog: QDialog) -> int:
        self.dialog = dialog
        try:
            if self.dialog_hook is not None:
                return self.dialog_hook(dialog)
            return dialog.exec()
        finally:
            self.dialog = None

    def change_dialog(self) -> str | None:
        snap = self.status.snapshot()
        change = snap.get("change") or {}
        room = change.get("room") or snap.get("room") or ""
        name = change.get("name") or snap.get("name") or ""
        dialog = ChangeDialog(st.change_mode(snap), room, name, self.window)
        if self._run(dialog) != QDialog.DialogCode.Accepted:
            return None
        room, name = dialog.values()
        if self.on_change is None:
            return None
        return self.on_change(room, name)

    def send_code(self, code: str) -> object:
        """Δ: «Επανεγγραφή» με τον κωδικό εγκατάστασης (σε thread εργασίας του client.main)."""
        if self.on_code is None:
            return None
        return self.on_code(code)

    def send_name(self, room: str, name: str) -> object:
        """5C3: «Αποστολή» της κάρτας ονόματος κλώνου (ίδιος δρόμος με το «Αλλαγή…»)."""
        if self.on_change is None:
            return None
        return self.on_change(room, name)

    def scale_dialog(self) -> int | None:
        current = self.status.snapshot().get("scale")
        dialog = ScaleDialog(current, self.window)
        if self._run(dialog) != QDialog.DialogCode.Accepted or dialog.chosen == current:
            return None
        self.apply_scale(dialog.chosen)
        return dialog.chosen

    def animation_dialog(self) -> str | None:
        """Α3: «Φάσμα» / «Απλό»· ισχύει από την επόμενη ανακοίνωση."""
        if self.popup_parts is None:
            return None
        choice = self.popup_parts["choice"]
        graphics = self.graphics
        dialog = AnimationDialog(choice.snapshot(), self.window,
                                 on_recheck=(lambda: graphics.start("manual"))
                                 if graphics is not None else None,
                                 limit=graphics.limit if graphics is not None else None)
        self.animation_dialog_open = dialog
        try:
            answer = self._run(dialog)
        finally:
            self.animation_dialog_open = None
        if answer != QDialog.DialogCode.Accepted:
            return None
        # Αποθηκεύεται μόνο ό,τι πάτησε ο χρήστης· ένα αποτέλεσμα «Επανέλεγχου» όσο ο
        # διάλογος είναι ανοιχτός δεν γίνεται χειροκίνητη επιλογή. Και τότε, αν η κάρτα
        # συμπίπτει με την τρέχουσα αυτόματη κατάσταση (ή το αναγκαστικό «Απλό» χωρίς
        # OpenGL), δεν αλλάζει τίποτα.
        if not dialog.user_chosen:
            return None
        picked = dialog.picked
        if picked == choice.mode and (choice.manual is None or choice.gl_missing):
            return None
        if picked == choice.manual:
            return None
        choice.choose(picked)
        return picked

    def apply_scale(self, scale: int) -> None:
        """Ισχύει αμέσως: νέες μετρήσεις/QSS και νέο παράθυρο· η σύνδεση δεν διακόπτεται."""
        if self.on_scale is not None:
            self.on_scale(scale)
        else:
            self.status.update(scale=scale)
        setup_application(ui_scale=scale)
        old = self.window
        visible, tab, position = old.isVisible(), old.current_tab, old.pos()
        self.window = ClientWindow(hide_on_close=self.tray_available, on_action=self.action,
                                   on_name=self.send_name, on_code=self.send_code, account=self.account)
        self.window.show_tab(tab)
        self.window.render(self.status.snapshot(), self.history.all())
        if visible:
            self.window.move(position)
            self.window.show()
        if old.account_panel is not None:
            QApplication.instance().removeEventFilter(old.account_panel.activity)
        old.hide_on_close = False
        old.close()
        old.deleteLater()
        if self.popup is not None and not self.popup.isVisible():
            old_popup = self.popup
            self._make_popup()          # νέα κλίμακα και στο παράθυρο ανακοίνωσης
            old_popup.deleteLater()
        self.write_dump()

    def dump(self) -> dict:
        return {
            "tray_available": self.tray_available,
            "tone": self._icon[0] if self._icon else None,
            "tray_dark": self._icon[1] if self._icon else None,
            "tooltip": self.tray.toolTip(),
            "menu": [{"text": action.text(), "enabled": action.isEnabled(),
                      "icon": not action.icon().isNull()}
                     for action in self.menu.actions() if not action.isSeparator()],
            "menu_tone": self._menu_tone,
            "window": self.window.dump(),
            "state": self.status.snapshot()["state"],
            "popup": self.popup.dump() if self.popup is not None else None,
            "scenario": self.scenario_window.dump() if self.scenario_window is not None
            else None,
            "animation": self.popup_parts["choice"].snapshot()
            if self.popup_parts is not None else None,
            "confirm": self.confirm_window.dump() if self.confirm_window is not None else None,
            "gl": self.gl,
            "graphics_check": self.graphics.last if self.graphics is not None else None,
            "animation_dialog": self.animation_dialog_open.dump()
            if self.animation_dialog_open is not None else None,
            # Μετρήσεις (tools/school_graphics_test): CPU της διεργασίας σε χρόνο monotonic.
            "cpu": [time.monotonic(), time.process_time()],
        }

    def write_dump(self) -> None:
        if self.dump_file is None:
            return
        try:
            data = json.dumps(self.dump(), ensure_ascii=False, indent=1)
            temp = self.dump_file.with_name(self.dump_file.name + ".tmp")
            temp.write_text(data, encoding="utf-8")
            os.replace(temp, self.dump_file)
        except OSError:
            pass


def run_tray(status: st.ClientStatus, history: st.History, network: Callable[[], None], *,
             stop: Callable[[], None], dump_file: Path | None = None,
             show_window: bool = False,
             on_change: Callable[[str, str], object] | None = None,
             on_scale: Callable[[int], None] | None = None,
             popup: dict | None = None,
             on_code: Callable[[str], object] | None = None,
             scenario: dict | None = None,
             on_confirm: Callable[[str], object] | None = None, account=None) -> int:
    """Qt στο κύριο thread, ``network`` σε thread εργασίας· επιστρέφει όταν τελειώσει."""
    app = setup_application(ui_scale=status.snapshot().get("scale"))
    tray = ClientTray(status, history, dump_file=dump_file, on_change=on_change,
                      on_scale=on_scale, popup=popup, on_code=on_code, scenario=scenario,
                      on_confirm=on_confirm, account=account)
    if show_window:
        tray.open_window()
    bridge = tray.bridge
    bridge.finished.connect(app.quit, Qt.ConnectionType.QueuedConnection)

    def work() -> None:
        try:
            network()
        finally:
            bridge.finished.emit()

    worker = threading.Thread(target=work, name="client-network", daemon=True)
    worker.start()
    # Ctrl+C στην κονσόλα (ανάπτυξη): το Qt δεν αφήνει την Python να δει το σήμα χωρίς
    # περιοδική επιστροφή στον interpreter· ένας αραιός timer, όχι animation.
    previous = signal.signal(signal.SIGINT, lambda *_: app.quit())
    # Ο ίδιος timer ελέγχει και το αίτημα κλεισίματος του supervisor (29/11/2026): το
    # εικονίδιο φεύγει πρώτο, πριν από το κλείσιμο σύνδεσης/ήχου, ώστε να μη μείνει
    # «φάντασμα» ακόμη κι αν ο supervisor σταματήσει απότομα τη διεργασία μετά.
    from client.stop_request import STOP_ENV, requested
    stop_file = os.environ.get(STOP_ENV)

    def tick():
        if stop_file and requested(Path(stop_file)):
            tray.tray.hide()
            app.quit()

    keepalive = QTimer()
    keepalive.timeout.connect(tick)
    # Μόνο στις δοκιμές (--status-dump): dump κάθε δευτερόλεπτο, για μετρήσεις CPU/καρέ.
    dump_timer = QTimer()
    if dump_file is not None:
        dump_timer.timeout.connect(tray.write_dump)
        dump_timer.start(1000)
    keepalive.start(250 if stop_file else 1000)
    try:
        code = app.exec()
    finally:
        signal.signal(signal.SIGINT, previous)
        keepalive.stop()
        tray.tray.hide()
        if tray.graphics is not None:
            tray.graphics.cancel()          # #125: όχι ορφανή διεργασία ελέγχου γραφικών
        stop()
        worker.join(timeout=3)
    return code


__all__ = ["AnimationDialog", "ChangeDialog", "ClientTray", "ClientWindow", "ScaleDialog", "run_tray",
           "setup_application", "taskbar_is_dark", "tray_icon", "tray_pixmap", "tray_svg", "window_bars", "window_title"]
