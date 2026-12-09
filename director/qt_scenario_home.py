"""Σενάρια έξω από τη σελίδα «Σενάρια» (μέρος 7).

- **Ένδειξη στην Κεντρική** (mockup senaria/kentriki/v7, k1/k6): πράσινο «▶ Σενάριο: X · Βήμα
  2/5» στο κέντρο της κεφαλίδας· πέρασμα ποντικιού = υπογράμμιση + tooltip «Ζωντανή προβολή»·
  κλικ ανοίγει τη Ζωντανή προβολή.
- **Διάλογος «Ανακοίνωση ενώ τρέχει σενάριο»** (k2–k12, k16): τρεις επιλογές· η επιλογή
  ξεκινά αμέσως την ανακοίνωση (duck / same / pause).
- **Γρήγορα κουμπιά** (mockup senaria/grigora-koumpia/v4) στο κάτω μέρος της αριστερής μπάρας:
  γεμάτο χρώμα του σεναρίου, λευκό ▶ και όνομα· πέρασμα = δακτύλιος στο ίδιο χρώμα· κλικ →
  επιβεβαίωση «Εκτέλεση σεναρίου» (προεπιλογή «Εκτέλεση»). Όσο τρέχει: ■, δακτύλιος, «2/5»,
  tooltip «Διακοπή σεναρίου», κλικ → επιβεβαίωση διακοπής· τα άλλα γκρι και ανενεργά. Το
  γρήγορο κουμπί δεν ανοίγει ποτέ Ζωντανή προβολή.
"""
from __future__ import annotations

from collections.abc import Callable
import html
import math
import time

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

from director.qt_maintenance import _Dialog
from director.qt_scenarios import COLOR_TOKENS
from shared import scenario as sc
from shared.ui import icons, theme

CHIP_PREFIX = "Σενάριο"
LIVE_TIP = "Ζωντανή προβολή"
CHOICE_TITLE = "Ανακοίνωση ενώ τρέχει σενάριο"
CHOICES = (("duck", "volume", "Χαμηλώνει την ένταση ήχου"),
           ("same", "volume", "Διατηρεί την ένταση ήχου"),
           ("pause", "pause", "Κάνει παύση και συνεχίζει μετά την ανακοίνωση"))
RUN_TITLE = "Εκτέλεση σεναρίου"
RUN_ACCEPT = "Εκτέλεση"
STOP_TITLE = "Διακοπή σεναρίου"
STOP_TIP = "Διακοπή σεναρίου"
STORE_REFRESH_SECONDS = 1.0


def _px(value: float) -> int:
    from director.qt_gui import px
    return px(value)


def chip_text(status) -> str:
    return f"{CHIP_PREFIX}: {status.name} · {status.label}"


class ScenarioChip(QPushButton):
    """Ένδειξη «▶ Σενάριο: X · Βήμα 2/5» (μόνο όσο τρέχει σενάριο)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("scenarioChip")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(LIVE_TIP)
        self.setIcon(icons.icon("play", theme.OK_TEXT, size=_px(14)))
        self.setIconSize(QSize(_px(14), _px(14)))
        self.set_height(_px(32))
        self.setVisible(False)

    def set_height(self, height: int) -> None:
        """Όσο ψηλό είναι ο τίτλος, ώστε η κεφαλίδα να μην αλλάζει ύψος όταν εμφανίζεται."""
        self.setFixedHeight(height)
        self.setStyleSheet(f"#scenarioChip {{ border-radius: {height // 2 - 1}px; }}")

    def set_status(self, status) -> None:
        text = chip_text(status) if status is not None else ""
        if self.text() != text:
            self.setText(text)
        self.setVisible(status is not None)

    def _underline(self, on: bool) -> None:
        font = self.font()
        font.setUnderline(on)
        self.setFont(font)

    def enterEvent(self, event) -> None:   # noqa: N802 (Qt)
        self._underline(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:   # noqa: N802 (Qt)
        self._underline(False)
        super().leaveEvent(event)


class AnnounceChoiceDialog(_Dialog):
    """«Ανακοίνωση ενώ τρέχει σενάριο»: ``mode`` = duck / same / pause μετά το accept."""

    def __init__(self, status, parent=None):
        super().__init__(CHOICE_TITLE, parent)
        self.mode: str | None = None
        text = QLabel(f"Τρέχει το σενάριο <b>{html.escape(status.name)}</b> ({status.label}). "
                      "Κατά τη διάρκεια της ανακοίνωσης το σενάριο:")
        text.setTextFormat(Qt.TextFormat.RichText)
        text.setWordWrap(True)
        self.body.addWidget(text)
        options = QVBoxLayout()
        options.setSpacing(_px(10))
        self.buttons: dict[str, QPushButton] = {}
        for index, (mode, icon, label) in enumerate(CHOICES):
            button = QPushButton(label)
            button.setObjectName("choiceOption")
            primary = index == 0
            button.setProperty("primary", "true" if primary else "false")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            color = theme.CARD_BG if primary else theme.TEXT
            button.setIcon(icons.icon(icon, color, size=_px(16)))
            button.setIconSize(QSize(_px(16), _px(16)))
            button.clicked.connect(lambda _=False, m=mode: self.choose(m))
            if primary:
                button.setDefault(True)
                button.setAutoDefault(True)
            options.addWidget(button)
            self.buttons[mode] = button
        self.body.addLayout(options)
        row = QHBoxLayout()
        row.addStretch(1)
        from director.qt_maintenance import _button
        self.cancel = _button("Άκυρο", "secondaryAction")
        self.cancel.clicked.connect(self.reject)
        row.addWidget(self.cancel)
        self.body.addSpacing(_px(4))
        self.body.addLayout(row)

    def choose(self, mode: str) -> None:
        self.mode = mode
        self.accept()


class RunDialog(_Dialog):
    """«Εκτέλεση σεναρίου» από γρήγορο κουμπί: «Εκτέλεση» στο χρώμα του σεναρίου, προεπιλογή."""

    def __init__(self, scenario: dict, summary: str, color: str, parent=None):
        super().__init__(RUN_TITLE, parent)
        text = QLabel(f"Να ξεκινήσει το σενάριο <b>{html.escape(scenario['name'])}</b>;")
        text.setTextFormat(Qt.TextFormat.RichText)
        text.setWordWrap(True)
        self.body.addWidget(text)
        meta = QLabel(summary)
        meta.setObjectName("muted")
        self.body.addWidget(meta)
        self.summary = summary
        cancel, accept = self.footer(RUN_ACCEPT)
        accept.setObjectName("quickAction")
        accept.setStyleSheet(f"#quickAction {{ background: {color}; border-color: {color}; }}")
        accept.setIcon(icons.icon("play", theme.CARD_BG, size=_px(16)))
        accept.setIconSize(QSize(_px(16), _px(16)))
        accept.clicked.connect(self.accept)
        accept.setDefault(True)
        accept.setFocus()
        self.accept_button = accept


class QuickButton(QAbstractButton):
    """Γρήγορο κουμπί: γεμάτο χρώμα, δακτύλιος στο πέρασμα/όσο τρέχει, «2/5» όσο τρέχει."""

    HEIGHT = 40
    RING = 4          # κενό 2 + δακτύλιος 2 (mockup box-shadow)

    def __init__(self, scenario_id: str, name: str, color: str, parent=None):
        super().__init__(parent)
        self.scenario_id = scenario_id
        self.name = name
        self.color = color
        self.running = False
        self.badge = ""
        self._hover = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("")
        self.setAccessibleName(name)
        self.setFixedHeight(_px(self.HEIGHT + 2 * self.RING))

    def set_state(self, *, running: bool, badge: str, enabled: bool) -> None:
        self.running = running
        self.badge = badge
        self.setEnabled(enabled)
        self.setToolTip(STOP_TIP if running else "")
        self.setCursor(Qt.CursorShape.PointingHandCursor if enabled
                       else Qt.CursorShape.ArrowCursor)
        self.update()

    def sizeHint(self) -> QSize:   # noqa: N802 (Qt)
        return QSize(_px(theme.SIDEBAR_WIDTH - 20), _px(self.HEIGHT + 2 * self.RING))

    def enterEvent(self, event) -> None:   # noqa: N802 (Qt)
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:   # noqa: N802 (Qt)
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def ring_visible(self) -> bool:
        return self.isEnabled() and (self.running or self._hover)

    def paintEvent(self, _event) -> None:   # noqa: N802 (Qt)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        ring = _px(self.RING)
        body = QRectF(self.rect()).adjusted(ring, ring, -ring, -ring)
        radius = _px(8)
        enabled = self.isEnabled()
        fill = QColor(self.color if enabled else theme.QUICK_DISABLED)
        fg = QColor(theme.CARD_BG if enabled else theme.QUICK_DISABLED_TEXT)
        if self.ring_visible():
            pen = QPen(QColor(self.color), _px(2))
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            outer = body.adjusted(-_px(3), -_px(3), _px(3), _px(3))
            painter.drawRoundedRect(outer, radius + _px(3), radius + _px(3))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(body, radius, radius)
        left = body.left() + _px(12)
        icon_size = _px(16)
        icon_name = "stop_fill" if self.running else "play"
        pix = icons.pixmap(icon_name, fg.name(), icon_size)
        painter.drawPixmap(int(left), int(body.center().y() - icon_size / 2), pix)
        left += icon_size + _px(10)
        right = body.right() - _px(12)
        font = QFont(self.font())
        if self.badge:
            bold = QFont(font)
            bold.setWeight(QFont.Weight.DemiBold)
            metrics = QFontMetrics(bold)
            width = metrics.horizontalAdvance(self.badge) + _px(18)
            height = _px(24)
            pill = QRectF(right - width, body.center().y() - height / 2, width, height)
            badge_bg = QColor(theme.CARD_BG)
            badge_bg.setAlphaF(0.25)
            painter.setBrush(badge_bg)
            painter.drawRoundedRect(pill, height / 2, height / 2)
            painter.setFont(bold)
            painter.setPen(fg)
            painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, self.badge)
            right = pill.left() - _px(8)
        font.setWeight(QFont.Weight.Medium)
        painter.setFont(font)
        painter.setPen(fg)
        metrics = QFontMetrics(font)
        text = metrics.elidedText(self.name, Qt.TextElideMode.ElideRight, int(right - left))
        painter.drawText(QRectF(left, body.top(), right - left, body.height()),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        painter.end()


class QuickBar(QWidget):
    """Τα γρήγορα κουμπιά κάτω από διαχωριστική γραμμή (κρυφό όταν δεν υπάρχει κανένα)."""

    changed = Signal()

    def __init__(self, store, runner, *, confirm_run: Callable | None = None,
                 confirm_stop: Callable | None = None, parent=None):
        super().__init__(parent)
        self.store = store
        self.runner = runner
        self.confirm_run = confirm_run
        self.confirm_stop = confirm_stop
        self.buttons: list[QuickButton] = []
        self._key = None
        self._read_at = -math.inf
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(_px(2))
        line = QFrame()
        line.setObjectName("quickSeparator")
        line.setFixedHeight(1)
        line_row = QHBoxLayout()
        line_row.setContentsMargins(_px(QuickButton.RING), 0, _px(QuickButton.RING), 0)
        line_row.addWidget(line)
        layout.addLayout(line_row)
        layout.addSpacing(_px(8))
        self.list = QVBoxLayout()
        self.list.setContentsMargins(0, 0, 0, 0)
        self.list.setSpacing(0)
        layout.addLayout(self.list)
        self.refresh()

    def scenarios(self) -> list[dict]:
        return [s for s in self.store.scenarios()
                if s.get("mode") == "manual" and s.get("color") in COLOR_TOKENS]

    def refresh(self, force: bool = True) -> None:
        """Η λίστα ξαναδιαβάζεται το πολύ μία φορά το δευτερόλεπτο (αλλιώς μόνο κατάσταση)."""
        now = time.monotonic()
        if force or now - self._read_at >= STORE_REFRESH_SECONDS:
            self._read_at = now
            self._rebuild(self.scenarios())
        self.setVisible(bool(self.buttons))
        status = self.runner.status() if self.runner is not None else None
        for button in self.buttons:
            running = status is not None and status.scenario_id == button.scenario_id
            badge = f"{status.phase}/{status.phases}" if running else ""
            button.set_state(running=running, badge=badge,
                             enabled=status is None or running)

    def _rebuild(self, scenarios: list[dict]) -> None:
        key = tuple((s["id"], s["name"], s["color"]) for s in scenarios)
        if key != self._key:
            self._key = key
            for button in self.buttons:
                button.hide()
                button.setParent(None)
                button.deleteLater()
            self.buttons = []
            for scenario in scenarios:
                button = QuickButton(scenario["id"], scenario["name"],
                                     COLOR_TOKENS[scenario["color"]])
                button.clicked.connect(lambda _=False, b=button: self.clicked(b))
                self.list.addWidget(button)
                self.buttons.append(button)

    def summary(self, scenario: dict) -> str:
        timeline = self.store.timeline(scenario)
        return " · ".join((sc.rooms_text(scenario["rooms"]), sc.steps_text(timeline.phases),
                           sc.time_text(timeline.duration)))

    def clicked(self, button: QuickButton) -> None:
        status = self.runner.status() if self.runner is not None else None
        if status is not None:
            if status.scenario_id == button.scenario_id and self.confirm_stop is not None:
                self.confirm_stop()
            self.refresh()
            return
        scenario = self.store.get(button.scenario_id)
        if scenario is None or self.confirm_run is None:
            return
        self.confirm_run(scenario, self.summary(scenario), button.color)
        self.refresh()
        self.changed.emit()


__all__ = ["AnnounceChoiceDialog", "QuickBar", "QuickButton", "RunDialog", "ScenarioChip",
           "chip_text"]
