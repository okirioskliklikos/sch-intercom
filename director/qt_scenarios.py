"""Σελίδα «Σενάρια» του Manager: βιβλιοθήκη και επεξεργαστής (docs/scenarios.md §7).

Mockups (εγκρίθηκαν 8–9/12/2026): ``senaria/vivliothiki-pafsi/v4`` (πίνακας χωρίς καρτέλες,
χειροκίνητα πρώτα και πιο έντονη γραμμή πριν από τα προγραμματισμένα, κλικ → βήματα από κάτω,
«Εκτέλεση»/«Διακοπή»/«Συνέχιση», ⋮), ``senaria/epexergasia/v9`` (επεξεργαστής με breadcrumb,
κάρτα στοιχείων, πίνακας βημάτων με φόρμα στη θέση του βήματος, «+ Προσθήκη βήματος»).

Ό,τι δεν εξαρτάται από Qt είναι στο ``director/scenarios_view.py``.
"""
from __future__ import annotations

from collections.abc import Callable
import copy
from datetime import date
import html
from pathlib import Path

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QPainter, QPen
from PySide6.QtWidgets import (QDateEdit, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMenu, QPlainTextEdit, QPushButton, QScrollArea,
                               QSizePolicy, QSlider, QSpinBox, QStackedWidget, QTimeEdit,
                               QVBoxLayout, QWidget)

from director import scenarios_view as sv
from director.scenarios import EXPORT_EXTENSION
from shared import media
from shared import scenario as sc
from shared.ui import icons, theme

PAGE_TITLE = "Σενάρια"
NEW_SCENARIO = "Νέο σενάριο"
IMPORT = "Εισαγωγή…"
RUN = "Εκτέλεση"
STOP = "Διακοπή"
RESUME = "Συνέχιση"
HEADERS = ("Σενάριο", "Βήματα", "Διάρκεια", "Αποδέκτες", "Προγραμματισμός")
SAVE = "Αποθήκευση"
CANCEL = "Άκυρο"
ADD_STEP = "Προσθήκη βήματος"
PREVIEW = "Προεπισκόπηση σεναρίου"
PREVIEW_STEP = "Προεπισκόπηση βήματος"
LISTEN = "Ακρόαση"
CHANGE = "Αλλαγή…"
CHANGE_COLOR = "Αλλαγή…"
CUSTOM_COLOR_TITLE = "Χρώμα εφέ φάσματος"
CUSTOM_COLOR_TIP = "Δικό σας χρώμα…"
SPECTRUM_PENDING = "Το εφέ ετοιμάζεται στον Manager (περίπου 1 λεπτό)."
STEPS_TITLE = "Βήματα"
ALL_ROOMS = "Όλες οι αίθουσες"
SOME_ROOMS = "Συγκεκριμένες αίθουσες"
MANUAL = "Χειροκίνητα"
SCHEDULED = "Προγραμματισμένα"
STAYS = "Μένει"
HIDES = "Σβήνει μετά από"
ADD_TIME = "Ώρα"
EXCEPTIONS = "Εξαιρέσεις ({count})…"
TRANSFER_TITLE = "Γρήγορο κουμπί"
TRANSFER = "Μεταφορά"
ALIGN_TIPS = {"left": "Στοίχιση αριστερά", "center": "Στοίχιση στο κέντρο",
              "right": "Στοίχιση δεξιά", "top": "Στοίχιση πάνω", "middle": "Στοίχιση στη μέση",
              "bottom": "Στοίχιση κάτω"}
COLOR_TOKENS = {"orange": theme.QUICK_ORANGE, "red": theme.LIVE, "blue": theme.PRIMARY,
                "green": theme.CONNECTED}
# Πλάτη στηλών (px του mockup 1366).
STATUS_W, STEPS_W, DURATION_W, ROOMS_W, SCHEDULE_W, ACTION_W, MORE_W = 24, 56, 64, 90, 110, 110, 30
#: Σενάριο / Αποδέκτες / Προγραμματισμός μοιράζονται τον χώρο (ελάχιστα πλάτη ROOMS_W κλπ).
NAME_STRETCH, ROOMS_STRETCH, SCHEDULE_STRETCH = 5, 3, 3
NUM_W, GRIP_W, ICON_W, START_W, SPAN_W = 26, 18, 22, 200, 96
AUDIO_FILTER = "Ήχος (*.mp3)"
IMAGE_FILTER = "Εικόνα (*.png *.jpg *.jpeg *.gif *.svg)"
ANIM_FILTER = "Κινούμενη εικόνα (*.gif *.webm)"
EXPORT_FILTER = f"Σενάριο (*{EXPORT_EXTENSION})"


def _px(value: float) -> int:
    from director.qt_gui import px
    return px(value)


def _label(text: str = "", name: str | None = None) -> QLabel:
    label = QLabel(text)
    if name:
        label.setObjectName(name)
    return label


def _icon(name: str, color: str = theme.TEXT_MUTED, size: int = 18) -> QLabel:
    label = QLabel()
    label.setPixmap(icons.pixmap(name, color, _px(size), stroke_width=1.8))
    label.setFixedSize(_px(size) + 2, _px(size) + 2)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setStyleSheet("background: transparent;")
    return label


def stop_text(name: str) -> str:
    """Απόφαση 25: ίδιο κείμενο παντού (βιβλιοθήκη, Ζωντανή προβολή, γρήγορο κουμπί)."""
    return note_text(f"Να σταματήσει το <b>{html.escape(name)}</b> σε όλες τις αίθουσες;",
                     "Οι αίθουσες θα δουν «Το σενάριο διακόπηκε από τη Διεύθυνση» και θα "
                     "ακουστεί ο ήχος λήξης.")


def color_square(color: str) -> str:
    """Τετραγωνάκι χρώματος μέσα σε κείμενο (απόφαση 19: δείχνει ποιο χρώμα μεταφέρεται)."""
    return (f'<span style="background-color:{color}; color:{color};">'
            '&nbsp;&nbsp;&nbsp;&nbsp;</span>')


def note_text(main: str, note: str) -> str:
    """Κύριο κείμενο και από κάτω γκρι σημείωση, με κενό ανάμεσα (mockup grigora-koumpia)."""
    return (f'<p style="margin:0">{main}</p><p style="margin:{_px(10)}px 0 0 0; '
            f'color:{theme.TEXT_MUTED};">{note}</p>')


def _pill(text: str, icon: str | None = None, *, tone: str | None = None,
          small: bool = False) -> QPushButton:
    button = QPushButton(text)
    button.setObjectName("pillSmall" if small else "pill")
    button.setProperty("compact", "true")
    if tone:
        button.setProperty("tone", tone)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon:
        color = {"stop": theme.LIVE, "resume": theme.SCENARIO_RESUME,
                 "run": theme.PRIMARY}.get(tone or "", theme.TEXT)
        button.setIcon(icons.icon(icon, color, disabled_color=theme.TEXT_MUTED, size=_px(14)))
        button.setIconSize(QSize(_px(14), _px(14)))
    return button


class ToggleSwitch(QPushButton):
    """Διακόπτης «ενεργό / ανενεργό» (πράσινο όταν είναι ενεργό), χωρίς κείμενο."""

    def __init__(self, checked: bool, tooltip: str = ""):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(_px(36), _px(20))
        self.setToolTip(tooltip)
        self.setStyleSheet("border: none; background: transparent;")

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = rect.height() / 2
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.CONNECTED if self.isChecked() else theme.CONTROL_BORDER))
        painter.drawRoundedRect(rect, radius, radius)
        knob = rect.height() - _px(6)
        x = rect.right() - _px(3) - knob if self.isChecked() else rect.left() + _px(3)
        painter.setBrush(QColor(theme.CARD_BG))
        painter.drawEllipse(QRectF(x, rect.top() + _px(3), knob, knob))
        painter.end()


def _icon_button(icon: str, color: str, tooltip: str) -> QPushButton:
    """Τετράγωνο κουμπί μόνο με εικονίδιο (Εκτέλεση / Διακοπή στη βιβλιοθήκη)."""
    button = QPushButton()
    button.setObjectName("pill")
    button.setProperty("compact", "true")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setToolTip(tooltip)
    button.setIcon(icons.icon(icon, color, disabled_color=theme.CONTROL_BORDER, size=_px(16)))
    button.setIconSize(QSize(_px(16), _px(16)))
    button.setFixedSize(_px(32), _px(30))
    button.setStyleSheet(f"QPushButton {{ padding: 0; border-radius: {_px(6)}px; }}")
    return button


def _fit_bold(button: QPushButton) -> None:
    from director.qt_gui import fit_tab_text
    fit_tab_text(button)


def _row_label(text: str) -> QLabel:
    """Ετικέτα φόρμας στοιχισμένη στο μέσο της πρώτης γραμμής του πεδίου δίπλα της."""
    label = _label(text, "muted")
    probe = QLineEdit()
    probe.setObjectName("field")
    probe.ensurePolished()
    label.setMinimumHeight(probe.sizeHint().height())
    probe.deleteLater()
    label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    return label


def _flexible(label: QLabel, minimum: int) -> None:
    """Στήλη που μοιράζεται τον χώρο: ελάχιστο πλάτος, το κείμενο κόβεται."""
    label.setMinimumWidth(_px(minimum))
    label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)


def _drop(widget: QWidget | None) -> None:
    """Βγάζει widget από τη σελίδα αμέσως (το deleteLater μόνο σβήνει αργότερα)."""
    if widget is not None:
        widget.hide()
        widget.setParent(None)
        widget.deleteLater()


def _repolish(widget: QWidget, **properties) -> None:
    for key, value in properties.items():
        widget.setProperty(key, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def _menu(parent: QWidget, items: list) -> QMenu:
    from director.qt_security import ActionMenu, _MenuStyle
    from PySide6.QtWidgets import QApplication
    menu = ActionMenu(parent)
    style = _MenuStyle(QApplication.style().name())
    style.setParent(menu)
    menu.setStyle(style)
    for item in items:
        if item is None:
            menu.addSeparator()
        else:
            item.setParent(menu)
            menu.addAction(item)
    return menu


def _action(text: str, icon: str, callback: Callable[[], None], color: str = theme.TEXT_MUTED,
            enabled: bool = True) -> QAction:
    from director.qt_security import _menu_icon
    action = QAction(_menu_icon(icon, color), text)
    action.triggered.connect(lambda _=False: callback())
    action.setEnabled(enabled)
    return action


class _Clickable(QFrame):
    clicked = Signal()

    def mousePressEvent(self, event) -> None:   # noqa: N802 (Qt)
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            return
        super().mousePressEvent(event)


# --- μικρά στοιχεία φόρμας -----------------------------------------------------------------
class Segmented(QWidget):
    """Κουμπιά επιλογής (#tab), ένα επιλεγμένο."""

    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], value: str, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(_px(8))
        self.buttons: dict[str, QPushButton] = {}
        for key, text in options:
            button = QPushButton(text)
            button.setObjectName("tab")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, k=key: self.set_value(k, emit=True))
            _fit_bold(button)
            layout.addWidget(button)
            self.buttons[key] = button
        layout.addStretch(1)
        self.value = value
        self.set_value(value)

    def set_value(self, value: str, *, emit: bool = False) -> None:
        self.value = value
        for key, button in self.buttons.items():
            button.setChecked(key == value)
        if emit:
            self.changed.emit(value)


class AlignButtons(QWidget):
    """Στοίχιση: 3 οριζόντια + 3 κάθετα εικονίδια, χωρισμένα με λεπτή γραμμή (e12/e13/e17)."""

    changed = Signal()

    def __init__(self, halign: str, valign: str, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(_px(6))
        self.halign, self.valign = halign, valign
        self.buttons: dict[str, QPushButton] = {}
        for key in ("left", "center", "right", "|", "top", "middle", "bottom"):
            if key == "|":
                line = QFrame()
                line.setFixedSize(1, _px(26))
                line.setStyleSheet(f"background: {theme.CARD_BORDER};")
                layout.addSpacing(_px(4))
                layout.addWidget(line)
                layout.addSpacing(_px(4))
                continue
            button = QPushButton()
            button.setObjectName("tab")
            button.setCheckable(True)
            button.setToolTip(ALIGN_TIPS[key])
            button.setIcon(icons.icon(f"align_{key}", theme.TEXT, selected_color=theme.PRIMARY,
                                      size=_px(16)))
            button.setIconSize(QSize(_px(16), _px(16)))
            button.setFixedSize(_px(34), _px(32))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, k=key: self._pick(k))
            layout.addWidget(button)
            self.buttons[key] = button
        layout.addStretch(1)
        self._sync()

    def _pick(self, key: str) -> None:
        if key in ("left", "center", "right"):
            self.halign = key
        else:
            self.valign = key
        self._sync()
        self.changed.emit()

    def _sync(self) -> None:
        for key, button in self.buttons.items():
            button.setChecked(key in (self.halign, self.valign))


class AreaPicker(QWidget):
    """Πλέγμα 3×3: πάτημα σε κελί και σύρσιμο ως άλλο κελί = ορθογώνιο περιοχών."""

    changed = Signal()
    CELL, GAP, PAD = 34, 3, 4

    def __init__(self, area, parent=None):
        super().__init__(parent)
        self.area = list(area) if area else None
        self._anchor: tuple[int, int] | None = None
        size = self.PAD * 2 + 3 * self.CELL + 2 * self.GAP
        self.setFixedSize(_px(size + 6), _px(size * 0.72 + 6))
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _cell_rect(self, r: int, c: int) -> QRectF:
        w = (self.width() - 2 * _px(self.PAD) - 2 * _px(self.GAP)) / 3
        h = (self.height() - 2 * _px(self.PAD) - 2 * _px(self.GAP)) / 3
        return QRectF(_px(self.PAD) + c * (w + _px(self.GAP)),
                      _px(self.PAD) + r * (h + _px(self.GAP)), w, h)

    def _cell_at(self, pos: QPoint) -> tuple[int, int] | None:
        for r in range(3):
            for c in range(3):
                if self._cell_rect(r, c).adjusted(-2, -2, 2, 2).contains(pos.toPointF()):
                    return r, c
        return None

    def paintEvent(self, _event) -> None:   # noqa: N802 (Qt)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(theme.CONTROL_BORDER), 1))
        painter.setBrush(QColor(theme.CARD_BG))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
        painter.setPen(Qt.PenStyle.NoPen)
        for r in range(3):
            for c in range(3):
                on = self.area is not None and self.area[0] <= r <= self.area[2] \
                    and self.area[1] <= c <= self.area[3]
                painter.setBrush(QColor(theme.PRIMARY if on else theme.PRIMARY_LIGHT))
                painter.drawRoundedRect(self._cell_rect(r, c), 2, 2)
        painter.end()

    def mousePressEvent(self, event) -> None:   # noqa: N802 (Qt)
        cell = self._cell_at(event.position().toPoint())
        if cell is not None:
            self._anchor = cell
            self._set(cell, cell)

    def mouseMoveEvent(self, event) -> None:   # noqa: N802 (Qt)
        if self._anchor is None:
            return
        cell = self._cell_at(event.position().toPoint())
        if cell is not None:
            self._set(self._anchor, cell)

    def mouseReleaseEvent(self, _event) -> None:   # noqa: N802 (Qt)
        self._anchor = None

    def _set(self, a, b) -> None:
        area = [min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])]
        if area != self.area:
            self.area = area
            self.update()
            self.changed.emit()

    def set_area(self, area) -> None:
        self.area = list(area) if area else None
        self.update()


class Swatches(QWidget):
    """«Γρήγορο κουμπί»: χωρίς χρώμα ή ένα από τα 4 χρώματα. ``taken``: χρώμα → όνομα άλλου
    σεναρίου· φαίνεται αχνό και με κλικ ρωτά ``ask_transfer(όνομα)`` αν θα μεταφερθεί εδώ."""

    changed = Signal()

    def __init__(self, value, taken: dict[str, str], parent=None, *,
                 ask_transfer: Callable[[str, str], bool] | None = None):
        super().__init__(parent)
        self.value = value
        self.taken = dict(taken)
        self.ask_transfer = ask_transfer
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(_px(8))
        self.buttons: dict = {}
        for key in (None, *COLOR_TOKENS):
            button = _Swatch(key, self)
            if self.faded(key):
                button.setToolTip(f"Το έχει το σενάριο «{self.taken[key]}»")
            button.clicked.connect(lambda k=key: self._pick(k))
            layout.addWidget(button)
            self.buttons[key] = button
        layout.addStretch(1)

    def faded(self, key) -> bool:
        return key is not None and key in self.taken and key != self.value

    def _pick(self, key) -> None:
        if self.faded(key):
            if self.ask_transfer is None or not self.ask_transfer(key, self.taken[key]):
                return
            del self.taken[key]
            self.buttons[key].setToolTip("")
        self.value = key
        for button in self.buttons.values():
            button.update()
        self.changed.emit()


class _Swatch(_Clickable):
    def __init__(self, key, owner: Swatches):
        super().__init__()
        self.key = key
        self.owner = owner
        self.setFixedSize(_px(24), _px(24))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Χωρίς γρήγορο κουμπί" if key is None else "")

    def paintEvent(self, _event) -> None:   # noqa: N802 (Qt)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        selected = self.owner.value == self.key
        painter.setPen(QPen(QColor(theme.TEXT if selected else theme.CONTROL_BORDER),
                            2 if selected else 1))
        painter.setBrush(QColor(theme.CARD_BG))
        painter.drawRoundedRect(rect, 4, 4)
        inner = rect.adjusted(4, 4, -4, -4)
        if self.key is None:
            painter.setPen(QPen(QColor(theme.LIVE), 1.5))
            painter.drawLine(inner.bottomLeft(), inner.topRight())
        else:
            color = QColor(COLOR_TOKENS[self.key])
            if self.owner.faded(self.key):
                color.setAlphaF(0.3)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(inner, 2, 2)
        painter.end()


class SpectrumColorButton(QPushButton):
    """Τρίτη επιλογή «Χρώματα»: «+» → διάλογος χρώματος· μετά δείχνει το χρώμα (mockup v3)."""

    def __init__(self, color: str | None = None):
        super().__init__("+")
        self.setObjectName("tab")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(CUSTOM_COLOR_TIP)
        self.setFixedWidth(_px(40))
        self.color: str | None = None
        self.set_color(color)

    def set_color(self, color: str | None) -> None:
        self.color = color
        self.setText("" if color else "+")
        self.setChecked(color is not None)
        self.update()

    def paintEvent(self, event) -> None:   # noqa: N802 (Qt)
        if self.color is None:
            super().paintEvent(event)
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(QPen(QColor(theme.TEXT), 2))
        painter.setBrush(QColor(self.color))
        painter.drawRoundedRect(rect, 6, 6)
        painter.end()


# --- φόρμα βήματος -------------------------------------------------------------------------
class StepForm(QWidget):
    """Τα πεδία ενός βήματος, στη θέση του στον πίνακα (mockups edit-step/text/image/clear)."""

    changed = Signal()
    rebuild = Signal()

    def __init__(self, editor: "EditorView", step: dict, index: int):
        super().__init__()
        self.editor = editor
        self.step = step
        self.index = index
        grid = QGridLayout(self)
        grid.setContentsMargins(_px(GRIP_W + NUM_W + ICON_W + 30), _px(8), _px(10), _px(12))
        grid.setHorizontalSpacing(_px(16))
        grid.setVerticalSpacing(_px(10))
        grid.setColumnMinimumWidth(0, _px(110))
        grid.setColumnStretch(2, 1)
        self.grid = grid
        self.row = 0
        kind = step["type"]
        if kind in ("audio", "image", "anim"):
            title = QLineEdit(step.get("title", ""))
            title.setObjectName("field")
            title.setMaxLength(sc.MAX_TITLE)
            title.textChanged.connect(lambda text: self._set("title", text))
            self._add("Τίτλος", title)
            self.title = title
        if kind == "text":
            text = QPlainTextEdit(step.get("text", ""))
            text.setObjectName("announceText")
            text.setFixedHeight(_px(70))
            text.textChanged.connect(lambda: self._set("text", text.toPlainText()[:sc.MAX_TEXT]))
            self._add("Κείμενο", text)
            self.text = text
        if kind in sc.FILE_KINDS:
            self._add("Αρχείο", self._file_row())
        if kind in sc.VISUAL_STEPS or kind == "clear":
            self._add("Περιοχή", self._area_row())
        if kind in sc.VISUAL_STEPS:
            align = AlignButtons(step["halign"], step["valign"])
            align.changed.connect(lambda: self._align(align))
            self._add("Στοίχιση", align)
            self._add("Μέγεθος", self._size_row())
            self._add("Εμφάνιση", self._hide_row())
        if kind == "spectrum":
            self._add("Χρώματα", self._palette_row())
            self._add("Ένταση", self._intensity_row())
            self.spectrum_note = _label(SPECTRUM_PENDING, "muted")
            self.spectrum_note.setWordWrap(True)
            self._add("", self.spectrum_note)
            self._spectrum_timer = QTimer(self)
            self._spectrum_timer.setInterval(2000)
            self._spectrum_timer.timeout.connect(self._spectrum_state)
            self._spectrum_state()
        if kind == "wait":
            seconds = QSpinBox()
            seconds.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
            seconds.setObjectName("field")
            seconds.setRange(1, 86_400)
            seconds.setSuffix(" s")
            seconds.setValue(int(step.get("seconds", 60)))
            seconds.valueChanged.connect(lambda v: self._set("seconds", int(v)))
            self._add("Διάρκεια", seconds, stretch=False)
        if kind not in sc.STEP_BREAKS:
            self._add("Έναρξη", self._start_row())
            if getattr(self, "preview_button", None) is not None:
                self.grid.addWidget(self.preview_button, self.row, 1, 1, 2,
                                    Qt.AlignmentFlag.AlignRight)
                self.row += 1
        else:
            note = _label("Το σενάριο σταματά εδώ ώσπου να πατηθεί «Συνέχεια» στον Manager."
                          if kind == "manual" else
                          "Το επόμενο βήμα αρχίζει όταν τελειώσει ό,τι παίζει σε αυτό.",
                          "muted")
            note.setWordWrap(True)
            self._add("", note)

    def _add(self, label: str, widget: QWidget, *, stretch: bool = True) -> None:
        name = _row_label(label)
        self.grid.addWidget(name, self.row, 0, Qt.AlignmentFlag.AlignTop)
        if stretch:
            self.grid.addWidget(widget, self.row, 1, 1, 2)
        else:
            self.grid.addWidget(widget, self.row, 1, Qt.AlignmentFlag.AlignLeft)
        self.row += 1

    def _set(self, key: str, value) -> None:
        self.step[key] = value
        self.changed.emit()

    def _align(self, align: AlignButtons) -> None:
        self.step["halign"], self.step["valign"] = align.halign, align.valign
        self.changed.emit()

    def _file_row(self) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(_px(8))
        entry = self.editor.files().get(self.step.get("file") or "", {})
        kind = self.step["type"]
        info = QFrame()
        info.setObjectName("field")
        inner = QHBoxLayout(info)
        inner.setContentsMargins(_px(10), _px(4), _px(10), _px(4))
        inner.addWidget(_icon("music" if kind == "audio" else "image", theme.TEXT, 16))
        name = _label(entry.get("name", "—"))
        inner.addWidget(name, 1)
        if kind == "audio":
            extra = sc.time_text(entry.get("seconds", 0))
        elif entry.get("width"):
            extra = f"{entry['width']}×{entry['height']}"
        else:
            extra = ""
        inner.addWidget(_label(extra, "muted"))
        layout.addWidget(info, 1)
        if kind == "audio":
            self.listen = _pill(LISTEN, "play")
            self.listen.clicked.connect(lambda: self.editor.listen(self.step.get("file")))
            layout.addWidget(self.listen)
        change = _pill(CHANGE, "folder")
        change.clicked.connect(lambda: self.editor.change_file(self.index))
        layout.addWidget(change)
        layout.addStretch(0)
        return row

    def _area_row(self) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(_px(14))
        picker = AreaPicker(self.step.get("area"))
        label = _label(sc.area_label(self.step.get("area")))
        self.area_label = label

        def changed():
            self.step["area"] = picker.area
            label.setText(sc.area_label(picker.area))
            if self.all_button is not None:
                self.all_button.setChecked(False)
            self.changed.emit()
        picker.changed.connect(changed)
        layout.addWidget(picker)
        self.picker = picker
        self.all_button = None
        if self.step["type"] == "clear":
            button = QPushButton("Όλες")
            button.setObjectName("tab")
            button.setCheckable(True)
            button.setChecked(self.step.get("area") is None)
            button.setCursor(Qt.CursorShape.PointingHandCursor)

            def everything():
                button.setChecked(True)
                self.step["area"] = None
                picker.set_area(None)
                label.setText(sc.area_label(None))
                self.changed.emit()
            button.clicked.connect(everything)
            layout.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
            self.all_button = button
        layout.addWidget(label, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addStretch(1)
        return row

    def _size_row(self) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(_px(10))
        low, high, _default = sc.TEXT_SIZE if self.step["type"] == "text" else sc.IMAGE_SIZE
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setObjectName("volumeSlider")
        slider.setRange(low, high)
        slider.setValue(int(self.step["size"]))
        slider.setFixedWidth(_px(360))
        value = _label(f"{int(self.step['size'])}%")
        value.setMinimumWidth(_px(44))

        def moved(v):
            value.setText(f"{v}%")
            self._set("size", int(v))
        slider.valueChanged.connect(moved)
        layout.addWidget(slider)
        layout.addWidget(value)
        layout.addStretch(1)
        self.size_slider = slider
        return row

    def _hide_row(self) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(_px(8))
        mode = Segmented([("stay", STAYS), ("hide", HIDES)],
                         "stay" if self.step.get("hide") is None else "hide")
        seconds = QSpinBox()
        seconds.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        seconds.setObjectName("field")
        seconds.setRange(1, sc.MAX_HIDE)
        seconds.setSuffix(" s")
        seconds.setValue(int(self.step.get("hide") or 10))
        seconds.setVisible(self.step.get("hide") is not None)

        def changed(_=None):
            hidden = mode.value == "hide"
            seconds.setVisible(hidden)
            self._set("hide", float(seconds.value()) if hidden else None)
        mode.changed.connect(changed)
        seconds.valueChanged.connect(changed)
        layout.addWidget(mode, 0)
        layout.addWidget(seconds)
        layout.addStretch(1)
        self.hide_mode = mode
        return row

    # -- Εφέ φάσματος (PR 124): χρώματα + ένταση, βίντεο που φτιάχνει ο Manager ---------------
    def _palette_row(self) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(_px(10))
        options = sc.check_spectrum(self.step)
        palette = Segmented([(key, sc.SPECTRUM_PALETTE_LABELS[key])
                             for key in sc.SPECTRUM_PALETTES if key != "custom"],
                            options["palette"])
        custom = SpectrumColorButton(options.get("color"))
        palette.layout().insertWidget(len(palette.buttons), custom)
        code = _label(options.get("color", "").upper(), "muted")
        change = _pill(CHANGE_COLOR, "edit")
        layout.addWidget(palette, 0)
        layout.addWidget(code)
        layout.addWidget(change)
        layout.addStretch(1)

        def show() -> None:
            color = self.step.get("color") if self.step.get("palette") == "custom" else None
            custom.set_color(color)
            code.setText((color or "").upper())
            code.setVisible(color is not None)
            change.setVisible(color is not None)

        def chosen(key: str) -> None:
            self.step["palette"] = key
            self.step.pop("color", None)
            show()
            self._spectrum_changed()

        def pick() -> None:
            from PySide6.QtWidgets import QColorDialog
            start = QColor(self.step.get("color") or theme.SPECTRUM)
            color = QColorDialog.getColor(start, self, CUSTOM_COLOR_TITLE)
            if color.isValid():
                self.step["palette"] = "custom"
                self.step["color"] = color.name().lower()
                palette.set_value("custom")
            show()
            if color.isValid():
                self._spectrum_changed()

        palette.changed.connect(chosen)
        custom.clicked.connect(pick)
        change.clicked.connect(pick)
        show()
        self.palette, self.custom_color = palette, custom
        return row

    def _intensity_row(self) -> QWidget:
        intensity = Segmented([(key, sc.SPECTRUM_INTENSITY_LABELS[key])
                               for key in sc.SPECTRUM_INTENSITIES],
                              sc.check_spectrum(self.step)["intensity"])

        def chosen(key: str) -> None:
            self.step["intensity"] = key
            self._spectrum_changed()
        intensity.changed.connect(chosen)
        self.intensity = intensity
        return intensity

    def _spectrum_changed(self) -> None:
        self.changed.emit()
        self._spectrum_state()

    def _spectrum_state(self) -> None:
        """Σημείωση «ετοιμάζεται» ώσπου ο Manager να φτιάξει το βίντεο αυτών των ρυθμίσεων· το
        ζητά αμέσως, και για μη αποθηκευμένο βήμα, ώστε να παίζει στην Προεπισκόπηση."""
        store = getattr(self.editor, "store", None)
        ready = store is None or store.request_spectrum(self.step)
        self.spectrum_note.setVisible(not ready)
        if ready:
            self._spectrum_timer.stop()
        elif not self._spectrum_timer.isActive():
            self._spectrum_timer.start()

    def start_labels(self) -> dict:
        """«Με την εκτέλεση» στο Βήμα 1, «Με την αρχή του βήματος» από το Βήμα 2."""
        timeline = sc.timeline(self.editor.steps, [sc.step_duration(step, self.editor.files(),
                                                                     self.editor.store.sound_seconds())
                                                   for step in self.editor.steps])
        row = timeline.rows[self.index]
        return sc.START_LABELS if row.phase <= 1 else sc.START_LABELS_LATER

    def _start_row(self) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(_px(14))
        labels = self.start_labels()
        start = QPushButton(labels[self.step["start"]])
        start.setObjectName("pill")
        start.setCursor(Qt.CursorShape.PointingHandCursor)
        start.setIcon(icons.icon("chevron_down", theme.TEXT, size=_px(14)))
        start.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        items = []
        for key, text in labels.items():
            items.append(_action(text, "check" if key == self.step["start"] else "chevron_right",
                                 lambda k=key: self._start(k, start)))
        start.setMenu(_menu(start, items))
        layout.addWidget(start)
        layout.addWidget(_label("Καθυστέρηση", "muted"))
        delay = QSpinBox()
        delay.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        delay.setObjectName("field")
        delay.setRange(0, int(sc.MAX_DELAY))
        delay.setSuffix(" s")
        delay.setValue(int(self.step.get("delay", 0)))
        delay.valueChanged.connect(lambda v: self._set("delay", int(v)))
        layout.addWidget(delay)
        layout.addStretch(1)
        if self.step["type"] in sc.VISUAL_STEPS:
            # Κάτω δεξιά της φόρμας (mockup e19)· σε στενό παράθυρο σε δική του γραμμή.
            preview = _pill(PREVIEW_STEP, "eye")
            preview.clicked.connect(lambda: self.editor.preview_step(self.index))
            self.preview_button = preview
        self.start_button = start
        return row

    def _start(self, key: str, button: QPushButton) -> None:
        self.step["start"] = key
        button.setText(self.start_labels()[key])
        self.changed.emit()


# --- γραμμή βήματος ------------------------------------------------------------------------
class SpanLabel(QWidget):
    """Στήλη διαστήματος «0:03 → 0:45»· «✋ → 0:03» / «🕒 → 0:06» με εικονίδιο (όχι emoji)."""

    ICONS = {"✋": "hand", "🕒": "logs"}

    def __init__(self, *, muted: bool = False, bold: bool = False):
        super().__init__()
        self.setFixedWidth(_px(SPAN_W))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(_px(3))
        layout.addStretch(1)
        self.icon = QLabel()
        self.text = _label("", "muted" if muted else None)
        if bold:
            self.text.setStyleSheet("font-weight: 600;")
        self.color = theme.TEXT_MUTED if muted else theme.TEXT
        layout.addWidget(self.icon)
        layout.addWidget(self.text)

    def set_span(self, span: str) -> None:
        head, _, rest = span.partition(" ")
        name = self.ICONS.get(head)
        self.icon.setVisible(name is not None)
        if name is not None:
            self.icon.setPixmap(icons.icon(name, self.color, size=_px(14)).pixmap(
                _px(14), _px(14)))
            span = rest
        self.text.setText(span)


class StepRow(_Clickable):
    """Γραμμή του πίνακα «Βήματα»: λαβή, #, εικονίδιο, τίτλος · λεπτομέρειες, έναρξη, διάστημα, ⋮."""

    def __init__(self, line: dict, *, opened: bool, editor: "EditorView | None",
                 state: str = "normal"):
        super().__init__()
        self.setObjectName("stepRow")
        self.line = line
        _repolish(self, open="true" if opened else "false",
                  marker="true" if line.get("marker") else "false")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(_px(6), _px(4), _px(4), _px(4))
        layout.setSpacing(_px(10))
        muted = state == "past"
        current = state == "current" and not line.get("marker")
        if editor is not None:
            self.grip = _icon("grip", theme.CONTROL_BORDER, 16)
            self.grip.setCursor(Qt.CursorShape.SizeVerCursor)
            self.grip.setToolTip("Σύρετε για αλλαγή σειράς")
            layout.addWidget(self.grip)
        number = _label(line["number"])
        number.setFixedWidth(_px(NUM_W))
        number.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(number)
        self.number = number
        color = theme.CONNECTED if current else (theme.CONTROL_BORDER if muted else theme.TEXT)
        marker = bool(line.get("marker"))
        if not marker:                      # «Τέλος βήματος»: χωρίς εικονίδιο, στο κέντρο
            layout.addWidget(_icon(line["icon"], color, 18))
        self.title = _label()
        self.title.setObjectName("stepTitle")
        self.title.setTextFormat(Qt.TextFormat.RichText)
        weight = "font-weight:600;" if current else ""
        tone = f"color:{theme.TEXT_MUTED};" if muted or line.get("marker") else ""
        self.title.setText(f'<span style="{weight}{tone}">{html.escape(line["title"])}</span>'
                           f'<span style="color:{theme.TEXT_MUTED};{weight}">'
                           f'{html.escape(line["detail"])}</span>')
        self.title.setMinimumWidth(1)
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        if marker:
            self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title.setToolTip(line["title"] + line["detail"])
        _repolish(self.title, open="true" if opened else "false")
        layout.addWidget(self.title, 1)
        start = _label(line["start"], "muted" if not current else None)
        start.setFixedWidth(_px(START_W))
        self.start = start
        if current:
            start.setStyleSheet("font-weight: 600;")
        layout.addWidget(start)
        span = SpanLabel(muted=muted, bold=current)
        span.set_span(line["span"])
        layout.addWidget(span)
        if marker:
            start.hide()
            span.hide()
        self.span = span
        self.more = None
        if editor is not None:
            index = line["index"]
            from director.qt_security import _menu_button
            self.more = _menu_button("Ενέργειες βήματος", [
                _action("Πάνω", "chevron_right", lambda: editor.move_step(index, -1),
                        enabled=index > 0),
                _action("Κάτω", "chevron_down", lambda: editor.move_step(index, 1),
                        enabled=index < len(editor.steps) - 1),
                _action("Διπλότυπο", "copy", lambda: editor.duplicate_step(index)),
                None,
                _action("Διαγραφή", "trash", lambda: editor.delete_step(index), theme.LIVE)])
            layout.addWidget(self.more)
        else:
            layout.addSpacing(_px(MORE_W - 10))


# --- επεξεργαστής ----------------------------------------------------------------------------
class EditorView(QWidget):
    """Επεξεργασία ενός σεναρίου (νέου ή υπάρχοντος). ``done(saved)`` στο τέλος."""

    done = Signal(bool)

    def __init__(self, page: "ScenariosPage", scenario: dict | None):
        super().__init__()
        self.setObjectName("page")
        self.page = page
        self.store = page.store
        self.original = copy.deepcopy(scenario) if scenario else None
        self.scenario = copy.deepcopy(scenario) if scenario else {
            "name": "", "rooms": None, "mode": "manual", "color": None,
            "schedule": {"days": [0, 1, 2, 3, 4], "times": [], "from": None, "to": None,
                         "exceptions": [], "paused": None},
            "steps": []}
        if not self.scenario.get("schedule"):
            self.scenario["schedule"] = {"days": [0, 1, 2, 3, 4], "times": [], "from": None,
                                         "to": None, "exceptions": [], "paused": None}
        self.steps: list[dict] = self.scenario["steps"]
        self.opened: str | None = None          # id του ανοιχτού βήματος
        self.error: str | None = None
        self._drag: tuple[int, int] | None = None
        self.setAcceptDrops(True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        body.setObjectName("editorBody")
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(0, 0, _px(theme.SCROLL_GAP), 0)
        self.body.setSpacing(_px(theme.CARD_SPACING))
        scroll.setWidget(body)
        outer.addWidget(scroll)
        self.scroll = scroll
        self._build_top()
        self.steps_card, self.steps_layout = self._card(STEPS_TITLE)
        self.body.addWidget(self.steps_card)
        footer = QHBoxLayout()
        footer.setSpacing(_px(10))
        self.error_label = _label("", "warnText")
        self.error_label.setWordWrap(True)
        footer.addWidget(self.error_label, 1)
        from director.qt_gui import action_button
        self.cancel_button = action_button(CANCEL, "secondaryAction")
        self.cancel_button.clicked.connect(lambda: self.done.emit(False))
        self.save_button = action_button(SAVE, "primaryAction")
        self.save_button.clicked.connect(self.save)
        footer.addWidget(self.cancel_button)
        footer.addWidget(self.save_button)
        self.body.addLayout(footer)
        self.body.addStretch(1)
        self.render_steps()

    # -- κάρτες ----------------------------------------------------------------------------
    @staticmethod
    def _card(title: str | None) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("card")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(_px(18), _px(14), _px(18), _px(16))
        layout.setSpacing(_px(6))
        if title:
            label = _label(title, "cardTitle")
            layout.addWidget(label)
        return card, layout

    def _build_top(self) -> None:
        card, layout = self._card(None)
        grid = QGridLayout()
        grid.setHorizontalSpacing(_px(16))
        grid.setVerticalSpacing(_px(10))
        grid.setColumnMinimumWidth(0, _px(150))
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        self.top_grid = grid
        self.name = QLineEdit(self.scenario["name"])
        self.name.setObjectName("field")
        self.name.setMaxLength(sc.MAX_NAME)
        self.name.setPlaceholderText("Όνομα σεναρίου")
        self.name.textChanged.connect(self._name_changed)
        name_row = QHBoxLayout()
        name_row.setSpacing(_px(10))
        name_row.addWidget(self.name, 1)
        self.preview_button = _pill(PREVIEW, "eye")
        self.preview_button.clicked.connect(self.preview)
        name_row.addWidget(self.preview_button)
        grid.addWidget(_label("Όνομα", "muted"), 0, 0)
        grid.addLayout(name_row, 0, 1)
        rooms = self.scenario["rooms"]
        self.rooms_mode = Segmented([("all", ALL_ROOMS), ("some", SOME_ROOMS)],
                                    "all" if rooms is None else "some")
        self.rooms_mode.changed.connect(self._rooms_changed)
        self.rooms_box = QWidget()
        rooms_layout = QHBoxLayout(self.rooms_box)
        rooms_layout.setContentsMargins(0, 0, 0, 0)
        rooms_layout.setSpacing(_px(6))
        self.room_buttons: dict[str, QPushButton] = {}
        from director.room_order import sort_rooms
        for room in sort_rooms(set(self.page.rooms()) | set(rooms or [])):
            from shared.room_names import short_room
            button = QPushButton(short_room(room))
            button.setObjectName("tab")
            button.setCheckable(True)
            button.setToolTip(room)
            button.setChecked(room in (rooms or []))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(self._rooms_changed)
            rooms_layout.addWidget(button)
            self.room_buttons[room] = button
        if not self.room_buttons:
            rooms_layout.addWidget(_label("Δεν υπάρχουν ακόμη αίθουσες.", "muted"))
        rooms_layout.addStretch(1)
        self.rooms_box.setVisible(rooms is not None)
        rooms_cell = QVBoxLayout()
        rooms_cell.setSpacing(_px(8))
        rooms_cell.addWidget(self.rooms_mode)
        rooms_cell.addWidget(self.rooms_box)
        grid.addWidget(_row_label("Αποδέκτες"), 1, 0, Qt.AlignmentFlag.AlignTop)
        grid.addLayout(rooms_cell, 1, 1)
        self.mode = Segmented([("manual", MANUAL), ("scheduled", SCHEDULED)],
                              self.scenario["mode"])
        self.mode.changed.connect(self._mode_changed)
        grid.addWidget(_label("Εκτέλεση", "muted"), 2, 0)
        grid.addWidget(self.mode, 2, 1)
        taken = {s["color"]: s["name"] for s in self.store.scenarios()
                 if s.get("color") and s["id"] != self.scenario.get("id")}
        self.swatches = Swatches(self.scenario.get("color"), taken,
                                 ask_transfer=self._ask_transfer)
        self.swatches.changed.connect(lambda: self.scenario.update(color=self.swatches.value))
        self.color_label = _label("Γρήγορο κουμπί", "muted")
        grid.addWidget(self.color_label, 3, 0)
        grid.addWidget(self.swatches, 3, 1)
        self._build_schedule(grid, 4)
        self.body.addWidget(card)
        self._mode_changed(self.scenario["mode"], initial=True)

    def _build_schedule(self, grid: QGridLayout, row: int) -> None:
        schedule = self.scenario["schedule"]
        self.days = QWidget()
        days_layout = QHBoxLayout(self.days)
        days_layout.setContentsMargins(0, 0, 0, 0)
        days_layout.setSpacing(_px(8))
        self.day_buttons = []
        for number, name in enumerate(sc.DAY_SHORT):
            button = QPushButton(name)
            button.setObjectName("dayChip")
            button.setCheckable(True)
            button.setChecked(number in schedule["days"])
            _fit_bold(button)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(self._days_changed)
            days_layout.addWidget(button)
            self.day_buttons.append(button)
        days_layout.addStretch(1)
        self.times = QWidget()
        self.times_layout = QHBoxLayout(self.times)
        self.times_layout.setContentsMargins(0, 0, 0, 0)
        self.times_layout.setSpacing(_px(8))
        self._render_times()
        valid = QHBoxLayout()
        valid.setSpacing(_px(10))
        self.valid_from = self._date_edit(schedule.get("from"))
        self.valid_to = self._date_edit(schedule.get("to"))
        self.valid_from.dateChanged.connect(self._valid_changed)
        self.valid_to.dateChanged.connect(self._valid_changed)
        valid.addWidget(self.valid_from)
        valid.addWidget(_label("έως", "muted"))
        valid.addWidget(self.valid_to)
        valid.addStretch(1)
        self.exceptions_button = _pill("", "logs")
        self.exceptions_button.clicked.connect(self.edit_exceptions)
        valid.addWidget(self.exceptions_button)
        self._exceptions_text()
        self.valid = QWidget()
        self.valid.setLayout(valid)
        valid.setContentsMargins(0, 0, 0, 0)
        self.schedule_rows = []
        for offset, (label, widget) in enumerate((("Ημέρες", self.days), ("Ώρες", self.times),
                                                  ("Ισχύει", self.valid))):
            name = _label(label, "muted")
            grid.addWidget(name, row + offset, 0)
            grid.addWidget(widget, row + offset, 1)
            self.schedule_rows += [name, widget]

    def _date_edit(self, value: str | None) -> QDateEdit:
        edit = QDateEdit()
        edit.setObjectName("field")
        edit.setDisplayFormat("dd/MM/yyyy")
        edit.setCalendarPopup(True)
        edit.setButtonSymbols(QDateEdit.ButtonSymbols.NoButtons)
        edit.setSpecialValueText("—")
        from PySide6.QtCore import QDate
        edit.setMinimumDate(QDate(2000, 1, 1))
        if value:
            parsed = sc.parse_full_date(value)
            edit.setDate(QDate(parsed.year, parsed.month, parsed.day))
        else:
            edit.setDate(edit.minimumDate())
        edit.setFixedWidth(_px(150))
        return edit

    def _render_times(self) -> None:
        while self.times_layout.count():
            item = self.times_layout.takeAt(0)
            _drop(item.widget())
        for value in self.scenario["schedule"]["times"]:
            chip = _pill(value, None)
            chip.setProperty("playing", "true")
            chip.setIcon(icons.icon("close", theme.PRIMARY, size=_px(12)))
            chip.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            chip.setToolTip("Αφαίρεση ώρας")
            chip.clicked.connect(lambda _=False, v=value: self._remove_time(v))
            self.times_layout.addWidget(chip)
        add = QPushButton(ADD_TIME)
        add.setObjectName("addDashed")
        add.setIcon(icons.icon("plus", theme.TEXT_MUTED, size=_px(14)))
        add.setCursor(Qt.CursorShape.PointingHandCursor)
        add.clicked.connect(self._add_time)
        self.times_layout.addWidget(add)
        self.time_edit = QTimeEdit()
        self.time_edit.setObjectName("field")
        self.time_edit.setDisplayFormat("HH:mm")
        self.time_edit.hide()
        self.times_layout.addWidget(self.time_edit)
        self.times_layout.addStretch(1)

    def _add_time(self) -> None:
        if self.time_edit.isVisible():
            value = self.time_edit.time().toString("HH:mm")
            times = set(self.scenario["schedule"]["times"]) | {value}
            self.scenario["schedule"]["times"] = sorted(times)
            self._render_times()
            return
        self.time_edit.show()
        self.time_edit.setFocus()

    def add_time(self, value: str) -> None:
        """Για τις δοκιμές και το Enter στο πεδίο ώρας."""
        times = set(self.scenario["schedule"]["times"]) | {value}
        self.scenario["schedule"]["times"] = sorted(times)
        self._render_times()

    def _remove_time(self, value: str) -> None:
        self.scenario["schedule"]["times"] = [t for t in self.scenario["schedule"]["times"]
                                              if t != value]
        self._render_times()

    def _days_changed(self) -> None:
        self.scenario["schedule"]["days"] = [n for n, b in enumerate(self.day_buttons)
                                             if b.isChecked()]

    def _valid_changed(self) -> None:
        for key, edit in (("from", self.valid_from), ("to", self.valid_to)):
            if edit.date() == edit.minimumDate():
                self.scenario["schedule"][key] = None
            else:
                self.scenario["schedule"][key] = edit.date().toString("dd/MM/yyyy")

    def _exceptions_text(self) -> None:
        ids = {e["id"] for e in self.store.exceptions()}
        total = len(ids)
        ticked = len([e for e in self.scenario["schedule"].get("exceptions", []) if e in ids])
        count = f"{ticked} από {total}" if total else "0"
        self.exceptions_button.setText(EXCEPTIONS.format(count=count))

    def _ask_transfer(self, key: str, owner: str) -> bool:
        """Απόφαση 19: πιασμένο χρώμα → μεταφορά από το άλλο σενάριο (με την Αποθήκευση)."""
        return self.page.confirm(
            TRANSFER_TITLE,
            note_text(f"Το χρώμα {color_square(COLOR_TOKENS[key])} το έχει το σενάριο "
                      f"<b>{html.escape(owner)}</b>. "
                      "Να μεταφερθεί εδώ;",
                      f"Το σενάριο {html.escape(owner)} θα μείνει χωρίς γρήγορο κουμπί."),
            TRANSFER, danger=False)

    def edit_exceptions(self) -> None:
        """«Εξαιρέσεις (N από M)…»: η κοινή λίστα περιόδων· εδώ τσεκάρονται όσες ισχύουν."""
        if self.page.on_exceptions is not None:
            self.page.on_exceptions(self)
        else:
            from director.qt_scenario_dialogs import ExceptionsDialog
            dialog = ExceptionsDialog(self.store, self.scenario["name"].strip() or NEW_SCENARIO,
                                      self.scenario["schedule"].get("exceptions", []),
                                      confirm=self.page.confirm, parent=self)
            if self.page.exec_dialog(dialog) == 1:
                self.store.save_exceptions(dialog.entries)
                self.scenario["schedule"]["exceptions"] = dialog.ticked()
        self._exceptions_text()

    def _name_changed(self, text: str) -> None:
        self.scenario["name"] = text
        self.page.set_title(text or NEW_SCENARIO)

    def _rooms_changed(self, *_args) -> None:
        if self.rooms_mode.value == "all":
            self.scenario["rooms"] = None
        else:
            self.scenario["rooms"] = [room for room, b in self.room_buttons.items()
                                      if b.isChecked()]
        self.rooms_box.setVisible(self.scenario["rooms"] is not None)

    def _mode_changed(self, mode: str, initial: bool = False) -> None:
        self.scenario["mode"] = mode
        manual = mode == "manual"
        self.color_label.setVisible(manual)
        self.swatches.setVisible(manual)
        for widget in self.schedule_rows:
            widget.setVisible(not manual)
        if not initial:
            self.render_steps()

    # -- βήματα ------------------------------------------------------------------------------
    def files(self) -> dict:
        return self.store.doc()["files"]

    def render_steps(self) -> None:
        layout = self.steps_layout
        while layout.count() > 1:
            item = layout.takeAt(1)
            _drop(item.widget())
        self.rows: list[StepRow] = []
        self.forms: dict[int, StepForm] = {}
        lines = sv.step_lines(self.steps, self.files(), self.store.sound_seconds(),
                              scheduled=self.scenario["mode"] == "scheduled")
        for line in lines:
            index = line["index"]
            step = self.steps[index]
            opened = step["id"] == self.opened
            row = StepRow(line, opened=opened, editor=self)
            row.clicked.connect(lambda i=index: self.toggle_step(i))
            row.grip.mousePressEvent = lambda e, i=index: self._grip_press(i, e)
            row.grip.mouseReleaseEvent = lambda e, i=index: self._grip_release(i, e)
            layout.addWidget(row)
            self.rows.append(row)
            if opened:
                form = StepForm(self, step, index)
                form.changed.connect(self._step_changed)
                layout.addWidget(form)
                self.forms[index] = form
        add = QPushButton(ADD_STEP)
        add.setObjectName("addDashed")
        add.setIcon(icons.icon("plus", theme.TEXT_MUTED, size=_px(16)))
        add.setCursor(Qt.CursorShape.PointingHandCursor)
        items = []
        for kind in sv.ADD_MENU:
            if kind is None:
                items.append(None)
            else:
                items.append(_action(sv.ADD_LABELS[kind], sv.STEP_ICONS[kind],
                                     lambda k=kind: self.add_step(k)))
        add.setMenu(_menu(add, items))
        self.add_button = add
        layout.addSpacing(_px(6))
        layout.addWidget(add)

    def _step_changed(self) -> None:
        """Μετά από αλλαγή στη φόρμα: ενημέρωση των γραμμών (τίτλοι, διαστήματα, αριθμοί)
        χωρίς να ξαναφτιαχτεί η φόρμα (η εστίαση μένει στο πεδίο)."""
        lines = sv.step_lines(self.steps, self.files(), self.store.sound_seconds(),
                              scheduled=self.scenario["mode"] == "scheduled")
        for row, line in zip(self.rows, lines):
            fresh = StepRow(line, opened=line["index"] in self.forms, editor=self)
            row.title.setText(fresh.title.text())
            fresh.deleteLater()
        QTimer.singleShot(0, self._refresh_numbers)

    def _refresh_numbers(self) -> None:
        lines = sv.step_lines(self.steps, self.files(), self.store.sound_seconds(),
                              scheduled=self.scenario["mode"] == "scheduled")
        for row, line in zip(self.rows, lines):
            row.number.setText(line["number"])
            row.start.setText(line["start"])
            row.span.set_span(line["span"])
            row.line = line

    def toggle_step(self, index: int) -> None:
        step_id = self.steps[index]["id"]
        self.opened = None if self.opened == step_id else step_id
        self.render_steps()

    def add_step(self, kind: str) -> None:
        step = sv.new_step(kind, first=not self.steps)
        if kind in sc.FILE_KINDS:
            path = self.page.choose_open(self, {"audio": AUDIO_FILTER, "image": IMAGE_FILTER,
                                                "anim": ANIM_FILTER}[kind])
            if path is None:
                return
            if not self._attach(step, path):
                return
        self.steps.append(step)
        self.opened = step["id"]
        self.render_steps()

    def _attach(self, step: dict, path: Path) -> bool:
        """Αρχείο στο βήμα (έλεγχος/μετατροπή όπως §3.1). Κινούμενη με ένα καρέ → Εικόνα."""
        kind = sc.FILE_KINDS[step["type"]]
        try:
            sha, entry, note = self.store.add_file(Path(path), kind)
        except (sc.ScenarioError, media.MediaError, OSError) as exc:
            self.page.inform(self, "Το αρχείο δεν προστέθηκε", str(exc))
            return False
        step["file"] = sha
        if entry["kind"] != kind:
            step["type"] = "image" if entry["kind"] == "image" else "anim"
        if not step.get("title"):
            step["title"] = Path(entry["name"]).stem[:sc.MAX_TITLE]
        if note:
            self.page.inform(self, "Το αρχείο προστέθηκε", note)
        return True

    def change_file(self, index: int) -> None:
        step = self.steps[index]
        kind = step["type"]
        path = self.page.choose_open(self, {"audio": AUDIO_FILTER, "image": IMAGE_FILTER,
                                            "anim": ANIM_FILTER}[kind])
        if path is not None and self._attach(step, path):
            self.render_steps()

    def move_step(self, index: int, delta: int) -> None:
        target = index + delta
        if 0 <= target < len(self.steps):
            self.steps.insert(target, self.steps.pop(index))
            self.render_steps()

    def duplicate_step(self, index: int) -> None:
        clone = copy.deepcopy(self.steps[index])
        clone["id"] = sc.new_id(8)
        self.steps.insert(index + 1, clone)
        self.render_steps()

    def delete_step(self, index: int) -> None:
        step = self.steps.pop(index)
        if step["id"] == self.opened:
            self.opened = None
        self.render_steps()

    def _grip_press(self, index: int, event) -> None:
        self._drag = (index, int(event.globalPosition().y()))

    def _grip_release(self, index: int, event) -> None:
        if self._drag is None:
            return
        start, y0 = self._drag
        self._drag = None
        dy = int(event.globalPosition().y()) - y0
        height = max(1, self.rows[0].height() if self.rows else 30)
        delta = int(round(dy / height))
        if delta:
            target = max(0, min(len(self.steps) - 1, start + delta))
            self.steps.insert(target, self.steps.pop(start))
            self.render_steps()

    # -- μεταφορά αρχείου στον επεξεργαστή ---------------------------------------------------
    def dragEnterEvent(self, event) -> None:   # noqa: N802 (Qt)
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:   # noqa: N802 (Qt)
        for url in event.mimeData().urls():
            self.drop_file(Path(url.toLocalFile()))
        event.acceptProposedAction()

    def drop_file(self, path: Path) -> None:
        suffix = path.suffix.lower()
        kind = "audio" if suffix == ".mp3" else "anim" if suffix in (".gif", ".webm") \
            else "image"
        step = sv.new_step(kind, first=not self.steps)
        if self._attach(step, path):
            self.steps.append(step)
            self.opened = step["id"]
            self.render_steps()

    # -- ενέργειες ---------------------------------------------------------------------------
    def listen(self, sha: str | None) -> None:
        path = self.store.file_path(sha) if sha else None
        if path is not None:
            self.page.listen(path)

    def preview(self) -> None:
        if self.page.on_preview is not None:
            self.page.on_preview(self.current(), None)

    def preview_step(self, index: int) -> None:
        if self.page.on_preview is not None:
            self.page.on_preview(self.current(), index)

    def current(self) -> dict:
        data = copy.deepcopy(self.scenario)
        data["name"] = data["name"].strip() or NEW_SCENARIO
        return data

    def dirty(self) -> bool:
        if self.original is None:
            return bool(self.steps or self.scenario["name"].strip())

        def normal(data):
            try:
                return sc.check_scenario(data)
            except sc.ScenarioError:
                return None
        current = copy.deepcopy(self.scenario)
        if current["mode"] == "manual":
            current["schedule"] = None
        return normal(current) != normal(self.original)

    def save(self) -> None:
        data = copy.deepcopy(self.scenario)
        data["name"] = data["name"].strip()
        if not data["name"]:
            return self._error("Δώστε όνομα στο σενάριο.")
        if data["mode"] == "manual":
            data.pop("schedule", None)
        else:
            data["color"] = None
        try:
            saved = self.store.save_scenario(data)
        except sc.ScenarioError as exc:
            return self._error(str(exc))
        self.scenario["id"] = saved["id"]
        self.saved = saved
        self.done.emit(True)

    def _error(self, text: str) -> None:
        self.error = text
        self.error_label.setText(text)


# --- βιβλιοθήκη ----------------------------------------------------------------------------
class LibraryRow(_Clickable):
    def __init__(self, page: "ScenariosPage", row: dict, *, opened: bool):
        super().__init__()
        self.setObjectName("scRow")
        self.row = row
        _repolish(self, open="true" if opened or row["running"] else "false")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(_px(10), _px(7), _px(4), _px(7))
        layout.setSpacing(_px(10))
        paused = row["paused"]
        muted_row = paused or (page.automatic_paused and row["mode"] == "scheduled")
        if row["running"]:
            status = _icon("play", theme.CONNECTED, 14)
        elif row["mode"] == "scheduled":
            status = _icon("logs", theme.CONTROL_BORDER if muted_row else theme.TEXT, 16)
        else:
            status = _icon("stop_fill", theme.TEXT, 10)
        status.setFixedWidth(_px(STATUS_W))
        layout.addWidget(status)
        name = QLabel()
        name.setObjectName("scName")
        _repolish(name, open="true" if opened or row["running"] else "false")
        chip = ""
        if row["color"]:
            chip = (f' <span style="color:{COLOR_TOKENS[row["color"]]}; font-size:80%;">■</span>')
        tone = f"color:{theme.TEXT_MUTED};" if muted_row else ""
        name.setText(f'<span style="{tone}">{html.escape(row["name"])}</span>{chip}')
        name.setMinimumWidth(1)
        name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(name, NAME_STRETCH)
        muted = "scMuted" if muted_row else None
        for text, width, align in ((str(row["steps"]), STEPS_W, "r"),
                                   (row["duration"], DURATION_W, "r")):
            label = _label(text, muted)
            label.setFixedWidth(_px(width))
            label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            layout.addWidget(label)
        layout.addSpacing(_px(6))
        rooms = _label(row["rooms"], muted)
        _flexible(rooms, ROOMS_W)
        rooms.setToolTip(row["rooms_full"])
        layout.addWidget(rooms, ROOMS_STRETCH)
        self.schedule = _label(row["schedule"], "scRunning" if row["running"] else muted)
        _flexible(self.schedule, SCHEDULE_W)
        if row["running"]:
            self.schedule.setCursor(Qt.CursorShape.PointingHandCursor)
            self.schedule.setToolTip("Ζωντανή προβολή")
            self.schedule.mousePressEvent = lambda _e: page.live_view()
        layout.addWidget(self.schedule, SCHEDULE_STRETCH)
        # Διακόπτης «ενεργό» (μόνο τα προγραμματισμένα) και κουμπί ▶ / ■ χωρίς κείμενο.
        action = QWidget()
        action.setFixedWidth(_px(ACTION_W))
        box = QHBoxLayout(action)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(_px(12))
        box.addStretch(1)
        self.toggle = None
        if row["mode"] == "scheduled":
            self.toggle = ToggleSwitch(not paused, "Ενεργό: τρέχει με το πρόγραμμα"
                                       if not paused else "Ανενεργό: δεν τρέχει με το πρόγραμμα")
            self.toggle.clicked.connect(
                lambda on: page.resume(row["id"]) if on else page.ask_pause(row["id"]))
            box.addWidget(self.toggle, 0, Qt.AlignmentFlag.AlignVCenter)
        if row["running"]:
            self.action = _icon_button("stop_fill", theme.LIVE, STOP)
            self.action.clicked.connect(page.ask_stop)
        else:
            self.action = _icon_button("play", theme.PRIMARY, RUN)
            self.action.clicked.connect(lambda: page.run(row["id"]))
            self.action.setEnabled(page.can_run(row))
        box.addWidget(self.action, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(action)
        from director.qt_security import _menu_button
        items = [_action("Προεπισκόπηση", "eye", lambda: page.preview(row["id"])),
                 _action("Επεξεργασία", "edit", lambda: page.edit(row["id"]),
                         enabled=not row["running"])]
        if row["running"]:
            items.insert(0, _action("Ζωντανή προβολή", "eye", page.live_view))
        items += [_action("Διπλότυπο", "copy", lambda: page.duplicate(row["id"])),
                  _action("Εξαγωγή…", "export", lambda: page.export(row["id"])),
                  None,
                  _action("Διαγραφή…", "trash", lambda: page.ask_delete(row["id"]), theme.LIVE,
                          enabled=not row["running"])]
        self.more = _menu_button("Ενέργειες σεναρίου", items)
        layout.addWidget(self.more)


class LibraryView(QWidget):
    def __init__(self, page: "ScenariosPage"):
        super().__init__()
        self.setObjectName("page")
        self.page = page
        self.opened: str | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        body.setObjectName("scenariosBody")
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(0, 0, _px(theme.SCROLL_GAP), 0)
        self.body.setSpacing(_px(theme.CARD_SPACING))
        scroll.setWidget(body)
        outer.addWidget(scroll)
        self.card = QFrame()
        self.card.setObjectName("card")
        self.table = QVBoxLayout(self.card)
        self.table.setContentsMargins(_px(14), _px(10), _px(14), _px(12))
        self.table.setSpacing(0)
        self.body.addWidget(self.card)
        buttons = QHBoxLayout()
        buttons.setSpacing(_px(10))
        self.new_button = QPushButton(NEW_SCENARIO)
        self.new_button.setObjectName("addDashed")
        self.new_button.setIcon(icons.icon("plus", theme.TEXT_MUTED, size=_px(16)))
        self.new_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_button.clicked.connect(lambda: page.edit(None))
        from director.qt_gui import action_button
        self.import_button = action_button(IMPORT, "secondaryAction", "import")
        self.import_button.clicked.connect(page.import_file)
        buttons.addWidget(self.new_button, 1)
        buttons.addWidget(self.import_button)
        self.body.addLayout(buttons)
        self.body.addStretch(1)
        self.rows: list[LibraryRow] = []
        self.signature = None

    def render(self, rows: list[dict], status, force: bool = False) -> None:
        signature = (repr(rows), self.opened, status.phase if status else None,
                     tuple(self.page.missing_cache.items()), self.page.automatic_paused)
        if signature == self.signature and not force:
            return
        self.signature = signature
        layout = self.table
        while layout.count():
            item = layout.takeAt(0)
            _drop(item.widget())
        header = QWidget()
        head = QHBoxLayout(header)
        head.setContentsMargins(_px(10), _px(4), _px(4), _px(8))
        head.setSpacing(_px(10))
        head.addSpacing(_px(STATUS_W))
        for index, (text, width) in enumerate(zip(HEADERS, (None, STEPS_W, DURATION_W,
                                                             ROOMS_W, SCHEDULE_W))):
            label = _label(text, "muted")
            if width is None:
                label.setMinimumWidth(1)
                label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                head.addWidget(label, NAME_STRETCH)
                continue
            if index in (1, 2):
                label.setFixedWidth(_px(width))
                label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                head.addWidget(label)
                continue
            if index == 3:
                head.addSpacing(_px(6))
            _flexible(label, width)
            head.addWidget(label, ROOMS_STRETCH if index == 3 else SCHEDULE_STRETCH)
        if self.page.automatic is None:
            head.addSpacing(_px(ACTION_W + MORE_W + 10))
        else:
            from director.qt_security import _menu_button
            from director.scheduler import PAUSE_AUTOMATIC, RESUME_AUTOMATIC
            paused = self.page.automatic_paused
            head.addSpacing(_px(ACTION_W))
            head.addWidget(_menu_button("Ενέργειες αυτόματων σεναρίων", [
                _action(RESUME_AUTOMATIC if paused else PAUSE_AUTOMATIC,
                        "play" if paused else "pause", self.page.toggle_automatic)]))
        layout.addWidget(header)
        rule = QFrame()
        rule.setFixedHeight(1)
        rule.setStyleSheet(f"background: {theme.CARD_BORDER};")
        layout.addWidget(rule)
        self.rows = []
        if not rows:
            empty = _label("Δεν υπάρχουν ακόμη σενάρια. «Νέο σενάριο» για το πρώτο.", "muted")
            empty.setContentsMargins(_px(10), _px(14), 0, _px(8))
            layout.addWidget(empty)
        previous_mode = None
        for row in rows:
            if previous_mode == "manual" and row["mode"] == "scheduled":
                group = QFrame()
                group.setObjectName("scGroupRule")
                group.setFixedHeight(2)
                layout.addWidget(group)
            previous_mode = row["mode"]
            opened = row["id"] == self.opened or row["running"]
            line = LibraryRow(self.page, row, opened=opened)
            line.clicked.connect(lambda i=row["id"]: self.toggle(i))
            layout.addWidget(line)
            self.rows.append(line)
            missing = self.page.missing_cache.get(row["id"])
            if missing:
                note = QWidget()
                note_layout = QHBoxLayout(note)
                note_layout.setContentsMargins(_px(10 + STATUS_W + 10), _px(2), 0, _px(6))
                note_layout.setSpacing(_px(6))
                note_layout.addWidget(_icon("alert", theme.PENDING, 14))
                note_layout.addWidget(_label(sv.missing_text(missing), "scNote"), 1)
                layout.addWidget(note)
            if opened:
                layout.addWidget(self._steps(row, status))

        if self.page.automatic_paused:
            layout.addWidget(self._paused_banner())

    def _paused_banner(self) -> QWidget:
        banner = QFrame()
        banner.setObjectName("scAutomaticPaused")
        banner.setStyleSheet(f"QFrame#scAutomaticPaused {{background: {theme.PENDING_LIGHT}; "
                             f"border: 1px solid {theme.SCENARIO_RESUME}; border-radius: 6px;}}")
        outer = QVBoxLayout(banner)
        outer.setContentsMargins(_px(4), _px(10), _px(4), _px(10))
        row = QGridLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setHorizontalSpacing(_px(10))
        side = _px(ACTION_W + 26 + 10)
        row.setColumnMinimumWidth(0, side)
        row.setColumnMinimumWidth(2, side)
        label = _label("Τα αυτόματα σενάρια είναι σε παύση")
        label.setWordWrap(True)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(label, 0, 1)
        row.setColumnStretch(1, 1)
        resume = _pill(RESUME, "play", tone="resume")
        resume.setFixedWidth(_px(ACTION_W))
        resume.clicked.connect(self.page.toggle_automatic)
        row.addWidget(resume, 0, 2, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(row)
        return banner

    def _steps(self, row: dict, status) -> QWidget:
        scenario = self.page.store.get(row["id"])
        holder = QWidget()
        outer = QVBoxLayout(holder)
        outer.setContentsMargins(_px(38), _px(4), 0, _px(10))
        box = QFrame()
        box.setObjectName("scSteps")
        inner = QVBoxLayout(box)
        inner.setContentsMargins(_px(8), 0, 0, 2)          # 2 px: η μπλε γραμμή από κάτω
        inner.setSpacing(0)
        lines = sv.step_lines(scenario["steps"], self.page.store.doc()["files"],
                              self.page.store.sound_seconds(),
                              scheduled=scenario["mode"] == "scheduled") if scenario else []
        for line in lines:
            state = "normal"
            if row["running"] and status is not None:
                state = ("past" if line["phase"] < status.phase else
                         "current" if line["phase"] == status.phase else "normal")
            step_row = StepRow(line, opened=False, editor=None, state=state)
            if line is lines[-1]:           # η μπλε γραμμή του πλαισίου κλείνει τη λίστα
                _repolish(step_row, last="true")
            inner.addWidget(step_row)
        if not lines:
            inner.addWidget(_label("Χωρίς βήματα.", "muted"))
        outer.addWidget(box)
        return holder

    def toggle(self, scenario_id: str) -> None:
        self.opened = None if self.opened == scenario_id else scenario_id
        self.page.refresh(force=True)


class ScenariosPage(QStackedWidget):
    """Η σελίδα. ``runner``: director.scenario_runner.ScenarioRunner ή None (χωρίς εκτέλεση)."""

    def __init__(self, store, *, runner=None, rooms: Callable[[], list[str]] = lambda: [],
                 missing: Callable[[dict], list[str]] | None = None,
                 set_title: Callable[[str | None], None] | None = None,
                 dialog_hook: Callable | None = None,
                 choose_open: Callable | None = None, choose_save: Callable | None = None,
                 player=None, on_preview: Callable | None = None,
                 on_live: Callable | None = None, on_exceptions: Callable | None = None,
                 today: Callable[[], date] = date.today, automatic=None):
        super().__init__()
        self.setObjectName("page")
        self.store = store
        self.runner = runner
        self.automatic = automatic
        self.rooms = rooms
        self.missing = missing
        self._set_title = set_title
        self.dialog_hook = dialog_hook
        self._choose_open = choose_open
        self._choose_save = choose_save
        self.player = player
        self.on_preview = on_preview or self.open_preview
        self.on_live = on_live or self.open_live
        self.viewer = None
        self.mixer_factory = None          # δοκιμές: ψεύτικη κάρτα ήχου στην Προεπισκόπηση
        self.on_exceptions = on_exceptions
        self.today = today
        self.missing_cache: dict[str, list[str]] = {}
        self.messages: list[tuple[str, str]] = []
        self.library = LibraryView(self)
        self.addWidget(self.library)
        self.editor: EditorView | None = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(500)
        self.refresh(force=True)

    # -- κοινά ---------------------------------------------------------------------------------
    def set_title(self, name: str | None) -> None:
        if self._set_title is not None:
            self._set_title(name)

    @property
    def automatic_paused(self) -> bool:
        return self.automatic is not None and self.automatic.paused

    def toggle_automatic(self) -> None:
        if self.automatic is not None:
            self.automatic.toggle()
            self.refresh(force=True)

    def status(self):
        return self.runner.status() if self.runner is not None else None

    def refresh(self, force: bool = False) -> None:
        if self.editor is not None and self.currentWidget() is self.editor:
            return
        status = self.status()
        rows = sv.library_rows(self.store, status, today=self.today())
        if self.missing is not None:
            cache = {}
            for row in rows:
                scenario = self.store.get(row["id"])
                if scenario is not None and scenario["steps"]:
                    gone = self.missing(scenario)
                    if gone:
                        cache[row["id"]] = gone
            self.missing_cache = cache
        self.library.render(rows, status, force=force)

    def can_run(self, row: dict) -> bool:
        return self.runner is not None and self.status() is None and not row["empty"]

    def exec_dialog(self, dialog) -> int:
        if self.dialog_hook is not None:
            return self.dialog_hook(dialog)
        return dialog.exec()

    def inform(self, parent, title: str, text: str) -> None:
        from director.qt_maintenance import _Dialog
        dialog = _Dialog(title, parent or self)
        label = QLabel(text)
        label.setWordWrap(True)
        dialog.body.addWidget(label)
        row = QHBoxLayout()
        row.addStretch(1)
        from director.qt_gui import action_button
        ok = action_button("Εντάξει", "primaryAction")
        ok.clicked.connect(dialog.accept)
        row.addWidget(ok)
        dialog.body.addLayout(row)
        self.messages.append((title, text))
        self.exec_dialog(dialog)

    def confirm(self, title: str, text: str, accept: str, *, danger: bool = True) -> bool:
        from director.qt_maintenance import _Dialog
        dialog = _Dialog(title, self)
        label = QLabel(text)
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setWordWrap(True)
        dialog.body.addWidget(label)
        cancel, ok = dialog.footer(accept)
        if danger:
            _repolish(ok)
            ok.setObjectName("dangerAction")
            ok.style().unpolish(ok)
            ok.style().polish(ok)
        cancel.setDefault(True)
        ok.clicked.connect(dialog.accept)
        dialog.confirm_title = title
        return self.exec_dialog(dialog) == 1

    def choose_open(self, parent, filters: str) -> Path | None:
        if self._choose_open is not None:
            return self._choose_open(parent, filters)
        name, _ = QFileDialog.getOpenFileName(parent, "Επιλογή αρχείου", str(Path.home()),
                                              filters)
        return Path(name) if name else None

    def choose_save(self, parent, suggested: str) -> Path | None:
        if self._choose_save is not None:
            return self._choose_save(parent, suggested)
        name, _ = QFileDialog.getSaveFileName(parent, "Εξαγωγή σεναρίου",
                                              str(Path.home() / suggested), EXPORT_FILTER)
        return Path(name) if name else None

    def listen(self, path: Path) -> None:
        if self.player is None:
            from director.sounds_view import LocalPlayer
            self.player = LocalPlayer()
        try:
            self.player.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.player.play(path)
        except Exception as exc:  # noqa: BLE001
            self.inform(self, "Δεν ακούγεται", str(exc))

    # -- ενέργειες βιβλιοθήκης ---------------------------------------------------------------
    def run(self, scenario_id: str) -> None:
        from director.scenario_runner import RunnerError
        try:
            self.runner.start(scenario_id, source="manual")
        except RunnerError as exc:
            self.inform(self, "Το σενάριο δεν ξεκίνησε", str(exc))
        self.refresh(force=True)

    def ask_stop(self) -> None:
        status = self.status()
        if status is None:
            return
        if self.confirm("Διακοπή σεναρίου", stop_text(status.name), STOP):
            self.runner.stop()
        self.refresh(force=True)

    # -- Προεπισκόπηση / Ζωντανή προβολή ---------------------------------------------------
    def _show_viewer(self, viewer) -> None:
        if self.viewer is not None:
            self.viewer.close()
        self.viewer = viewer
        viewer.closed.connect(lambda v=viewer: self._viewer_closed(v))
        viewer.show()
        viewer.raise_()
        viewer.activateWindow()

    def _viewer_closed(self, viewer) -> None:
        if self.viewer is viewer:
            self.viewer = None

    def open_preview(self, scenario: dict, step_index: int | None) -> None:
        from director.qt_scenario_view import ScenarioViewer
        if step_index is None and sc.is_empty(scenario.get("steps") or []):
            self.inform(self, "Προεπισκόπηση", "Το σενάριο δεν έχει βήματα.")
            return
        kind = "preview" if step_index is None else "step"
        self._show_viewer(ScenarioViewer(self.store, kind, scenario=scenario,
                                         step_index=step_index, parent=self.window(),
                                         mixer_factory=self.mixer_factory))

    def open_live(self) -> None:
        from director.qt_scenario_view import ScenarioViewer
        if self.runner is None or self.runner.status() is None:
            return
        if self.viewer is not None and self.viewer.kind == "live" and \
                self.viewer.run_id == self.runner.status().run:
            self.viewer.raise_()
            self.viewer.activateWindow()
            return
        try:
            viewer = ScenarioViewer(self.store, "live", runner=self.runner,
                                    on_stop=self.ask_stop, parent=self.window(),
                                    mixer_factory=self.mixer_factory)
        except ValueError:
            return
        self._show_viewer(viewer)

    def live_view(self) -> None:
        if self.on_live is not None:
            self.on_live()

    def preview(self, scenario_id: str) -> None:
        scenario = self.store.get(scenario_id)
        if scenario is not None and self.on_preview is not None:
            self.on_preview(scenario, None)

    def edit(self, scenario_id: str | None) -> None:
        scenario = self.store.get(scenario_id) if scenario_id else None
        if self.editor is not None:
            self.removeWidget(self.editor)
            self.editor.deleteLater()
        self.editor = EditorView(self, scenario)
        self.editor.done.connect(self._editor_done)
        self.addWidget(self.editor)
        self.setCurrentWidget(self.editor)
        self.set_title(scenario["name"] if scenario else NEW_SCENARIO)

    def shown(self) -> None:
        """Από το μενού: ο τίτλος της τρέχουσας προβολής (ο επεξεργαστής μένει ανοιχτός)."""
        if self.editor is not None and self.currentWidget() is self.editor:
            self.set_title(self.editor.name.text().strip() or NEW_SCENARIO)
        else:
            self.set_title(None)
            self.refresh(force=True)

    def back(self) -> None:
        """Breadcrumb «Σενάρια»: πίσω στη βιβλιοθήκη (με ερώτηση αν υπάρχουν αλλαγές)."""
        if self.editor is not None and self.currentWidget() is self.editor:
            self.editor.done.emit(False)

    def _editor_done(self, saved: bool) -> None:
        editor = self.editor
        if editor is None:
            return
        if not saved and editor.dirty() and not self.confirm(
                "Απόρριψη αλλαγών", "Να απορριφθούν οι αλλαγές στο σενάριο;", "Απόρριψη"):
            return
        if saved:
            self.library.opened = editor.scenario.get("id")
        self.setCurrentWidget(self.library)
        self.removeWidget(editor)
        editor.deleteLater()
        self.editor = None
        self.set_title(None)
        self.refresh(force=True)

    def duplicate(self, scenario_id: str) -> None:
        clone = self.store.duplicate(scenario_id)
        self.library.opened = clone["id"]
        self.refresh(force=True)

    def export(self, scenario_id: str) -> None:
        scenario = self.store.get(scenario_id)
        if scenario is None:
            return
        out = self.choose_save(self, f"{scenario['name']}{EXPORT_EXTENSION}")
        if out is None:
            return
        try:
            self.store.export(scenario_id, out)
        except (sc.ScenarioError, OSError) as exc:
            self.inform(self, "Η εξαγωγή απέτυχε", str(exc))

    def import_file(self) -> None:
        path = self.choose_open(self, EXPORT_FILTER)
        if path is None:
            return
        try:
            scenario = self.store.import_file(path)
        except (sc.ScenarioError, media.MediaError, OSError, ValueError) as exc:
            self.inform(self, "Η εισαγωγή απέτυχε", str(exc))
            return
        self.library.opened = scenario["id"]
        self.refresh(force=True)

    def ask_delete(self, scenario_id: str) -> None:
        scenario = self.store.get(scenario_id)
        if scenario is None:
            return
        if self.confirm("Διαγραφή σεναρίου",
                        f"Να διαγραφεί το σενάριο <b>{html.escape(scenario['name'])}</b>;<br>"
                        "Δεν αναιρείται.", "Διαγραφή"):
            self.store.delete(scenario_id)
            self.refresh(force=True)

    def ask_pause(self, scenario_id: str) -> None:
        from director.qt_scenario_dialogs import PauseDialog
        dialog = PauseDialog(self.store.get(scenario_id), self, today=self.today())
        if self.exec_dialog(dialog) == 1:
            self.store.set_paused(scenario_id, dialog.value())
        self.refresh(force=True)            # «Άκυρο»: ο διακόπτης ξαναγίνεται ενεργός

    def resume(self, scenario_id: str) -> None:
        self.store.set_paused(scenario_id, None)
        self.refresh(force=True)

    def dump(self) -> dict:
        return {"view": "editor" if self.currentWidget() is self.editor else "library",
                "rows": [row.row for row in self.library.rows],
                "opened": self.library.opened, "missing": dict(self.missing_cache)}


__all__ = ["EditorView", "LibraryView", "ScenariosPage", "PAGE_TITLE"]
