"""Κεντρική οθόνη Director σε PySide6 (docs/ui-design.md, docs/ui-style.md).

Μόνο εμφάνιση και σύνδεση σημάτων. Η συμπεριφορά βρίσκεται στο
`director/gui.py` (χωρίς Qt) και τα χρώματα στο `shared/ui/theme.py`.
Τα widgets ενημερώνονται μόνο από το GUI thread, με QTimer.
"""
from __future__ import annotations

import html
import json
import math
from pathlib import Path
import socket
import threading
import time
from collections.abc import Callable
from shared.room_names import short_room

from PySide6.QtCore import (QElapsedTimer, QPointF, QRectF, QSize, Qt, QTimer,
                            QVariantAnimation)
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (QAbstractButton, QApplication, QButtonGroup, QCheckBox,
                               QFrame, QGridLayout, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
                               QPushButton, QRadioButton, QScrollArea, QSizePolicy,
                               QStackedWidget, QSystemTrayIcon, QToolButton, QVBoxLayout, QWidget)

from director.broadcast import AudioBroadcaster, MAX_CLIENTS
from director.chimes import PHASE_END, PHASE_IDLE, PHASE_START
from director.gui import (MODE_ALL, MODE_ROOMS, DirectorMicrophone, choose_targets,
                          meter_fraction, room_grid_shape,
                          room_states)
from shared.discovery import BeaconWatcher, director_id
from director.manager_state import (load as load_manager_state,
                                    path_for as manager_state_path)
from director.serving import ServingController, SocketServingService
import uuid
from shared.ui import app_id, icons, theme
from shared.ui.app_id import set_app_id
from shared.ui.style import app_style

WINDOW_TITLE = "School Intercom — Manager"   # 5C2 (Client: «— αίθουσα · PC»)
#: Υπότιτλος κάτω από το «School Intercom» στην αριστερή μπάρα (ο Client: «Client»).
BRAND_SUB = "Manager"
PAGE_TITLE = "Κεντρική λειτουργία"
REFRESH_MS = 100
NOTICE_SECONDS = 4.0

HINT_IDLE = "Πατήστε για έναρξη"
HINT_LIVE = "Πατήστε για λήξη"
HINT_LIVE_MUTED = "Σίγαση · πατήστε για λήξη"
LIVE_BADGE = "Live"
HINT_MUTED = "Σίγαση ενεργή · άρση σίγασης για έναρξη"
HINT_PREVIEW = "Προεπισκόπηση · δεν μεταδίδεται"
#: Α2 (εγκεκριμένο mockup zontani-anakoinosi/m-chime, m-ending).
HINT_CHIME_START = "Ήχος έναρξης… περιμένετε"
HINT_CHIME_END = "Ήχος λήξης…"

# Μενού: (κλειδί εικονιδίου, κείμενο), σειρά ui-style.md §4.
# Υλοποιημένες: Κεντρική και Ασφάλεια (η δεύτερη μόνο όταν δοθεί μοντέλο ασφάλειας).
NAV_ITEMS = [
    ("home", "Κεντρική"),
    ("rooms", "Αίθουσες"),
    ("scenarios", "Σενάρια"),
    ("messages", "Μηνύματα"),      # docs/anafores.md §7 (18/12/2026)· κρύβεται όταν είναι ανενεργά
    ("logs", "Ιστορικό"),
    ("security", "Ασφάλεια"),
    ("settings", "Ρυθμίσεις"),
]
#: Η σελίδα «Ασφάλεια» διαβάζει μητρώο/αιτήματα το πολύ τόσο συχνά.
SECURITY_REFRESH_SECONDS = 1.0
#: Ρόλος/εξυπηρέτηση/άλλοι Managers (επάνω μπάρα και ειδοποιήσεις) το πολύ τόσο συχνά.
ROLE_REFRESH_SECONDS = 0.5
TEXT_CLEAR_ROOMS = "Καθαρισμός"
#: Επιβεβαίωση ακρόασης (docs/anafores.md §7.1, mockup v6/v7, αποφάσεις 9–10/12/2026).
TEXT_CONFIRM_ACTION = "Ζήτα επιβεβαίωση ακρόασης"
TEXT_CONFIRM_SUMMARY = "Άκουσαν την ανακοίνωση"
TEXT_CONFIRM_WAITING = "μετά το τέλος"
CONFIRM_NONE_COLOR = theme.SCENARIO_STEP  # γκρι «—» χωρίς απάντηση
#: 4.3C2: ειδοποιήσεις «γεμάτος» / ίδια ταυτότητα.
CAPACITY_REFRESH_SECONDS = 1.0


_metrics = theme.metrics_for(None)
_ui_scale = theme.UI_SCALE_DEFAULT


def px(mockup_px: float) -> int:
    """Διάσταση του mockup στην κλίμακα της εφαρμογής (βλ. theme.Metrics)."""
    return _metrics.px(mockup_px)


def fit_tab_text(button: QPushButton) -> None:
    """Tab/κουμπί εναλλαγής (#tab): πλάτος για το **έντονο** κείμενο της επιλεγμένης
    κατάστασης. Το Qt μετρά το sizeHint με την κανονική γραμματοσειρά, οπότε στα Windows
    (Segoe UI, πιο φαρδιά σε έντονα) η επιλεγμένη λέξη κοβόταν αριστερά-δεξιά."""
    button.ensurePolished()
    bold = QFont(button.font())
    bold.setWeight(QFont.Weight.DemiBold)
    text = QFontMetrics(bold).horizontalAdvance(button.text())
    # padding 16 + περίγραμμα 1 κάθε πλευρά (theme #tab) και μικρό περιθώριο.
    button.setMinimumWidth(text + 2 * px(16) + 2 + px(4))


def _repolish(widget: QWidget, **properties) -> None:
    changed = False
    for name, value in properties.items():
        if widget.property(name) != value:
            widget.setProperty(name, value)
            changed = True
    if changed:
        widget.style().unpolish(widget)
        widget.style().polish(widget)


class AnnounceButton(QAbstractButton):
    """Μεγάλος κυκλικός διακόπτης ανακοίνωσης (ui-style.md §4)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.RING = px(theme.ANNOUNCE_RING)
        self.CIRCLE = px(theme.ANNOUNCE_CIRCLE)
        self.WAVE_PEN = px(theme.WAVE_WIDTH)
        self.live = False
        self.muted = False
        #: Α2: παίζει ήχος έναρξης/λήξης (χωρίς κύματα)· στη λήξη ο κύκλος είναι απαλός κόκκινος.
        self.chiming = False
        self.ending = False
        # 0 = σταθερό δαχτυλίδι, 1 = κύματα· ενδιάμεσες τιμές στη μετάβαση.
        self.waves_mix = 0.0
        self._mix_anim = QVariantAnimation(self)
        self._mix_anim.setDuration(theme.WAVE_FADE_MS)
        self._mix_anim.valueChanged.connect(self._set_mix)
        self._mix_anim.finished.connect(self._mix_finished)
        self._clock = QElapsedTimer()
        self._frame = QTimer(self)
        self._frame.setInterval(theme.WAVE_FRAME_MS)
        self._frame.timeout.connect(self.update)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # Χώρος δεσμευμένος για το μέγιστο κύμα, ώστε η διάταξη να μη μετακινείται.
        wave_max = math.ceil(self.CIRCLE * theme.WAVE_SCALE) + self.WAVE_PEN
        side = max(self.RING, wave_max) + 4
        self.setFixedSize(side, side)
        self.setAccessibleName("Ανακοίνωση")

    def set_live(self, live: bool) -> None:
        if live != self.live:
            self.live = live
            self._update_waves()
            self.update()

    def set_chime(self, chiming: bool, ending: bool = False) -> None:
        if (chiming, ending) != (self.chiming, self.ending):
            self.chiming, self.ending = chiming, ending
            self._update_waves()
            self.update()

    def set_muted(self, muted: bool) -> None:
        """Σίγαση: λευκό μικρόφωνο με διαγώνια γραμμή (ui-style.md §4)."""
        if muted != self.muted:
            self.muted = muted
            self._update_waves()
            self.update()

    def waves_wanted(self) -> bool:
        """Κύματα μόνο σε ζωντανή ανακοίνωση χωρίς σίγαση (ui-style.md §4)."""
        return self.live and not self.muted and not self.chiming and self.isEnabled()

    def waves_running(self) -> bool:
        return self._frame.isActive()

    def _update_waves(self) -> None:
        target = 1.0 if self.waves_wanted() else 0.0
        current_end = self._mix_anim.endValue()
        if self._mix_anim.state() == QVariantAnimation.State.Running:
            if current_end == target:
                return
            self._mix_anim.stop()
        elif self.waves_mix == target:
            return
        if target and not self._frame.isActive():
            self._clock.start()
            self._frame.start()
        self._mix_anim.setStartValue(self.waves_mix)
        self._mix_anim.setEndValue(target)
        self._mix_anim.start()

    def _set_mix(self, value) -> None:
        self.waves_mix = float(value)
        self.update()

    def _mix_finished(self) -> None:
        if self.waves_mix <= 0.0:
            self._frame.stop()
            self.update()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == event.Type.EnabledChange:
            self._update_waves()

    def hideEvent(self, event) -> None:
        self._frame.stop()
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.waves_mix > 0.0 and not self._frame.isActive():
            self._clock.start()
            self._frame.start()

    def sizeHint(self) -> QSize:
        return self.size()

    def wave_states(self, elapsed_ms: int) -> list[tuple[float, float]]:
        """(ακτίνα, opacity) κάθε ενεργού κύματος μετά από elapsed_ms."""
        start = self.CIRCLE / 2
        grow = self.CIRCLE * theme.WAVE_SCALE / 2 - start
        waves = []
        for index in range(theme.WAVE_COUNT):
            local = elapsed_ms - index * theme.WAVE_DELAY_MS
            if local < 0:
                continue
            progress = (local % theme.WAVE_PERIOD_MS) / theme.WAVE_PERIOD_MS
            eased = 1 - (1 - progress) ** 3          # ease-out
            waves.append((start + grow * eased, theme.WAVE_OPACITY * (1 - eased)))
        return waves

    def paintEvent(self, _event) -> None:
        if not self.isEnabled():
            fill, ring = theme.DISABLED_FILL, theme.DISABLED_RING
        elif self.live:
            fill = theme.LIVE_ENDING if self.ending else theme.LIVE
            ring = theme.LIVE_LIGHT
        else:
            fill, ring = theme.PRIMARY, theme.PRIMARY_LIGHT
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        center = QPointF(self.width() / 2, self.height() / 2)
        mix = self.waves_mix
        if mix < 1.0:
            ring_color = QColor(ring)
            ring_color.setAlphaF(1.0 - mix)
            painter.setBrush(ring_color)
            painter.drawEllipse(center, self.RING / 2, self.RING / 2)
        if mix > 0.0 and self._frame.isActive():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for radius, opacity in self.wave_states(self._clock.elapsed()):
                color = QColor(theme.LIVE)
                color.setAlphaF(opacity * mix)
                painter.setPen(QPen(color, self.WAVE_PEN))
                painter.drawEllipse(center, radius, radius)
            painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(fill))
        painter.drawEllipse(center, self.CIRCLE / 2, self.CIRCLE / 2)
        size = px(theme.ANNOUNCE_ICON)
        icons.render(painter, "mic_off" if self.muted else "mic", theme.WHITE,
                     QRectF(center.x() - size / 2, center.y() - size / 2, size, size), 2.2)
        painter.end()


class LevelMeter(QWidget):
    """Σειρά στρογγυλεμένων τμημάτων· ενεργά σε `online`."""

    SEGMENTS = 12

    def __init__(self, parent=None):
        super().__init__(parent)
        self.GAP = px(theme.METER_GAP)
        self.BAR = px(theme.METER_BAR)
        self.fraction = 0.0
        self.setFixedHeight(self.BAR)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_fraction(self, fraction: float) -> None:
        fraction = max(0.0, min(1.0, fraction))
        if abs(fraction - self.fraction) > 1e-3:
            self.fraction = fraction
            self.update()

    def lit_segments(self) -> int:
        return round(self.fraction * self.SEGMENTS)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        width = (self.width() - self.GAP * (self.SEGMENTS - 1)) / self.SEGMENTS
        lit = self.lit_segments()
        for index in range(self.SEGMENTS):
            painter.setBrush(QColor(theme.METER_ON if index < lit else theme.METER_OFF))
            x = index * (width + self.GAP)
            painter.drawRoundedRect(QRectF(x, 0, width, self.BAR), self.BAR / 2, self.BAR / 2)
        painter.end()


class StatusDot(QWidget):
    """Γεμάτη κουκκίδα (●) ή, με ``hollow``, κύκλος (○) για «Χωρίς εξυπηρέτηση»."""

    def __init__(self, color: str, size: int | None = None, parent=None):
        super().__init__(parent)
        size = size or px(theme.DOT)
        self.color = color
        self.hollow = False
        self.setFixedSize(size, size)

    def set_color(self, color: str, *, hollow: bool = False) -> None:
        if color != self.color or hollow != self.hollow:
            self.color = color
            self.hollow = hollow
            self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.hollow:
            width = max(1.0, self.width() / 6)
            painter.setPen(QPen(QColor(self.color), width))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QRectF(self.rect()).adjusted(width / 2, width / 2,
                                                             -width / 2, -width / 2))
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(self.color))
            painter.drawEllipse(self.rect())
        painter.end()


class ElidedLabel(QLabel):
    """Κείμενο που κόβεται με «…» όταν δεν χωρά στο πλάτος (tooltip το πλήρες)."""

    def __init__(self, text: str, parent=None, *, tooltip: str | None = None):
        super().__init__(text, parent)
        self.full_text = text
        self.setToolTip(tooltip or text)
        self.setMinimumWidth(1)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._elide()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() in (event.Type.FontChange, event.Type.StyleChange):
            self._elide()

    def _elide(self) -> None:
        text = self.fontMetrics().elidedText(
            self.full_text, Qt.TextElideMode.ElideRight, self.contentsRect().width())
        if text != self.text():
            self.setText(text)

    def sizeHint(self) -> QSize:
        hint = super().sizeHint()
        return QSize(self.fontMetrics().horizontalAdvance(self.full_text) + 2, hint.height())


class RoomRow(QWidget):
    """Γραμμή αίθουσας ~30px: checkbox, όνομα, κουκκίδα κατάστασης δεξιά."""

    def __init__(self, room: str, on_toggled: Callable[[str, bool], None], parent=None):
        super().__init__(parent)
        self.room = room
        self.setObjectName("roomRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(px(theme.ROW_HEIGHT))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(px(2), 0, px(2), 0)
        layout.setSpacing(px(9))
        self.checkbox = QCheckBox()
        self.checkbox.setFixedWidth(px(18))  # χωρίς κείμενο: όχι κενό spacing
        self.checkbox.setAccessibleName(room)
        # Το όνομα κόβεται με «…» μόνο όταν φτάνει στην κουκκίδα (ui-style.md §5).
        # 5C2: «Γ1» για την τρέχουσα σχολική χρονιά· το πλήρες όνομα στο tooltip.
        self.label = ElidedLabel(short_room(room), tooltip=room)
        self.label.setObjectName("roomName")
        self.dot = StatusDot(theme.ROOM_DOT_OFFLINE)
        # Επιβεβαίωση ακρόασης: μπλε ✓ (Ναι) ή γκρι «—» (χωρίς απάντηση) πριν από την κουκκίδα.
        self.mark = QLabel()
        self.mark.setFixedWidth(px(18))
        self.mark.setVisible(False)  # χωρίς σημάδι το όνομα κρατά όλο το πλάτος
        self.mark_kind: str | None = None
        layout.addWidget(self.checkbox)
        layout.addWidget(self.label, 1)
        layout.addWidget(self.mark)
        layout.addWidget(self.dot)
        self.checkbox.toggled.connect(lambda checked: on_toggled(room, checked))

    def mousePressEvent(self, event) -> None:
        if self.checkbox.isEnabled() and event.button() == Qt.MouseButton.LeftButton:
            self.checkbox.toggle()
        super().mousePressEvent(event)

    def set_state(self, *, checked: bool, online: bool, enabled: bool) -> None:
        if self.checkbox.isChecked() != checked:
            self.checkbox.blockSignals(True)
            self.checkbox.setChecked(checked)
            self.checkbox.blockSignals(False)
        self.checkbox.setEnabled(enabled)
        self.dot.set_color(theme.ROOM_DOT_ONLINE if online else theme.ROOM_DOT_OFFLINE)
        self.dot.setToolTip("Online" if online else "Κανένας Client online")

    def set_mark(self, kind: str | None, tip: str = "") -> None:
        """``"yes"`` → μπλε ✓, ``"none"`` → γκρι «—», None → τίποτα."""
        if kind != self.mark_kind:
            self.mark_kind = kind
            if kind == "yes":
                self.mark.setPixmap(icons.pixmap("check", theme.PRIMARY, px(18),
                                                 stroke_width=2.6))
            elif kind == "none":
                self.mark.setPixmap(icons.pixmap("minus", CONFIRM_NONE_COLOR, px(18),
                                                 stroke_width=2.0))
            else:
                self.mark.clear()
            self.mark.setVisible(kind is not None)
        self.mark.setToolTip(tip if kind else "")


class _ResizeNotifier(QWidget):
    def __init__(self, on_resize: Callable[[], None], parent=None):
        super().__init__(parent)
        self._on_resize = on_resize

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._on_resize()


class SplitHandle(QWidget):
    """Λαβή ανάμεσα σε δύο στήλες σελίδας (απόφαση χρήστη 22/11/2026, ui-style.md §2).

    Πιάνει το κενό ανάμεσα στις στήλες· τρεις κάθετες τελείες στο κέντρο. Το
    `on_drag` παίρνει τη μετακίνηση από την αρχή του συρσίματος (θετική = δεξιά),
    διπλό κλικ επαναφέρει την προεπιλογή. Κοινή για Κεντρική και Ασφάλεια.
    """

    def __init__(self, on_drag: Callable[[int], None], on_release: Callable[[], None],
                 on_reset: Callable[[], None], *, width: int, tooltip: str, parent=None):
        super().__init__(parent)
        self.setObjectName("splitHandle")
        self._on_drag, self._on_release, self._on_reset = on_drag, on_release, on_reset
        self._start: float | None = None
        self._hover = False
        self.setFixedWidth(width)
        self.setCursor(Qt.CursorShape.SplitHCursor)
        self.setToolTip(tooltip)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def enterEvent(self, event) -> None:
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._start = event.globalPosition().x()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._start is not None:
            self._on_drag(round(event.globalPosition().x() - self._start))
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._start is not None:
            self._start = None
            self._on_release()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        self._start = None
        self._on_reset()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.TEXT_MUTED if self._hover else theme.CONTROL_BORDER))
        radius = max(1.5, px(theme.SPLIT_DOT) / 2)
        gap = px(theme.SPLIT_DOT_GAP)
        # Στο κέντρο του ορατού τμήματος (η λαβή μπορεί να είναι ψηλότερη από την
        # οθόνη σε σελίδα με κύλιση· η σελίδα καλεί update() όταν κυλά).
        visible = self.visibleRegion().boundingRect()
        if visible.isEmpty():
            visible = self.rect()
        cx, cy = self.width() / 2, visible.center().y()
        for offset in (-gap, 0, gap):
            painter.drawEllipse(QPointF(cx, cy + offset), radius, radius)
        painter.end()


# Πλάτη σε px του mockup (ανεξάρτητα από την κλίμακα γραμματοσειράς).
LAYOUT_KEYS = ("rooms_extra_width", "security_left_width")


def load_layout_settings(path: Path | None) -> dict:
    """Ρυθμίσεις εμφάνισης παραθύρου (π.χ. πλάτος αιθουσών)· άγνωστο αρχείο = προεπιλογές."""
    if path is None:
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict) or data.get("version") != 1:
        return {}
    result = {}
    for key in LAYOUT_KEYS:
        value = data.get(key)
        if type(value) in (int, float) and 0 <= value <= 10000:
            result[key] = float(value)
    scale = data.get("ui_scale")
    if type(scale) is int and scale in theme.UI_SCALES:
        result["ui_scale"] = scale
    if type(data.get("sounds_local")) is bool:      # Α2: ήχοι ανακοίνωσης και εδώ
        result["sounds_local"] = data["sounds_local"]
    if type(data.get("close_to_tray")) is bool:
        result["close_to_tray"] = data["close_to_tray"]
    if type(data.get("messages_enabled")) is bool:  # Ρυθμίσεις → Εμφάνιση → «Μηνύματα»
        result["messages_enabled"] = data["messages_enabled"]
    return result


def load_ui_scale(path: Path | None) -> int:
    """Κλίμακα περιβάλλοντος (%) από το director-gui.json· αλλιώς η προεπιλογή του
    συστήματος (90% στα Windows, 100% αλλού)."""
    return load_layout_settings(path).get("ui_scale", theme.default_ui_scale())


def gui_settings_path(args) -> Path | None:
    """director-gui.json δίπλα στο μητρώο (π.χ. ~/.school-intercom/director-gui.json)."""
    registry_file = getattr(args, "registry_file", None)
    return (Path(registry_file).with_name("director-gui.json")
            if registry_file is not None else None)


def save_layout_settings(path: Path | None, settings: dict) -> None:
    """Γράφει τις τιμές που δόθηκαν, κρατώντας τις υπόλοιπες του αρχείου."""
    if path is None:
        return
    path = Path(path)
    merged = {**load_layout_settings(path), **settings}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps({"version": 1, **merged}), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass  # η εμφάνιση δεν σταματά τον Director


def _card(title: QWidget | str) -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("card")
    layout = QVBoxLayout(card)
    pad = px(theme.CARD_PADDING)
    layout.setContentsMargins(pad + px(2), pad, pad + px(2), pad)
    layout.setSpacing(px(8))
    if isinstance(title, str):
        label = QLabel(title)
        label.setObjectName("cardTitle")
        layout.addWidget(label)
    else:
        layout.addWidget(title)
    return card, layout


def action_button(text: str, kind: str, icon: str | None = None,
                  color: str | None = None, stroke: float = 2.0) -> QPushButton:
    """Ορθογώνιο κουμπί ενέργειας (ui-style.md §8): primaryAction (γεμάτο primary),
    secondaryAction (λευκό), dangerAction (γεμάτο live), deny (κάδος). Εικονίδιο 18px."""
    button = QPushButton(text)
    button.setObjectName(kind)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if icon:
        button.setIcon(icons.icon(icon, color or theme.TEXT, disabled_color=theme.TEXT_MUTED,
                                  size=px(theme.ICON), stroke_width=stroke))
        button.setIconSize(QSize(px(theme.ICON), px(theme.ICON)))
    return button


class NoticeBar(QFrame):
    """Ειδοποίηση κάτω από τον τίτλο σελίδας (4.2D2, απόφαση χρήστη 23/11/2026).

    ``kind``: "info" (μπλε, π.χ. μετά από επαναφορά) ή "alarm" (κόκκινη: δεύτερος
    Manager, νεότερο μητρώο). Εικονίδιο αριστερά, κείμενο (rich text) και κουμπιά δεξιά.
    """

    def __init__(self, kind: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.setObjectName("alarmBar" if kind == "alarm" else "infoBar")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(px(16), px(9), px(14), px(9))
        layout.setSpacing(px(14))
        color = theme.LIVE if kind == "alarm" else theme.PRIMARY
        self.icon = QLabel()
        self.icon.setPixmap(icons.pixmap("alert" if kind == "alarm" else "info", color,
                                         px(20), stroke_width=2.0))
        self.icon.setStyleSheet("background: transparent;")
        self.text = QLabel()
        self.text.setObjectName("barText")
        self.text.setTextFormat(Qt.TextFormat.RichText)
        self.text.setWordWrap(True)
        self.text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self.text, 1)
        self.buttons: list[QPushButton] = []
        self.hide()

    def add_button(self, button: QPushButton) -> QPushButton:
        self.layout().addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.buttons.append(button)
        return button

    def set_text(self, text: str) -> None:
        if text != self.text.text():
            self.text.setText(text)


class DirectorWindow(QMainWindow):
    def __init__(self, broadcaster, microphone: DirectorMicrophone, *,
                 server_up: Callable[[], bool] = lambda: True,
                 clock: Callable[[], float] = time.monotonic,
                 security=None, security_options: dict | None = None,
                 layout_settings: Path | None = None,
                 maintenance=None, maintenance_options: dict | None = None,
                 role=None, role_options: dict | None = None,
                 updates=None, updates_options: dict | None = None,
                 sounds=None, sounds_options: dict | None = None,
                 announcement_log=None, scenarios: dict | None = None,
                 confirm=None, messages=None, messages_options: dict | None = None):
        super().__init__()
        # Μηνύματα (director.messages_store.MessagesStore)· None = χωρίς σελίδα και διακόπτη.
        self.messages = messages
        self.messages_page = None
        self._messages_options = dict(messages_options or {})
        self.messages_enabled = (messages is not None and messages.exists()
                                 and load_layout_settings(layout_settings).get(
                                     "messages_enabled", False))
        # Σενάρια: {"store", "runner", "missing", ...} (ScenariosPage)· None = χωρίς σελίδα.
        self.scenarios = scenarios
        self.scenarios_page = None
        # Α4: Ιστορικό (director.announcement_log.AnnouncementLog)· None = χωρίς σελίδα.
        self.announcement_log = announcement_log
        self.logs_page = None
        self._text_phase = None
        # 5B3: Ρυθμίσεις → «Ενημερώσεις» (director.updates_view.UpdatesModel)· None = χωρίς tab.
        self.updates = updates
        # Α1: Ρυθμίσεις → «Ήχοι» (director.sounds_view.SoundsModel)· None = χωρίς tab.
        self.sounds = sounds
        self._sounds_options = dict(sounds_options or {})
        self._updates_options = dict(updates_options or {})
        # Κύριος/Εφεδρικός (director.security.RoleModel)· None = χωρίς μητρώο (δοκιμές).
        self.role = role
        self.role_status = None
        self._role_refreshed = -math.inf
        self._role_options = dict(role_options or {})
        self.role_actions = None
        # Επιπλέον πλάτος αιθουσών από τη λαβή, σε px του mockup (ανεξάρτητο κλίμακας).
        self._layout_settings = layout_settings
        self.tray = None
        self._rooms_extra = load_layout_settings(layout_settings).get("rooms_extra_width", 0.0)
        self._rooms_extra_max = 0
        self._drag_start_extra: int | None = None
        self._layout_pending = False
        self.broadcaster = broadcaster
        self.accounts = None
        if self.messages is not None and hasattr(broadcaster, "join_hooks"):
            from director.accounts import Accounts
            registry = getattr(getattr(security, "trust", None), "registry", None)
            self.accounts = Accounts(self.messages, broadcaster, enabled=lambda: self.messages_enabled,
                                     approved=lambda cid: registry is None or registry.approved_entry(cid) is not None)

        self.security = security
        self.security_page = None
        #: Σελίδα «Αίθουσες»: οι εγγεγραμμένοι υπολογιστές (απόφαση χρήστη 3/12/2026).
        self.rooms_page = None
        self._security_options = security_options or {}
        # Ρυθμίσεις → Συντήρηση και tab «Πιστοποιητικά» (director/maintenance.py).
        self.maintenance = maintenance
        self.settings_page = None
        self._maintenance_options = dict(maintenance_options or {})
        self.restore_succeeded: bool | None = None
        self._security_refreshed = -math.inf
        self.mic = microphone
        self.server_up = server_up
        self.clock = clock
        self.mode = MODE_ALL
        self.checked: set[str] = set()
        self.rooms: list[tuple[str, bool]] = []
        self.room_rows: dict[str, RoomRow] = {}
        self._room_rows_per_column: int | None = None
        self._room_columns = 0
        self._room_shape: tuple[int, int] | None = None
        self.page: QWidget | None = None
        self.notice: tuple[str, float] | None = None
        self._capacity_refreshed = -math.inf
        # Επιβεβαίωση ακρόασης (director.confirm.ConfirmRequests): στέλνεται μετά το τέλος
        # ανακοίνωσης που είναι σε εξέλιξη· τα ✓ φεύγουν με νέα ανακοίνωση.
        if confirm is None:
            from director.confirm import ConfirmRequests
            confirm = ConfirmRequests(broadcaster, log=announcement_log,
                                      busy=self._announcement_busy)
        self.confirm = confirm

        self.setWindowTitle(WINDOW_TITLE)
        self.setWindowIcon(icons.app_icon())
        self._fit_to_screen(QSize(px(960), px(680)), QSize(px(860), px(600)))

        root = QWidget()
        root.setObjectName("page")
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_sidebar())
        outer.addWidget(self._build_content(), 1)

        self.set_close_to_tray(load_layout_settings(layout_settings).get("close_to_tray", False))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(REFRESH_MS)
        self.refresh()

    def _fit_to_screen(self, size: QSize, minimum: QSize) -> None:
        """Με μεγάλη γραμματοσειρά σε οθόνη 1366×768 το παράθυρο πρέπει να χωρά."""
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry().size()
            minimum = minimum.boundedTo(available)
            size = size.boundedTo(available)
        self.setMinimumSize(minimum)
        self.resize(size)

    # --- κατασκευή ---------------------------------------------------------
    def _build_sidebar(self) -> QWidget:
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(px(theme.SIDEBAR_WIDTH))
        outer = QVBoxLayout(sidebar)
        # Τα γρήγορα κουμπιά σεναρίων έχουν δακτύλιο έξω από το σώμα τους: πιάνουν και μέρος
        # του περιθωρίου, ώστε το σώμα τους να ευθυγραμμίζεται με τα στοιχεία του μενού.
        ring = 4 if self.scenarios is not None else 0
        outer.setContentsMargins(px(10) - px(ring), px(14), px(10) - px(ring), px(14))
        outer.setSpacing(0)
        layout = QVBoxLayout()
        layout.setContentsMargins(px(ring), 0, px(ring), 0)
        layout.setSpacing(px(theme.NAV_SPACING))
        outer.addLayout(layout, 1)

        brand = QHBoxLayout()
        brand.setContentsMargins(px(4), px(2), px(4), px(14))
        brand.setSpacing(px(8))
        logo = QLabel()
        logo.setPixmap(icons.app_pixmap(px(theme.BRAND_ICON)))
        names = QVBoxLayout()
        names.setSpacing(0)
        name = QLabel("School Intercom")
        name.setObjectName("brand")
        self.brand_sub = QLabel(BRAND_SUB)
        self.brand_sub.setObjectName("brandSub")
        names.addWidget(name)
        names.addWidget(self.brand_sub)
        brand.addWidget(logo, 0, Qt.AlignmentFlag.AlignVCenter)
        brand.addLayout(names, 1)
        layout.addLayout(brand)

        self.nav_buttons: dict[str, QPushButton] = {}
        for key, text in NAV_ITEMS:
            button = QPushButton(text)
            button.setObjectName("navItem")
            button.setCheckable(True)
            button.setIcon(icons.icon(key, theme.TEXT, selected_color=theme.PRIMARY,
                                      disabled_color=theme.TEXT_MUTED, size=px(theme.ICON)))
            button.setIconSize(QSize(px(theme.ICON), px(theme.ICON)))
            if (key == "home" or (key in ("security", "rooms") and self.security is not None)
                    or (key == "logs" and self.announcement_log is not None)
                    or (key == "scenarios" and self.scenarios is not None)
                    or (key == "messages" and self.messages is not None)
                    or (key == "settings" and self.maintenance is not None)):
                button.setChecked(key == "home")
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.clicked.connect(lambda _=False, k=key: self.show_page(k))
            else:
                # Χωρίς προσποίηση μη διαθέσιμων λειτουργιών (ui-design.md).
                button.setEnabled(False)
                button.setToolTip("Δεν είναι ακόμη διαθέσιμο")
            self.nav_buttons[key] = button
            if key == "messages":
                button.setVisible(self.messages_enabled)
            layout.addWidget(button)
        layout.addStretch(1)
        self.quick_bar = None
        if self.scenarios is not None:
            # Γρήγορα κουμπιά σεναρίων στο κάτω μέρος, σε όλες τις σελίδες (grigora-koumpia/v4).
            from director.qt_scenario_home import QuickBar
            self.quick_bar = QuickBar(self.scenarios["store"], self.scenarios.get("runner"),
                                      confirm_run=self.run_quick, confirm_stop=self.stop_scenario)
            outer.addWidget(self.quick_bar)
        return sidebar

    # --- Σενάρια έξω από τη σελίδα τους (μέρος 7) ----------------------------
    def scenario_status(self):
        runner = (self.scenarios or {}).get("runner")
        return runner.status() if runner is not None else None

    def open_live_view(self) -> None:
        if self.scenarios_page is not None:
            self.scenarios_page.live_view()

    def run_quick(self, scenario: dict, summary: str, color: str) -> None:
        """Γρήγορο κουμπί: επιβεβαίωση «Εκτέλεση σεναρίου» και εκκίνηση (πηγή «quick»)."""
        from director.qt_scenario_home import RunDialog
        from director.scenario_runner import RunnerError
        page = self.scenarios_page
        dialog = RunDialog(scenario, summary, color, self)
        if page.exec_dialog(dialog) != 1:
            return
        try:
            page.runner.start(scenario["id"], source="quick")
        except RunnerError as exc:
            page.inform(self, "Το σενάριο δεν ξεκίνησε", str(exc))
        self.refresh_scenario()
        page.refresh(force=True)

    def _scenarios_room_renamed(self, old: str, new: str) -> None:
        count = self.scenarios["store"].rename_room(old, new)
        if count and self.scenarios_page is not None:
            self.scenarios_page.refresh(force=True)

    def stop_scenario(self) -> None:
        if self.scenarios_page is not None:
            self.scenarios_page.ask_stop()
        self.refresh_scenario()

    def refresh_scenario(self) -> None:
        status = self.scenario_status()
        if self.scenario_chip is not None:
            self.scenario_chip.set_status(status)          # σε όλες τις σελίδες (§12.24)
        if self.quick_bar is not None:
            self.quick_bar.refresh(force=False)
        if hasattr(self, "text_box"):
            self.text_box.set_unavailable(status is not None)

    def _build_content(self) -> QWidget:
        """Κοινή κεφαλίδα (τίτλος, «● Συνδεδεμένος») και οι σελίδες του μενού."""
        content = QWidget()
        content.setObjectName("page")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(px(18), px(14), px(18), px(16))
        layout.setSpacing(px(theme.CARD_SPACING))

        # Τίτλος αριστερά, κατάσταση σύνδεσης δεξιά και (Σενάρια, k1) η ένδειξη σεναρίου στο
        # κέντρο της κεφαλίδας: τα τρία στο ίδιο κελί, με διαφορετική στοίχιση.
        header = QGridLayout()
        header.setContentsMargins(0, 0, 0, 0)
        self.page_title = QLabel(PAGE_TITLE)
        self.page_title.setObjectName("pageTitle")
        self.page_title.linkActivated.connect(self._title_link)
        header.addWidget(self.page_title, 0, 0, Qt.AlignmentFlag.AlignLeft
                         | Qt.AlignmentFlag.AlignVCenter)
        status = QWidget()
        status_row = QHBoxLayout(status)
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(px(6))
        self.connection_dot = StatusDot(theme.CONNECTED)
        self.connection_label = QLabel("Συνδεδεμένος")
        self.connection_label.setObjectName("connection")
        # «● Συνδεδεμένος»: η κουκκίδα πριν από τη λέξη (ui-style.md §4, 22/11/2026).
        status_row.addWidget(self.connection_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        status_row.addWidget(self.connection_label)
        header.addWidget(status, 0, 0, Qt.AlignmentFlag.AlignRight
                         | Qt.AlignmentFlag.AlignVCenter)
        self.scenario_chip = None
        if self.scenarios is not None:
            from director.qt_scenario_home import ScenarioChip
            self.scenario_chip = ScenarioChip()
            self.scenario_chip.clicked.connect(self.open_live_view)
            self.page_title.ensurePolished()
            self.scenario_chip.set_height(max(self.page_title.sizeHint().height(),
                                              self.connection_label.sizeHint().height()))
            header.addWidget(self.scenario_chip, 0, 0, Qt.AlignmentFlag.AlignCenter)
        layout.addLayout(header)
        if self.role is not None:
            self._build_role_bars(layout)
        self._build_capacity_bars(layout)
        self.network_bar = NoticeBar("alarm")
        self.network_bar.set_text("Το δίκτυο αυτού του υπολογιστή είναι <b>δημόσιο</b>. "
                                  "Οι αίθουσες δεν μπορούν να συνδεθούν.")
        self.network_button = self.network_bar.add_button(
            action_button("Ορισμός ως ιδιωτικού…", "secondaryAction"))
        layout.addWidget(self.network_bar)

        self.pages = QStackedWidget()
        self.page_keys = ["home"]
        self.pages.addWidget(self._build_page())
        if self.scenarios is not None:
            from director.qt_scenarios import ScenariosPage
            options = dict(self.scenarios)
            store = options.pop("store")
            if self.security is not None:
                options.setdefault("rooms", lambda: [r for r, _ in self.security.rooms()])
            self.scenarios_page = ScenariosPage(store, set_title=self.set_scenario_title,
                                                **options)
            self.pages.addWidget(self.scenarios_page)
            self.page_keys.append("scenarios")
        if self.messages is not None:
            from director.qt_messages import MessagesPage
            self.messages_page = MessagesPage(self.messages, accounts=self.accounts, **self._messages_options)
            self.pages.addWidget(self.messages_page)
            self.page_keys.append("messages")
        if self.announcement_log is not None:
            from director.qt_logs import LogsPage
            changes = getattr(getattr(self.security, "trust", None), "changes", None)
            self.logs_page = LogsPage(
                self.announcement_log, on_computer=self.open_computer,
                pending=getattr(changes, "is_pending", None))
            self.pages.addWidget(self.logs_page)
            self.page_keys.append("logs")
        if self.security is not None:
            from director.qt_security import SecurityPage
            options = {"layout_settings": self._layout_settings, **self._security_options}
            if self.maintenance is not None:
                options.setdefault("identity", self.maintenance.identity)
            if self.role is not None:
                from director.qt_role import RoleCard
                options.setdefault("role_card", RoleCard(self.role_actions))
            self.security_page = SecurityPage(self.security, **options)
            if self.role is not None:
                self.security_page.tab_changed = self.refresh_role
            from director.qt_security import RoomsPage
            self.rooms_page = RoomsPage(self.security, **self._security_options)
            if self.scenarios is not None:
                self.rooms_page.room_renamed = self._scenarios_room_renamed
            self.rooms_page.code_changed = self.security_page.code_changed
            self.pages.addWidget(self.rooms_page)
            self.page_keys.append("rooms")
            self.pages.addWidget(self.security_page)
            self.page_keys.append("security")
        if self.maintenance is not None:
            from director.qt_maintenance import SettingsPage
            options = {key: value for key, value in self._maintenance_options.items()
                       if key not in ("stop_serving", "restart", "warn")}
            options.setdefault("layout_settings", self._layout_settings)
            options["restart_app"] = self.restart_for_scale
            options["updates"] = self.updates
            options["updates_options"] = self._updates_options
            options["sounds"] = self.sounds
            options["sounds_options"] = self._sounds_options
            options["set_close_to_tray"] = self.set_close_to_tray
            if self.messages is not None:
                options["messages"] = self.messages
                options["messages_enabled"] = self.messages_enabled
                options["set_messages_enabled"] = self.set_messages_enabled
            self.settings_page = SettingsPage(self.maintenance, start_restore=self.start_restore,
                                              restore_blocked=self.restore_blocked, **options)
            self.pages.addWidget(self.settings_page)
            self.page_keys.append("settings")
        layout.addWidget(self.pages, 1)
        return content

    def _build_role_bars(self, layout: QVBoxLayout) -> None:
        """Ειδοποιήσεις Κύριου/Εφεδρικού κάτω από τον τίτλο, σε όλες τις σελίδες."""
        from director.qt_role import ACCEPT_CURRENT, IMPORT_REGISTRY, MAKE_PRIMARY, \
            STAY_BACKUP, RoleActions, stop_button
        options = self._role_options
        self.role_actions = RoleActions(self.role, self, dialog_hook=options.get("dialog_hook"),
                                        inform=options.get("inform"),
                                        on_change=self.refresh_role)
        actions = self.role_actions
        self.restored_bar = NoticeBar("info")
        stay = self.restored_bar.add_button(action_button(STAY_BACKUP, "secondaryAction"))
        stay.clicked.connect(actions.stay_backup)
        promote = self.restored_bar.add_button(action_button(MAKE_PRIMARY, "primaryAction"))
        promote.clicked.connect(actions.promote)
        self.newer_bar = NoticeBar("alarm")
        # 4.2D3: «Συνέχεια με αυτό το μητρώο…» μόνο όταν το ανέφεραν Clients (Κύριος).
        self.accept_current = self.newer_bar.add_button(
            action_button(ACCEPT_CURRENT, "secondaryAction"))
        self.accept_current.clicked.connect(actions.accept_current)
        self.accept_current.setVisible(False)
        importing = self.newer_bar.add_button(
            action_button(IMPORT_REGISTRY, "secondaryAction", "import"))
        importing.clicked.connect(self.open_registry_import)
        importing.setVisible(self.maintenance is not None)
        self.conflict_bar = NoticeBar("alarm")
        self.conflict_stop = self.conflict_bar.add_button(stop_button())
        self.conflict_stop.clicked.connect(actions.stop)
        for bar in (self.restored_bar, self.newer_bar, self.conflict_bar):
            layout.addWidget(bar)

    def _build_capacity_bars(self, layout: QVBoxLayout) -> None:
        """4.3C2: «γεμάτος» Manager και ίδια ταυτότητα σε 2 υπολογιστές, σε όλες τις σελίδες."""
        from director.notices import TEXT_SHOW
        self.full_bar = NoticeBar("alarm")
        self.duplicate_bar = NoticeBar("alarm")
        self.duplicate_show = self.duplicate_bar.add_button(
            action_button(TEXT_SHOW, "secondaryAction"))
        self.duplicate_show.clicked.connect(self.show_computers)
        self.duplicate_show.setVisible(self.security is not None)
        layout.addWidget(self.full_bar)
        layout.addWidget(self.duplicate_bar)

    def show_computers(self) -> None:
        """«Προβολή» στην ειδοποίηση ίδιας ταυτότητας: σελίδα «Αίθουσες»."""
        if self.rooms_page is None:
            return
        self.show_page("rooms")
        self.refresh_capacity()

    def refresh_capacity(self) -> None:
        from director.notices import duplicate_html, full_html
        self._capacity_refreshed = time.monotonic()
        broadcaster = self.broadcaster
        waiting = getattr(broadcaster, "full_waiting", list)()
        text = full_html(waiting, getattr(broadcaster, "max_clients", MAX_CLIENTS))
        self.full_bar.setVisible(text is not None)
        if text is not None:
            self.full_bar.set_text(text)
        duplicates = getattr(broadcaster, "duplicate_identities", list)()
        names = getattr(broadcaster, "client_names", dict)()
        # Δεύτερη γραμμή («Στον έναν…») λίγο μικρότερη, όπως το «small» των καρτών.
        hint = f"{self.duplicate_bar.text.font().pointSizeF() * 0.9:.1f}pt"
        text = duplicate_html(duplicates, names, hint_size=hint,
                              hosts=getattr(broadcaster, "host_for", None))
        self.duplicate_bar.setVisible(text is not None)
        if text is not None:
            self.duplicate_bar.set_text(text)
            on_rooms = self.rooms_page is not None and self.current_page == "rooms"
            self.duplicate_show.setVisible(self.security is not None and not on_rooms)

    def open_registry_import(self) -> None:
        """Από την κόκκινη ειδοποίηση «Το μητρώο χρειάζεται ενημέρωση»."""
        if self.settings_page is None:
            return
        self.show_page("settings")
        self.settings_page.open_import()

    def open_computer(self, ref: str, client_id: str) -> str | None:
        """Κλικ σε γραμμή υπολογιστή στο Ιστορικό: η κάρτα στις «Αιτήσεις» της
        Ασφάλειας αν υπάρχει ακόμη, αλλιώς ο υπολογιστής στις «Αίθουσες».
        Επιστρέφει "request" / "computer" / None."""
        if self.security_page is None:
            return None
        self.security_page.refresh()
        if ref in self.security_page.request_rows:
            self.show_page("security")
            return "request" if self.security_page.focus_request(ref) else None
        self.show_page("rooms")
        return "computer" if self.rooms_page.focus_computer(client_id) else None

    def show_page(self, key: str) -> None:
        """Εναλλαγή σελίδας από το μενού· η τρέχουσα μένει επιλεγμένη."""
        if key not in self.page_keys or (key == "messages" and not self.messages_enabled):
            return
        for name, button in self.nav_buttons.items():
            button.setChecked(name == key)
        self.pages.setCurrentIndex(self.page_keys.index(key))
        if self.page_title.objectName() != "pageTitle":
            self.set_scenario_title(None)
        self._role_refreshed = -math.inf
        self._capacity_refreshed = -math.inf
        if key == "security":
            from director.qt_security import PAGE_TITLE as SECURITY_TITLE
            self.page_title.setText(SECURITY_TITLE)
            self._security_refreshed = -math.inf
            if self.security_page.certificates is not None and \
                    self.security_page.current_tab != "Αιτήσεις":
                self.security_page.certificates.refresh()
        elif key == "rooms":
            from director.qt_security import ROOMS_TITLE
            self.page_title.setText(ROOMS_TITLE)
            self._security_refreshed = -math.inf
        elif key == "scenarios":
            self.scenarios_page.shown()
        elif key == "messages":
            from director.qt_messages import PAGE_TITLE as MESSAGES_TITLE
            self.page_title.setText(MESSAGES_TITLE)
            self.messages_page.shown()
        elif key == "logs":
            from director.qt_logs import PAGE_TITLE as LOGS_TITLE
            self.page_title.setText(LOGS_TITLE)
            self.logs_page.refresh(force=True)
        elif key == "settings":
            from director.qt_maintenance import SETTINGS_TITLE
            self.page_title.setText(SETTINGS_TITLE)
            self.settings_page.refresh()
        else:
            self.page_title.setText(PAGE_TITLE)
        self.refresh()

    def set_messages_enabled(self, enabled: bool) -> None:
        """Από τη Ρυθμίσεις → Εμφάνιση, αφού πέτυχε ο διάλογος κωδικού."""
        self.messages_enabled = enabled
        save_layout_settings(self._layout_settings, {"messages_enabled": enabled})
        self.nav_buttons["messages"].setVisible(enabled)
        if self.messages_page is not None:
            self.messages_page.lock()
        if not enabled and self.current_page == "messages":
            self.show_page("home")

    def set_scenario_title(self, name: str | None) -> None:
        """Σενάρια: τίτλος σελίδας ή breadcrumb «Σενάρια > Όνομα» (κλικ → βιβλιοθήκη)."""
        from director.qt_scenarios import PAGE_TITLE as SCENARIOS_TITLE
        label = self.page_title
        if name is None:
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setText(SCENARIOS_TITLE)
            label.setObjectName("pageTitle")
        else:
            link = (f'<a href="back" style="color:{theme.PRIMARY};text-decoration:none">'
                    f'{SCENARIOS_TITLE}</a>')
            label.setTextFormat(Qt.TextFormat.RichText)
            label.setText(f'{link}&nbsp;&nbsp;&gt;&nbsp;&nbsp;{html.escape(name)}')
            label.setObjectName("breadcrumb")
        label.style().unpolish(label)
        label.style().polish(label)

    def _title_link(self, _href: str) -> None:
        if self.scenarios_page is not None:
            self.scenarios_page.back()

    @property
    def current_page(self) -> str:
        return self.page_keys[self.pages.currentIndex()]

    def _build_page(self) -> QWidget:
        # Αλλαγή πλάτους σελίδας μπορεί να χωρά ή να αφαιρεί στήλη αιθουσών.
        page = _ResizeNotifier(self._request_layout)
        page.setObjectName("page")
        self.page = page
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Δίπλα-δίπλα: «Ανακοίνωση» αριστερά, «Αίθουσες» και «Επιλογή αιθουσών» δεξιά,
        # με ίδιο ύψος στην επάνω σειρά. Όταν οι αίθουσες δεν χωρούν δίπλα στην
        # «Ανακοίνωση», η μία κάτω από την άλλη με κύλιση σελίδας (ui-style.md §5).
        body = QWidget()
        body.setObjectName("page")
        columns = QGridLayout(body)
        self.main_grid = columns
        self.stacked = False
        # Κενό ανάμεσα στις κάρτες και τη γραμμή κύλισης (ui-style.md §2).
        columns.setContentsMargins(0, 0, px(theme.SCROLL_GAP), 0)
        # Το οριζόντιο κενό ανάμεσα στις στήλες το πιάνει η λαβή (στήλη 1).
        columns.setHorizontalSpacing(0)
        columns.setVerticalSpacing(px(theme.CARD_SPACING))
        columns.setColumnStretch(0, 1)
        columns.setColumnStretch(1, 0)
        columns.setColumnStretch(2, 0)
        columns.setRowStretch(0, 1)
        columns.setRowStretch(1, 0)

        self.announcement_card = self._build_announcement_card()
        self.announcement_card.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        columns.addWidget(self.announcement_card, 0, 0)

        self.rooms_area = _ResizeNotifier(self._request_layout)
        self.rooms_area.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        right_top = QVBoxLayout(self.rooms_area)
        right_top.setContentsMargins(0, 0, 0, 0)
        right_top.setSpacing(0)
        self.rooms_card = self._build_rooms_card()
        self.rooms_card.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        right_top.addWidget(self.rooms_card)
        columns.addWidget(self.rooms_area, 0, 2)
        self.split_handle = SplitHandle(
            # Προς τα αριστερά = περισσότερο πλάτος για τις αίθουσες.
            lambda delta: self._drag_rooms(-delta), self._save_rooms_extra,
            self._reset_rooms_extra, width=px(theme.CARD_SPACING),
            tooltip="Σύρετε για πλάτος αιθουσών · διπλό κλικ: προεπιλογή")
        columns.addWidget(self.split_handle, 0, 1, 2, 1)

        self.selection_card = self._build_selection_card()
        self.selection_card.setSizePolicy(
            QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        columns.addWidget(self.selection_card, 1, 2)

        self.page_scroll = QScrollArea()
        self.page_scroll.setObjectName("pageScroll")
        self.page_scroll.setWidgetResizable(True)
        self.page_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.page_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.page_scroll.setWidget(body)
        self.page_scroll.verticalScrollBar().valueChanged.connect(
            lambda _v: self.split_handle.update())
        layout.addWidget(self.page_scroll, 1)
        return page

    def _set_stacked(self, stacked: bool) -> None:
        """Αλλαγή διάταξης: δίπλα-δίπλα ή «Ανακοίνωση» πάνω, αίθουσες και επιλογή κάτω."""
        if stacked == self.stacked:
            return
        self.stacked = stacked
        grid = self.main_grid
        cards = (self.announcement_card, self.rooms_area, self.selection_card)
        for widget in cards:
            grid.removeWidget(widget)
        free = 16777215  # QWIDGETSIZE_MAX: χωρίς σταθερό πλάτος
        if stacked:
            grid.setHorizontalSpacing(px(theme.CARD_SPACING))
            self.split_handle.hide()
            grid.addWidget(self.announcement_card, 0, 0)
            grid.addWidget(self.rooms_area, 1, 0)
            grid.addWidget(self.selection_card, 2, 0)
            for row, stretch in enumerate((0, 0, 0, 1)):
                grid.setRowStretch(row, stretch)
            for widget in (self.rooms_area, self.selection_card):
                widget.setMinimumWidth(0)
                widget.setMaximumWidth(free)
            self.rooms_area.setSizePolicy(QSizePolicy.Policy.Preferred,
                                          QSizePolicy.Policy.Preferred)
        else:
            grid.setHorizontalSpacing(0)
            grid.addWidget(self.announcement_card, 0, 0)
            grid.addWidget(self.rooms_area, 0, 2)
            grid.addWidget(self.selection_card, 1, 2)
            for row, stretch in enumerate((1, 0, 0, 0)):
                grid.setRowStretch(row, stretch)
            self.rooms_area.setSizePolicy(QSizePolicy.Policy.Preferred,
                                          QSizePolicy.Policy.Expanding)
        self._room_shape = None

    def _build_announcement_card(self) -> QWidget:
        # Τίτλος αριστερά, στάθμη και προεπισκόπηση πάνω δεξιά.
        title_row = QWidget()
        title_layout = QHBoxLayout(title_row)
        title_layout.setContentsMargins(0, 0, 0, 0)
        title_layout.setSpacing(px(8))
        title = QLabel("Ανακοίνωση")
        title.setObjectName("cardTitle")
        title_layout.addWidget(title, 0, Qt.AlignmentFlag.AlignTop)
        title_layout.addStretch(1)

        preview_panel = QWidget()
        preview_panel.setFixedWidth(px(240))
        preview_layout = QVBoxLayout(preview_panel)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.setSpacing(px(7))
        level_row = QHBoxLayout()
        level_row.setContentsMargins(0, 0, 0, 0)
        level_label = QLabel("Στάθμη μικροφώνου")
        level_label.setObjectName("muted")
        level_row.addWidget(level_label)
        level_row.addStretch(1)
        self.preview_button = QPushButton("Προεπισκόπηση")
        self.preview_button.setObjectName("pillSmall")
        self.preview_button.setCheckable(True)
        self.preview_button.setToolTip("Τοπική μέτρηση στάθμης, χωρίς μετάδοση")
        self.preview_button.toggled.connect(self.mic_preview_toggled)
        level_row.addWidget(self.preview_button)
        preview_layout.addLayout(level_row)
        self.meter = LevelMeter()
        preview_layout.addWidget(self.meter)
        # Τουλάχιστον 240px του mockup, αλλά ποτέ κομμένο «Στάθμη μικροφώνου» με
        # μεγάλη γραμματοσειρά.
        for widget in (level_label, self.preview_button):
            widget.ensurePolished()
        preview_panel.setFixedWidth(max(
            px(240), level_label.sizeHint().width() + level_row.spacing()
            + self.preview_button.sizeHint().width() + px(4)))
        title_layout.addWidget(preview_panel, 0, Qt.AlignmentFlag.AlignTop)
        card, layout = _card(title_row)
        # Η ομάδα χειριστηρίων διατηρεί το σημερινό μέγεθος και
        # κεντράρεται μέσα στην επεκτεινόμενη κάρτα.
        controls = QWidget()
        controls.setFixedWidth(
            px(theme.LEFT_COLUMN_WIDTH) - 2 * (px(theme.CARD_PADDING) + px(2)))
        group = QVBoxLayout(controls)
        group.setContentsMargins(0, 0, 0, 0)
        group.setSpacing(px(8))

        # «Live ●» πάνω από τον κύκλο μόνο σε ζωντανή ανακοίνωση. Ο χώρος
        # μένει δεσμευμένος και σε αναμονή, ώστε ο κύκλος να μη μετακινείται.
        self.live_badge = QWidget()
        badge = QHBoxLayout(self.live_badge)
        badge.setContentsMargins(0, 0, 0, 0)
        badge.setSpacing(px(6))
        self.live_label = QLabel(LIVE_BADGE)
        self.live_label.setObjectName("liveBadge")
        self.live_dot = StatusDot(theme.LIVE)
        badge.addStretch(1)
        badge.addWidget(self.live_label)
        badge.addWidget(self.live_dot, 0, Qt.AlignmentFlag.AlignVCenter)
        badge.addStretch(1)
        self.live_badge.setFixedHeight(self.live_badge.sizeHint().height())
        policy = self.live_badge.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.live_badge.setSizePolicy(policy)
        self.live_badge.setVisible(False)
        group.addWidget(self.live_badge)

        self.announce_button = AnnounceButton()
        self.announce_button.clicked.connect(self.toggle_announcement)
        group.addWidget(self.announce_button, 0, Qt.AlignmentFlag.AlignHCenter)

        self.hint = QLabel(HINT_IDLE)
        self.hint.setObjectName("announceHint")
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint.setWordWrap(True)
        group.addWidget(self.hint)
        # Η σίγαση παραμένει κάτω από τον κύκλο, λίγο πιο κοντά του.
        group.addSpacing(px(1))

        self.mute_button = QPushButton()
        self.mute_button.setObjectName("pill")
        self.mute_button.setCheckable(True)
        self.mute_button.setIconSize(QSize(px(theme.ICON), px(theme.ICON)))
        self.mute_button.toggled.connect(self.mute_toggled)
        group.addWidget(self.mute_button, 0, Qt.AlignmentFlag.AlignHCenter)
        self._update_mute_button()
        layout.addStretch(1)
        layout.addWidget(controls, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)
        # Α4: προαιρετικό κείμενο στο κάτω μέρος της κάρτας (mockup Α4 #m-with).
        from director.qt_text import AnnouncementTextBox
        path = self._layout_settings
        self.text_box = AnnouncementTextBox(
            # k13: κλειστό εξ ορισμού· θυμάται ό,τι επιλέξει ο χρήστης.
            expanded=bool(load_layout_settings(path).get("text_open", False)),
            on_expanded=lambda value: save_layout_settings(path, {"text_open": value}))
        layout.addWidget(self.text_box)
        return card

    def _build_selection_card(self) -> QWidget:
        card, layout = _card("Επιλογή αιθουσών")
        layout.setSpacing(px(6))
        self.radio_all = QRadioButton()
        self.radio_rooms = QRadioButton("Συγκεκριμένες αίθουσες")
        self.radio_group = QRadioButton("Ομάδα / Σενάριο")
        self.radio_group.setEnabled(False)
        self.radio_group.setToolTip("Δεν είναι ακόμη διαθέσιμο")
        self.radio_all.setChecked(True)
        self.mode_group = QButtonGroup(self)
        self.mode_group.addButton(self.radio_all)
        self.mode_group.addButton(self.radio_rooms)
        self.mode_group.addButton(self.radio_group)
        self.radio_all.toggled.connect(lambda on: on and self.set_mode(MODE_ALL))
        self.radio_rooms.toggled.connect(lambda on: on and self.set_mode(MODE_ROOMS))
        for radio in (self.radio_all, self.radio_rooms, self.radio_group):
            layout.addWidget(radio)
        return card

    def _build_rooms_card(self) -> QWidget:
        title_row = QWidget()
        title_layout = QHBoxLayout(title_row)
        title_layout.setContentsMargins(0, 0, 0, 0)
        title_layout.setSpacing(px(5))
        title = QLabel("Αίθουσες")
        title.setObjectName("cardTitle")
        self.online_count = QLabel()
        self.online_count.setObjectName("onlineCount")
        title_layout.addWidget(title)
        title_layout.addWidget(self.online_count)
        title_layout.addStretch(1)
        # ⋮ τέρμα δεξιά: «Ζήτα επιβεβαίωση ακρόασης» (απόφαση χρήστη 9–10/12/2026).
        from director.qt_security import _menu_button, _menu_icon
        from PySide6.QtGui import QAction
        self.confirm_action = QAction(_menu_icon("check", theme.TEXT), TEXT_CONFIRM_ACTION)
        self.confirm_action.triggered.connect(self.request_confirm)
        self.rooms_menu = _menu_button("Ενέργειες αιθουσών", [self.confirm_action])
        # Το ⋮ δεν ψηλώνει τη γραμμή του τίτλου.
        self.rooms_menu.setFixedSize(px(26), min(px(26), title.sizeHint().height()))
        title_layout.addWidget(self.rooms_menu)
        card, layout = _card(title_row)
        card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.rooms_card, self.rooms_card_layout, self.rooms_title = card, layout, title_row

        # Πλαίσιο κάτω από τον τίτλο, σε όλο το πλάτος της κάρτας (mockup v6): «Άκουσαν την
        # ανακοίνωση 10/17 αίθουσες» και δεξιά ο χρόνος που απομένει ή ✕ μετά το τέλος.
        self.confirm_box = QFrame()
        self.confirm_box.setObjectName("confirmBox")
        box = QHBoxLayout(self.confirm_box)
        box.setContentsMargins(px(10), px(3), px(4), px(3))
        box.setSpacing(px(6))
        self.confirm_text = QLabel()
        self.confirm_text.setTextFormat(Qt.TextFormat.RichText)
        self.confirm_text.setObjectName("confirmText")
        self.confirm_text.setMinimumWidth(1)
        self.confirm_text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.confirm_time = QLabel()
        self.confirm_time.setObjectName("muted")
        self.confirm_close = QToolButton()
        self.confirm_close.setObjectName("rowMenu")
        self.confirm_close.setIcon(icons.icon("close", theme.TEXT_MUTED, size=px(14),
                                              stroke_width=2.4))
        self.confirm_close.setIconSize(QSize(px(14), px(14)))
        # Ίδιο ύψος πλαισίου με χρόνο ή με ✕ (σταθερό ύψος κάρτας).
        self.confirm_close.setFixedSize(px(22), self.confirm_time.sizeHint().height())
        self.confirm_close.setToolTip("Καθαρισμός επιβεβαίωσης")
        self.confirm_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.confirm_close.clicked.connect(self.dismiss_confirm)
        box.addWidget(self.confirm_text, 1)
        box.addWidget(self.confirm_time)
        box.addWidget(self.confirm_close)
        self.confirm_box.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.confirm_box.setFixedHeight(self.confirm_time.sizeHint().height() + px(3) * 2 + 2)
        self.confirm_box.hide()
        layout.addWidget(self.confirm_box)
        self._confirm_signature = None

        self.empty_rooms = QLabel("Δεν έχει συνδεθεί ακόμη κανένας Client.")
        self.empty_rooms.setObjectName("muted")
        layout.addWidget(self.empty_rooms)

        self.room_grid_widget = QWidget()
        self.room_grid_widget.setObjectName("roomGrid")
        self.room_grid = QGridLayout(self.room_grid_widget)
        self.room_grid.setContentsMargins(0, 0, 0, 0)
        self.room_grid.setHorizontalSpacing(px(16))
        self.room_grid.setVerticalSpacing(0)
        self.room_scroll = QScrollArea()
        self.room_scroll.setWidgetResizable(False)
        self.room_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.room_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.room_scroll.setWidget(self.room_grid_widget)
        layout.addWidget(self.room_scroll)
        # Κρατά τον τίτλο και τις αίθουσες πάνω αριστερά,
        # ανεξάρτητα από το ύψος της κάρτας.
        layout.addStretch(1)
        # «Καθαρισμός» κάτω δεξιά: καμία αίθουσα επιλεγμένη, για να διαλέξει ο χρήστης
        # λίγες (απόφαση χρήστη 24/11/2026). Ίδιο στυλ με την «Προεπισκόπηση»· δεν
        # φαρδαίνει την κάρτα (στενότερο από μία στήλη αιθουσών).
        self.clear_button = QPushButton(TEXT_CLEAR_ROOMS)
        self.clear_button.setObjectName("pillSmall")
        self.clear_button.clicked.connect(self.clear_rooms)
        layout.addWidget(self.clear_button, 0, Qt.AlignmentFlag.AlignRight)
        return card

    # --- ενέργειες χρήστη --------------------------------------------------
    def toggle_announcement(self) -> None:
        if self.mic.phase == PHASE_END:
            return                      # ο ήχος λήξης τελειώνει μόνος του
        if self.mic.live:
            self.mic.stop_announcement()
        else:
            scenario_mode = None
            status = self.scenario_status()
            if status is not None and self.mic.can_start:
                # k2–k12: ο διάλογος ρωτά τι κάνει το σενάριο· η επιλογή ξεκινά αμέσως.
                from director.qt_scenario_home import AnnounceChoiceDialog
                dialog = AnnounceChoiceDialog(status, self)
                if self.exec_dialog(dialog) != 1 or dialog.mode is None:
                    return
                scenario_mode = dialog.mode
            try:
                rooms = choose_targets(self.mode, self.checked,
                                       self.broadcaster.status_snapshot())
                self.mic.start_announcement(rooms, self.text_box.value(),
                                            scenario_mode=scenario_mode)
            except ValueError as exc:
                self.show_notice(str(exc))
            else:
                self.notice = None
                self.mic.error = None
        self.refresh()

    def exec_dialog(self, dialog) -> int:
        page = self.scenarios_page
        if page is not None and page.dialog_hook is not None:
            return page.dialog_hook(dialog)
        return dialog.exec()

    def mic_preview_toggled(self, enabled: bool) -> None:
        if enabled:
            self.mic.error = None
        self.mic.set_preview(enabled)
        self.refresh()

    def mute_toggled(self, muted: bool) -> None:
        self.mic.set_muted(muted)
        self.refresh()

    def set_mode(self, mode: str) -> None:
        if self.mic.live or mode == self.mode:
            return
        if mode == MODE_ROOMS and not self.checked:
            # Ξεκινά από τις online αίθουσες, όπως φαίνονταν στο «Όλες».
            self.checked = {room for room, online in self.rooms if online}
        self.mode = mode
        self.refresh()

    def clear_rooms(self) -> None:
        """Αποεπιλογή όλων των αιθουσών: «Συγκεκριμένες αίθουσες» χωρίς καμία."""
        if self.mic.live:
            return
        self.checked = set()
        self.mode = MODE_ROOMS
        self.radio_rooms.blockSignals(True)
        self.radio_rooms.setChecked(True)
        self.radio_rooms.blockSignals(False)
        self.refresh()

    def room_toggled(self, room: str, checked: bool) -> None:
        if self.mic.live:
            return
        if self.mode == MODE_ALL:
            # Αλλαγή μίας αίθουσας σημαίνει «Συγκεκριμένες αίθουσες».
            self.checked = {name for name, _ in self.rooms}
            self.mode = MODE_ROOMS
            self.radio_rooms.blockSignals(True)
            self.radio_rooms.setChecked(True)
            self.radio_rooms.blockSignals(False)
        if checked:
            self.checked.add(room)
        else:
            self.checked.discard(room)
        self.refresh()

    def show_notice(self, message: str) -> None:
        self.notice = (message, self.clock())

    # --- ανανέωση ----------------------------------------------------------
    def refresh(self) -> None:
        if self.accounts is not None:
            self.accounts.schedule_tick()
            if self.messages_page and self.messages_enabled:
                count = sum(r["unread"] for r in self.accounts.chats.view[0])
                from shared.ui.chat import badge
                badge(self.nav_buttons["messages"],count)
                tab = self.messages_page.tab_buttons["Συζητήσεις"]
                if tab.property("unread") != bool(count):
                    tab.setProperty("unread", bool(count))
                    tab.setStyleSheet("QPushButton#tab {padding-right:42px;}" if count else "")
                fit_tab_text(tab)
                if count:
                    tab.setMinimumWidth(max(tab.minimumWidth(),164))
                badge(tab,count)
        if self.tray is not None and self.tray.isVisible():
            self.tray.refresh()
        error = self.mic.poll()
        if error:
            self.notice = None
        self.mic.clear_error_if_ready()
        try:
            self.confirm.tick()
        except Exception as exc:  # noqa: BLE001 — η Κεντρική δεν σταματά γι' αυτό
            print(f"[Manager] Επιβεβαίωση ακρόασης: {exc}", flush=True)
        self._refresh_rooms()
        self._refresh_announcement()
        if self.scenarios is not None:
            self.refresh_scenario()
        if self.settings_page is not None:
            self.settings_page.set_restart_allowed(not self.mic.live)
        if time.monotonic() - self._capacity_refreshed >= CAPACITY_REFRESH_SECONDS:
            self.refresh_capacity()
        if self.logs_page is not None and self.current_page == "logs":
            self.logs_page.refresh()
        if self.security_page is not None and self.current_page in ("security", "rooms"):
            now = time.monotonic()
            if now - self._security_refreshed >= SECURITY_REFRESH_SECONDS:
                self._security_refreshed = now
                page = self.security_page if self.current_page == "security" else self.rooms_page
                page.refresh()
        if self.role is not None:
            now = time.monotonic()
            if now - self._role_refreshed >= ROLE_REFRESH_SECONDS:
                self.refresh_role()
            return
        up = self.server_up()
        self.connection_dot.set_color(theme.CONNECTED if up else theme.LIVE)
        self.connection_label.setText("Συνδεδεμένος" if up else "Εκτός λειτουργίας")
        _repolish(self.connection_label, state="up" if up else "down")

    def refresh_role(self) -> None:
        """Επάνω δεξιά «● Συνδεδεμένος (Κύριος)» κ.λπ., ειδοποιήσεις, κάρτα ρόλου και
        κλείδωμα του tab «Υπολογιστές» στον Εφεδρικό (απόφαση χρήστη 23/11/2026)."""
        self._role_refreshed = time.monotonic()
        try:
            status = self.role.status()
        except (OSError, ValueError) as exc:
            print(f"Ρόλος Manager: {exc}", flush=True)
            return
        previous, self.role_status = self.role_status, status
        if (self.settings_page is not None and previous is not None
                and previous.role != status.role and self.current_page == "settings"):
            self.settings_page.refresh()   # «Από τότε» μόνο στον Κύριο
        text, state = status.header()
        color = {"up": theme.CONNECTED, "conflict": theme.LIVE}.get(state, theme.TEXT_MUTED)
        self.connection_dot.set_color(color, hollow=state == "stopped")
        if self.connection_label.text() != text:
            self.connection_label.setText(text)
        _repolish(self.connection_label, state=state)
        self.restored_bar.setVisible(status.restored)
        if status.restored:
            self.restored_bar.set_text(status.restored_html())
        self.newer_bar.setVisible(status.registry_alarm)
        if status.registry_alarm:
            self.newer_bar.set_text(status.registry_alarm_html())
            reported = status.reported
            self.newer_bar.setToolTip(
                "" if reported is None or status.newer else
                "Το ανέφεραν: " + ", ".join(reported.reporters))
        self.accept_current.setVisible(status.can_accept_current)
        self.conflict_bar.setVisible(status.conflict)
        if status.conflict:
            self.conflict_bar.set_text(status.conflict_html())
        if self.security_page is not None:
            self.security_page.set_role(status)
        if self.rooms_page is not None:
            self.rooms_page.set_role(status)

    def _refresh_rooms(self) -> None:
        rooms = room_states(self.broadcaster.status_snapshot(), self._registry_rooms())
        names = [room for room, _ in rooms]
        online = sum(1 for _, is_online in rooms if is_online)
        self.online_count.setText(f"({online}/{len(rooms)} online)")
        self.online_count.setVisible(bool(rooms))
        self.empty_rooms.setVisible(not rooms)
        self.room_scroll.setVisible(bool(rooms))
        if names != [room for room, _ in self.rooms]:
            self._rebuild_room_rows(names)
        self.rooms = rooms
        self.radio_all.setText(f"Όλες οι αίθουσες ({online})")
        locked = self.mic.live
        for room, is_online in rooms:
            checked = self.mode == MODE_ALL or room in self.checked
            self.room_rows[room].set_state(checked=checked, online=is_online,
                                           enabled=not locked)
        for radio in (self.radio_all, self.radio_rooms):
            radio.setEnabled(not locked)
        self.clear_button.setVisible(bool(rooms))
        self.clear_button.setEnabled(
            not locked and (self.mode == MODE_ALL or bool(self.checked)))
        self._refresh_confirm()

    # --- επιβεβαίωση ακρόασης (docs/anafores.md §7.1) --------------------------------
    def _announcement_busy(self) -> bool:
        """Ανακοίνωση σε εξέλιξη (ήχος έναρξης, ομιλία ή ήχος λήξης)."""
        if self.mic.live:
            return True
        sequence = getattr(self.mic, "sequence", None)
        return sequence is not None and sequence.phase != PHASE_IDLE

    def confirm_targets(self) -> list[str]:
        """Οι επιλεγμένες αίθουσες με υπολογιστή online («Όλες»: όλες οι online)."""
        return [room for room, is_online in self.rooms
                if is_online and (self.mode == MODE_ALL or room in self.checked)]

    def request_confirm(self) -> bool:
        targets = self.confirm_targets()
        try:
            self.confirm.request(targets)
        except ValueError as exc:
            self.show_notice(str(exc))
            return False
        self._refresh_confirm()
        return True

    def dismiss_confirm(self) -> None:
        self.confirm.dismiss()
        self._refresh_confirm()

    def _refresh_confirm(self) -> None:
        view = self.confirm.view()
        self.confirm_action.setEnabled(self.confirm.can_request and bool(self.confirm_targets()))
        signature = (view["state"], view["yes"], view["total"], view["remaining"],
                     tuple(sorted(view["marks"].items())), tuple(sorted(view["tips"].items())),
                     tuple(self.room_rows))
        if signature == self._confirm_signature:
            return
        self._confirm_signature = signature
        for room, row in self.room_rows.items():
            row.set_mark(view["marks"].get(room), view["tips"].get(room, ""))
        visible = view["state"] is not None
        if visible:
            self.confirm_text.setText(
                f'{TEXT_CONFIRM_SUMMARY} <b style="color:{theme.PRIMARY}">'
                f'{view["yes"]}/{view["total"]}</b> αίθουσες')
            self.confirm_box.setToolTip(view["tooltip"])
            done = view["state"] == "done"
            self.confirm_time.setText(TEXT_CONFIRM_WAITING if view["state"] == "waiting"
                                      else view["remaining"])
            self.confirm_time.setVisible(not done)
            self.confirm_close.setVisible(done)
        if visible != (not self.confirm_box.isHidden()):
            self.confirm_box.setVisible(visible)
            # Ίδιο ύψος κάρτας: με το πλαίσιο χωρούν λιγότερες αίθουσες σε κάθε στήλη.
            self._room_shape = None
            self._room_rows_per_column = None
            self._layout_rooms()

    def _registry_rooms(self) -> set[str]:
        """Αίθουσες με εγκεκριμένους υπολογιστές στο μητρώο (όπως η σελίδα «Αίθουσες»)."""
        registry = getattr(getattr(self.security, "trust", None), "registry", None)
        if registry is None:
            return set()
        try:
            clients = registry.snapshot()["clients"]
        except Exception:  # noqa: BLE001 (το μητρώο αλλάζει· η Κεντρική δεν σταματά)
            return set()
        return {entry["room"] for entry in clients if entry.get("status") == "approved"}

    def _rebuild_room_rows(self, names: list[str]) -> None:
        for row in self.room_rows.values():
            self.room_grid.removeWidget(row)
            row.hide()      # αλλιώς φαίνεται πάνω στις νέες μέχρι το deleteLater
            row.deleteLater()
        self.room_rows = {}
        for room in names:
            self.room_rows[room] = RoomRow(room, self.room_toggled)
        # Οι επιλογές αιθουσών που χάθηκαν εντελώς δεν κρατιούνται.
        self.checked &= set(names)
        self._room_rows_per_column = None
        self._room_shape = None
        self._layout_rooms()

    def _room_column_width(self) -> int:
        """Σταθερό πλάτος στήλης αιθουσών, κλιμακωμένο (ui-style.md §5)."""
        return px(theme.ROOM_COLUMN_WIDTH)

    def _max_room_columns(self, column_width: int) -> int:
        """Πόσες στήλες αιθουσών χωρούν δίπλα στην «Ανακοίνωση» (0 = καμία)."""
        if self.page is None or not self.page.isVisible():
            return 2
        margins = self.page.layout().contentsMargins()
        card = self.rooms_card_layout.contentsMargins()
        announce = max(px(theme.ANNOUNCE_MIN_WIDTH),
                       self.announcement_card.minimumSizeHint().width())
        available = (self.page.width() - margins.left() - margins.right()
                     - px(theme.CARD_SPACING) - announce
                     - card.left() - card.right() - 2
                     - self._scroll_reserve())
        spacing = self.room_grid.horizontalSpacing()
        return max(0, (available + spacing) // (column_width + spacing))

    def _request_layout(self) -> None:
        """Αναδιάταξη μετά από αλλαγή μεγέθους, στον επόμενο κύκλο γεγονότων.

        Το resizeEvent έρχεται μέσα από το setGeometry του layout· αν εκεί αλλάξει
        η θέση των καρτών στο ίδιο grid (δίπλα-δίπλα ↔ η μία κάτω από την άλλη), το
        Qt μπορεί να καταρρεύσει (segfault όταν στενεύει και χαμηλώνει μαζί το
        παράθυρο). Γι' αυτό η αναδιάταξη γίνεται αμέσως μετά, μία φορά.
        """
        if not self._layout_pending:
            self._layout_pending = True
            QTimer.singleShot(0, self, self._run_requested_layout)  # ακυρώνεται με το παράθυρο

    def _run_requested_layout(self) -> None:
        self._layout_pending = False
        if self.page is not None:
            self._layout_rooms()

    @staticmethod
    def _scroll_reserve() -> int:
        """Χώρος για τη γραμμή κύλισης της σελίδας και το κενό πριν από αυτή."""
        return px(theme.SCROLLBAR) + px(6) + px(theme.SCROLL_GAP)

    def _announce_min_width(self) -> int:
        return max(px(theme.ANNOUNCE_MIN_WIDTH),
                   self.announcement_card.minimumSizeHint().width())

    def _empty_side_by_side_fits(self) -> bool:
        """Χωρούν «Ανακοίνωση» και άδεια κάρτα «Αίθουσες» δίπλα-δίπλα;"""
        if self.page is None or not self.page.isVisible():
            return True
        margins = self.page.layout().contentsMargins()
        available = (self.page.width() - margins.left() - margins.right()
                     - self._scroll_reserve())
        needed = (self._announce_min_width() + px(theme.CARD_SPACING)
                  + self._right_column_width())
        return needed <= available

    def _stacked_min_width(self) -> int:
        """Ελάχιστο πλάτος της σελίδας ώστε η διάταξη «η μία κάτω από την άλλη» να χωρά."""
        card = self.rooms_card_layout.contentsMargins()
        one_column = px(theme.ROOM_COLUMN_WIDTH) + card.left() + card.right() + 2
        return (max(self._announce_min_width(), one_column,
                    self.selection_card.minimumSizeHint().width(),
                    self.rooms_title.sizeHint().width() + card.left() + card.right() + 2,
                    self.empty_rooms.sizeHint().width() + card.left() + card.right() + 2)
                + self._scroll_reserve())

    def _update_page_minimum(self) -> None:
        """Το παράθυρο δεν στενεύει τόσο ώστε να κόβονται κάρτες δεξιά."""
        minimum = self._stacked_min_width()
        if self.page_scroll.minimumWidth() != minimum:
            self.page_scroll.setMinimumWidth(minimum)
        # Το ρητό ελάχιστο μέγεθος του παραθύρου υπερισχύει του layout: το ανεβάζουμε.
        needed = self.centralWidget().minimumSizeHint().width()
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            needed = min(needed, screen.availableGeometry().width())
        if self.minimumWidth() < needed:
            self.setMinimumWidth(needed)

    def _side_by_side_fits(self, count: int, column_width: int, chrome: int) -> bool:
        """Χωρούν όλες οι αίθουσες, χωρίς κύλιση, δίπλα στην «Ανακοίνωση»;

        Υπολογίζεται από το μέγεθος της σελίδας και όχι από την τρέχουσα διάταξη,
        ώστε η επιλογή να μην αλλάζει μόνο επειδή άλλαξε η διάταξη.
        """
        if self.page is None or not self.page.isVisible():
            return True
        max_columns = self._max_room_columns(column_width)
        if max_columns < 1:
            return False
        height = (self.page.height() - self.selection_card.sizeHint().height()
                  - px(theme.CARD_SPACING) - chrome)
        rows_fit = max(1, height // px(theme.ROW_HEIGHT))
        return math.ceil(count / rows_fit) <= max_columns

    def _layout_rooms(self) -> None:
        """Κάθε στήλη ως το διαθέσιμο ύψος, μετά η επόμενη όσο χωρά (ui-style.md §5).

        Αν δεν χωρούν δίπλα στην «Ανακοίνωση», η «Ανακοίνωση» πάει πάνω και οι
        «Αίθουσες» με την «Επιλογή αιθουσών» από κάτω, σε όσες στήλες χωρά το πλάτος
        (απόφαση χρήστη 22/11/2026).
        """
        self._update_page_minimum()
        if not self.room_rows:
            # Χωρίς αίθουσες: δίπλα-δίπλα μόνο αν χωρά και το κείμενο «Δεν έχει συνδεθεί…».
            self._set_stacked(not self._empty_side_by_side_fits())
            self.split_handle.hide()  # χωρίς αίθουσες δεν υπάρχει τι να φαρδύνει
            if not self.stacked:
                self._fix_right_column_width()
            return
        row_height = px(theme.ROW_HEIGHT)
        margins = self.rooms_card_layout.contentsMargins()
        chrome = (margins.top() + margins.bottom() + self.rooms_card_layout.spacing()
                  + self.rooms_title.sizeHint().height() + 2
                  + self.rooms_card_layout.spacing() + self.clear_button.sizeHint().height())
        if not self.confirm_box.isHidden():
            chrome += self.confirm_box.sizeHint().height() + self.rooms_card_layout.spacing()
        names = list(self.room_rows)
        width = self._room_column_width()
        spacing = self.room_grid.horizontalSpacing()
        self._set_stacked(not self._side_by_side_fits(len(names), width, chrome))
        if self.stacked:
            inner = (self.page.width() - self._scroll_reserve()
                     - margins.left() - margins.right() - 2)
            columns = max(1, (inner + spacing) // (width + spacing))
            rows = math.ceil(len(names) / columns)
            rows_fit = rows
            rows, columns = rows, math.ceil(len(names) / rows)
            # Όλο το πλάτος της κάρτας στις στήλες, ώστε τα ονόματα να μην κόβονται άσκοπα.
            width = max(width, (inner - spacing * (columns - 1)) // columns)
        else:
            available = self.rooms_area.height() - chrome
            rows_fit = max(1, available // row_height)
            rows, columns = room_grid_shape(len(names), rows_fit,
                                            max(1, self._max_room_columns(width)))
        self._room_columns = columns
        if (rows, columns) != self._room_shape:
            self._room_shape = (rows, columns)
            self._room_rows_per_column = rows
            for row in self.room_rows.values():
                self.room_grid.removeWidget(row)
            for index, room in enumerate(names):
                self.room_grid.addWidget(self.room_rows[room], index % rows, index // rows)
        scrolls = rows > rows_fit
        if not self.stacked:
            width += self._room_extra_per_column(columns, width, scrolls)
        for row in self.room_rows.values():
            row.setFixedWidth(width)
        scrollbar = px(theme.SCROLLBAR) + px(6) if scrolls else 0
        self.room_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded if scrolls else
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        grid_width = width * columns + self.room_grid.horizontalSpacing() * (columns - 1)
        self.room_grid_widget.setFixedSize(grid_width, rows * row_height)
        self.room_scroll.setFixedSize(grid_width + scrollbar, min(rows, rows_fit) * row_height)
        self.split_handle.setVisible(not self.stacked)
        if self.stacked:
            return
        self._fix_right_column_width()

    def _room_extra_per_column(self, columns: int, width: int, scrolls: bool) -> int:
        """Πλάτος που πρόσθεσε η λαβή, μοιρασμένο στις στήλες αιθουσών.

        Ποτέ τόσο ώστε η «Ανακοίνωση» να πέσει κάτω από το ελάχιστο πλάτος της.
        """
        if self.page is None:
            return 0
        margins = self.page.layout().contentsMargins()
        card = self.rooms_card_layout.contentsMargins()
        spacing = self.room_grid.horizontalSpacing()
        scrollbar = px(theme.SCROLLBAR) + px(6) if scrolls else 0
        auto = (columns * width + spacing * (columns - 1) + scrollbar
                + card.left() + card.right() + 2)
        auto = max(auto, self.selection_card.minimumSizeHint().width())
        available = (self.page.width() - margins.left() - margins.right()
                     - px(theme.CARD_SPACING) - self._announce_min_width()
                     - self._scroll_reserve())
        self._rooms_extra_max = max(0, available - auto)
        extra = min(self._rooms_extra_px(), self._rooms_extra_max)
        return max(0, extra) // max(1, columns)

    @property
    def rooms_extra_width(self) -> int:
        """Επιπλέον πλάτος αιθουσών σε πραγματικά pixel (για δοκιμές)."""
        return min(self._rooms_extra_px(), self._rooms_extra_max)

    def _rooms_extra_px(self) -> int:
        return px(self._rooms_extra) if self._rooms_extra > 0 else 0

    def _scale(self) -> float:
        return px(1000) / 1000

    def _drag_rooms(self, delta: int) -> None:
        if self._drag_start_extra is None:
            self._drag_start_extra = self.rooms_extra_width
        real = max(0, min(self._drag_start_extra + delta, self._rooms_extra_max))
        self._rooms_extra = real / self._scale()
        self._room_shape = None
        self._layout_rooms()

    def _save_rooms_extra(self) -> None:
        self._drag_start_extra = None
        save_layout_settings(self._layout_settings,
                             {"rooms_extra_width": round(self._rooms_extra, 1)})

    def _reset_rooms_extra(self) -> None:
        self._rooms_extra = 0.0
        self._room_shape = None
        self._layout_rooms()
        self._save_rooms_extra()

    def _right_column_width(self) -> int:
        return max(self.rooms_card.sizeHint().width(),
                   self.selection_card.sizeHint().width())

    def _fix_right_column_width(self) -> None:
        """Η δεξιά στήλη παίρνει μόνο όσο πλάτος χρειάζεται."""
        column_width = self._right_column_width()
        if self.rooms_area.width() != column_width:
            self.rooms_area.setFixedWidth(column_width)
        if self.selection_card.width() != column_width:
            self.selection_card.setFixedWidth(column_width)

    def _refresh_text(self, phase: str) -> None:
        """Α4: κλειδωμένο όσο διαρκεί η ανακοίνωση· μετά «Χωρίς κείμενο» και κενό."""
        busy = phase != PHASE_IDLE
        if self._text_phase not in (None, PHASE_IDLE) and not busy:
            self.text_box.reset()
        self._text_phase = phase
        self.text_box.set_locked(busy)

    def _refresh_announcement(self) -> None:
        mic = self.mic
        phase = mic.phase
        self._refresh_text(phase)
        ending = phase == PHASE_END
        self.announce_button.set_live(mic.live or ending)
        self.announce_button.set_chime(phase in (PHASE_START, PHASE_END), ending)
        self.announce_button.set_muted(mic.muted)
        self.live_badge.setVisible(mic.live or ending)
        # Σε ενεργή ανακοίνωση το κουμπί λήξης είναι πάντα διαθέσιμο.
        self.announce_button.setEnabled(mic.live or mic.can_start or ending)
        self.announce_button.setCursor(Qt.CursorShape.ArrowCursor if ending
                                       else Qt.CursorShape.PointingHandCursor)
        self.announce_button.setToolTip(
            "Λήξη ανακοίνωσης" if mic.live else "Έναρξη ανακοίνωσης")

        self.preview_button.blockSignals(True)
        self.preview_button.setChecked(mic.preview)
        self.preview_button.blockSignals(False)
        self.preview_button.setEnabled(mic.preview or mic.can_preview)
        self.mute_button.blockSignals(True)
        self.mute_button.setChecked(mic.muted)
        self.mute_button.blockSignals(False)
        self._update_mute_button()

        self.meter.set_fraction(meter_fraction(mic.level()))

        if self.notice and self.clock() - self.notice[1] > NOTICE_SECONDS:
            self.notice = None
        if mic.error:
            text, state = f"Σφάλμα μικροφώνου: {mic.error}", "error"
        elif self.notice:
            text, state = self.notice[0], "error"
        elif phase == PHASE_START:
            text, state = HINT_CHIME_START, "chime"
        elif ending:
            text, state = HINT_CHIME_END, "chime"
        elif mic.live:
            text, state = (HINT_LIVE_MUTED if mic.muted else HINT_LIVE), "idle"
        elif mic.muted:
            text, state = HINT_MUTED, "idle"
        elif mic.preview:
            text, state = HINT_PREVIEW, "idle"
        else:
            text, state = HINT_IDLE, "idle"
        self.hint.setText(text)
        _repolish(self.hint, state=state)

    def _update_mute_button(self) -> None:
        muted = self.mute_button.isChecked()
        self.mute_button.setText("Άρση σίγασης" if muted else "Σίγαση μικροφώνου")
        name = "mic" if muted else "mic_off"
        self.mute_button.setIcon(icons.icon(name, theme.PRIMARY if muted else theme.TEXT,
                                            disabled_color=theme.TEXT_MUTED,
                                            size=px(theme.ICON)))

    # --- επαναφορά από backup (Ρυθμίσεις → Συντήρηση) ------------------------
    def restart_for_scale(self) -> None:
        """Ρυθμίσεις → Εμφάνιση: η νέα κλίμακα ισχύει με επανεκκίνηση (όχι σε ζωντανή)."""
        restart = self._maintenance_options.get("restart")
        if self.mic.live or restart is None:
            return
        self.timer.stop()
        restart()

    def restore_blocked(self) -> str | None:
        if self.mic.live:
            return "Τερματίστε πρώτα τη ζωντανή ανακοίνωση."
        return None

    def start_restore(self, request) -> None:
        """Σταματά την εξυπηρέτηση, επαναφέρει και ξεκινά ξανά (GuiRuntime)."""
        from director.qt_maintenance import run_restore
        options = self._maintenance_options
        warn = options.get("warn") or (lambda text: QMessageBox.warning(self, "Επαναφορά", text))
        self.timer.stop()
        self.restore_succeeded = run_restore(
            self, self.maintenance, request,
            stop_serving=options.get("stop_serving", lambda: None),
            restart=options.get("restart", lambda: None), warn=warn)

    def set_close_to_tray(self, enabled: bool) -> None:
        if enabled and QSystemTrayIcon.isSystemTrayAvailable():
            if self.tray is None:
                from director.qt_tray import ManagerTray
                self.tray = ManagerTray(self)
            self.tray.show()
        elif self.tray is not None:
            self.tray.hide()

    def closeEvent(self, event) -> None:
        if (self.tray is not None and self.tray.isVisible()
                and QSystemTrayIcon.isSystemTrayAvailable()):
            self.hide()
            event.ignore()
            return
        self.timer.stop()
        if self.accounts is not None:
            self.accounts.close()
        self.mic.shutdown()
        super().closeEvent(event)


def system_font_pt(app: QApplication) -> float | None:
    """Μέγεθος γραμματοσειράς συστήματος σε points (None αν είναι άγνωστο)."""
    font = app.font()
    if font.pointSizeF() > 0:
        return font.pointSizeF()
    screen = app.primaryScreen()
    if font.pixelSize() > 0 and screen is not None:
        return font.pixelSize() * 72 / screen.logicalDotsPerInch()
    return None


def create_application(argv: list[str] | None = None, *,
                       base_pt: float | None = None,
                       ui_scale: int | None = None) -> QApplication:
    """QApplication με το κοινό στυλ. `base_pt` μόνο για δοκιμές/στιγμιότυπα.

    `ui_scale`: κλίμακα περιβάλλοντος σε % (Ρυθμίσεις → Εμφάνιση)· None = 100%.
    """
    global _metrics, _ui_scale
    set_app_id(app_id.MANAGER)  # εικονίδιο στη γραμμή εργασιών, όχι της Python (Windows)
    app = QApplication.instance() or QApplication(argv or [])
    app.setApplicationName("School Intercom")
    app.setWindowIcon(icons.app_icon())
    app.setStyle(app_style())  # Fusion + «Άκυρο» τέρμα δεξιά (shared/ui/style.py)
    _ui_scale = ui_scale or theme.UI_SCALE_DEFAULT
    # Η γραμματοσειρά του συστήματος μετριέται μία φορά: μετά το setFont παρακάτω το
    # app.font() είναι η δική μας (σημαντικό όταν η κλίμακα ξαναεφαρμόζεται, π.χ. δοκιμές).
    system_pt = app.property("schSystemFontPt")
    if system_pt is None:
        system_pt = system_font_pt(app) or 0.0
        app.setProperty("schSystemFontPt", system_pt)
    _metrics = (theme.Metrics(base_pt * _ui_scale / 100) if base_pt else
                theme.metrics_for(system_pt or None, _ui_scale))
    font = app.font()
    font.setPointSizeF(_metrics.font_pt())
    app.setFont(font)
    app.setStyleSheet(theme.stylesheet(_metrics))
    return app


def current_metrics() -> theme.Metrics:
    return _metrics


def current_ui_scale() -> int:
    """Η κλίμακα (%) με την οποία φτιάχτηκε το τρέχον QApplication."""
    return _ui_scale


def release_window(window: QWidget) -> None:
    """Καταστρέφει το παράθυρο όσο ζει ακόμη το QApplication.

    Χωρίς αυτό, στην έξοδο της συνάρτησης η Python μπορεί να καταστρέψει
    πρώτα το QApplication και μετά τα widgets, με crash κατά το κλείσιμο.
    """
    import shiboken6
    if shiboken6.isValid(window):
        accounts = getattr(window, "accounts", None)
        if accounts is not None:
            accounts.close()
        shiboken6.delete(window)


def open_messages_store(folder: Path, layout_settings: Path | None):
    """Μηνύματα στην εκκίνηση: κρυπτογραφημένο αρχείο δίπλα στο μητρώο. Αν είναι ενεργά,
    η υπηρεσία ανοίγει με το κλειδί αυτού του υπολογιστή· η σελίδα μένει κλειδωμένη."""
    from director.messages_store import MessagesStore
    messages = MessagesStore(folder)
    if load_layout_settings(layout_settings).get("messages_enabled", False):
        if not messages.auto_unlock() and messages.exists():
            print("[Manager] Μηνύματα: το αρχείο δεν άνοιξε με το κλειδί αυτού του "
                  "υπολογιστή· ανοίγει με τον κωδικό στη σελίδα «Μηνύματα».", flush=True)
    return messages


class GuiRuntime:
    """Τα μέρη του Director με GUI: θύρα Clients, ανακάλυψη, εγγραφή, τελευταία σύνδεση.

    Το χρησιμοποιεί το `run_qt_gui` και η αυτόματη πραγματική δοκιμή
    (tools/security_gui_live_test.py), ώστε να δοκιμάζεται το ίδιο παράθυρο.
    """

    def __init__(self, args, *, accept_clients, stream_microphone,
                 enrollment=None, trust=None, last_seen=None, approvals=None, event_log=None,
                 security_options: dict | None = None,
                 release_lock: Callable[[], None] | None = None,
                 maintenance_options: dict | None = None,
                 role_options: dict | None = None,
                 quit_app: Callable[[], None] | None = None,
                 updates=None, updates_options: dict | None = None,
                 sounds_options: dict | None = None,
                 scenarios_options: dict | None = None):
        self.args = args
        self.sounds_options = sounds_options or {}
        #: Επιπλέον ορίσματα ScenariosPage (δοκιμές: dialog_hook, choose_open, ...).
        self.scenarios_options = scenarios_options or {}
        # Φάση 5B2: θύρα ενημερώσεων Client· 5B3: Ρυθμίσεις → «Ενημερώσεις».
        self.updates = updates
        self.updates_options = updates_options or {}
        # Αφήνει το manager.lock πριν από επαναφορά μέσα από το GUI (Ρυθμίσεις → Συντήρηση).
        self.release_lock = release_lock
        self.maintenance_options = maintenance_options or {}
        # Για δοκιμές: dialog_hook/inform των διαλόγων Κύριου/Εφεδρικού.
        self.role_options = role_options or {}
        self.quit_app = quit_app or (lambda: QApplication.instance().quit())
        self.restart_requested = False
        self._stopped = False
        self.accept_clients = accept_clients
        self.enrollment = enrollment
        self.trust = trust
        self.last_seen = last_seen
        self.approvals = approvals
        self.security_options = security_options
        # Ρυθμίσεις εμφάνισης δίπλα στο μητρώο (π.χ. ~/.school-intercom/director-gui.json).
        self.layout_settings = gui_settings_path(args)
        self.stop = threading.Event()
        self.broadcaster = AudioBroadcaster(max_clients=MAX_CLIENTS,
                                            on_event=lambda s: print(s, flush=True))
        if trust is not None and hasattr(trust, "attach"):
            trust.attach(self.broadcaster)   # 5C2: αιτήματα αλλαγής από Clients
        # Α2: ήχοι έναρξης/λήξης στους επιλεγμένους Clients (και εδώ, αν ζητήθηκε).
        from director.sounds_view import LocalOption
        path = self.layout_settings
        self.sounds_local = LocalOption(
            load_layout_settings(path).get("sounds_local", True),
            lambda value: save_layout_settings(path, {"sounds_local": value}))
        self.chimes = None
        if self.updates is not None and getattr(self.updates, "sounds", None) is not None:
            from director.chimes import AnnouncementChimes
            from shared.chime import ChimePlayer
            self.chimes = AnnouncementChimes(self.updates.sounds.store, self.broadcaster,
                                             ChimePlayer(),
                                             local=lambda: self.sounds_local.value)
        # Α4: Ιστορικό ανακοινώσεων δίπλα στο μητρώο (logs/announcements.jsonl).
        # Το ``main`` δίνει το ίδιο αρχείο που γράφει και τα γεγονότα υπολογιστών.
        self.announcement_log = event_log
        registry_file = getattr(args, "registry_file", None)
        if registry_file is not None:
            # Σειρά αιθουσών (room-order.json δίπλα στο μητρώο): ισχύει σε όλες τις σελίδες.
            from director import room_order
            room_order.activate(room_order.RoomOrderStore(room_order.order_path(registry_file)))
        if self.announcement_log is None and registry_file is not None:
            from director.announcement_log import AnnouncementLog, log_path
            self.announcement_log = AnnouncementLog(log_path(Path(registry_file).parent)).load()
        self.microphone = DirectorMicrophone(stream_microphone, self.broadcaster,
                                             device=args.device, latency=args.latency,
                                             chimes=self.chimes, log=self.announcement_log)
        # Σενάρια: εκτέλεση (μόνο όσο εξυπηρετεί ο Κύριος) και Ιστορικό.
        self.runner = getattr(self.updates, "runner", None)
        if self.runner is not None:
            self.runner.history = self.announcement_log
            self.microphone.sequence.runner = self.runner
        self.window: DirectorWindow | None = None
        self.controller = None
        self.watcher = None
        self.network = None

    def start(self) -> DirectorWindow:
        from director.security import SecurityModel, track_last_seen
        from shared.discovery import DISCOVERY_PORT
        args = self.args
        identifier = director_id(args.director_id_file)
        inst = str(uuid.uuid4())
        registry = self.trust.registry if self.trust is not None else None
        security = None
        if self.last_seen is not None:
            self.last_seen_thread = threading.Thread(
                target=track_last_seen, args=(self.last_seen, self.broadcaster, self.stop),
                daemon=True, name="director-gui-last-seen")
            self.last_seen_thread.start()
            if self.enrollment is not None and self.trust is not None:
                security = SecurityModel(self.enrollment, self.trust, self.broadcaster,
                                         self.last_seen, approvals=self.approvals)
        if registry is not None:
            self.watcher = BeaconWatcher(
                registry.snapshot()["school_id"], inst,
                port=getattr(args, "watch_port", None) or args.discovery_port)
            self.network = SocketServingService(
                args, identifier=identifier, inst=inst, registry=registry,
                accept_clients=self.accept_clients, broadcaster=self.broadcaster,
                enrollment=self.enrollment, updates=self.updates)
            self.controller = ServingController(
                manager_state_path(args.registry_file), self.watcher,
                start_network=self.network.start, stop_network=self.network.stop,
                change_enrollment=self.network.change_enrollment,
                check_seconds=getattr(args, "start_check_seconds", 3.0))
            self.watcher.start()
            self.controller.startup()

        maintenance = None
        tls_cert, tls_key = getattr(args, "tls_cert", None), getattr(args, "tls_key", None)
        if registry is not None and tls_cert is not None and tls_key is not None:
            from director.maintenance import MaintenanceModel
            trust = self.trust
            # Εισαγωγή μητρώου στον Manager που τρέχει (ανανέωση mTLS, αποσυνδέσεις).
            importer = (None if trust is None else
                        lambda path, **kw: trust.import_registry(path, self.broadcaster, **kw))
            maintenance = MaintenanceModel(args.registry_file, tls_cert, tls_key,
                                           registry_version=lambda: registry.version,
                                           importer=importer,
                                           update_trusted_keys=getattr(
                                               args, "update_trusted_key", None))
        role = None
        if self.controller is not None:
            from director.security import RoleModel
            trust = self.trust
            role = RoleModel(manager_state_path(args.registry_file), self.controller,
                             self.watcher, registry_version=lambda: registry.version,
                             reported=(trust.reported if trust is not None
                                       else (lambda: None)),
                             accept_current=(trust.accept_current if trust is not None
                                             else None))
        updates_model = None
        if self.updates is not None and security is not None:
            from director.manager_state import load as load_manager_role
            from director.updates_view import UpdatesModel
            state_file = manager_state_path(args.registry_file)
            updates_model = UpdatesModel(
                self.updates.store, self.updates.status, rooms=security.rooms,
                primary=lambda: load_manager_role(state_file).role == "primary")
            security.update_versions = updates_model.versions
        sounds_model = None
        if self.updates is not None and getattr(self.updates, "sounds", None) is not None:
            from director.sounds_view import SoundsModel
            distributor = self.updates.sounds
            sounds_model = SoundsModel(distributor.store, local=self.sounds_local)
        scenarios = None
        distributor = getattr(self.updates, "scenarios", None)
        if distributor is not None:
            broadcaster = self.broadcaster
            scenarios = {"store": distributor.store, "runner": self.runner,
                         "automatic": getattr(self.updates, "automatic_schedule", None),
                         "missing": lambda scenario: distributor.missing_rooms(
                             scenario, broadcaster.clients_snapshot()),
                         **self.scenarios_options}
        options = {"stop_serving": self.stop_serving, "restart": self.request_restart,
                   **self.maintenance_options}
        registry_file = getattr(args, "registry_file", None)
        messages = (open_messages_store(Path(registry_file).parent, self.layout_settings)
                    if registry_file is not None else None)
        self.window = DirectorWindow(
            self.broadcaster, self.microphone,
            server_up=lambda: self.controller.active if self.controller is not None else False,
            security=security, security_options=self.security_options,
            layout_settings=self.layout_settings,
            maintenance=maintenance, maintenance_options=options,
            role=role, role_options=self.role_options,
            updates=updates_model, updates_options=self.updates_options,
            sounds=sounds_model, sounds_options=self.sounds_options,
            announcement_log=self.announcement_log, scenarios=scenarios,
            messages=messages)
        if self.controller is not None:
            # Μόνο μήνυμα στην κονσόλα· στο παράθυρο τη σύγκρουση τη δείχνει η κόκκινη
            # ειδοποίηση και η επάνω μπάρα (όχι αναδυόμενα παράθυρα).
            self._monitor_timer = QTimer(self.window)
            self._monitor_timer.timeout.connect(self.controller.poll_conflicts)
            self._monitor_timer.start(500)
            state = load_manager_state(manager_state_path(args.registry_file))
            if state.serving and not self.controller.active and self.watcher.others():
                # Η εξυπηρέτηση ήταν ενεργή αλλά άλλος Manager εξυπηρετεί ήδη.
                QTimer.singleShot(0, self.window.role_actions.offer_force)
        return self.window

    @property
    def server(self) -> socket.socket | None:
        return self.network.server if self.network is not None else None

    @property
    def threads(self) -> list[threading.Thread]:
        return self.network.threads if self.network is not None else []

    def stop_serving(self) -> None:
        """Σταματά Clients, εγγραφή και ανακάλυψη και αφήνει το manager.lock.

        Μετά από αυτό το `director.backup.restore` μπορεί να πάρει το κλείδωμα· το
        παράθυρο μένει ανοιχτό μόνο για την πρόοδο της επαναφοράς.
        """
        self._stop_all()
        if self.last_seen is not None:
            self.last_seen.flush()
        if self.release_lock is not None:
            self.release_lock()

    def request_restart(self) -> None:
        """Μετά την επαναφορά: κλείνει το παράθυρο· το main ξεκινά ξανά τον Manager."""
        self.restart_requested = True
        self.quit_app()

    def _stop_all(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        # Πρώτα STOP στους Clients, μετά κλείσιμο sockets και worker threads.
        self.microphone.shutdown()
        if self.controller is not None:
            self.controller.shutdown()
        if self.watcher is not None:
            self.watcher.close()
        if self.enrollment is not None:
            self.enrollment.stop()
        self.stop.set()
        thread = getattr(self, "last_seen_thread", None)
        if thread is not None:
            thread.join(timeout=2)
        self.broadcaster.close()
        if self.server is not None:
            self.server.close()
        for thread in self.threads:
            thread.join(timeout=1)

    def shutdown(self) -> None:
        if self.window is not None:
            release_window(self.window)
            self.window = None
        self._stop_all()


def run_qt_gui(args, *, accept_clients, stream_microphone, enrollment=None, trust=None,
               last_seen=None, release_lock=None, updates=None, approvals=None,
               event_log=None) -> bool:
    """Επιστρέφει True αν ζητήθηκε επανεκκίνηση (επαναφορά backup ή νέα κλίμακα)."""
    app = create_application(ui_scale=load_ui_scale(gui_settings_path(args)))
    runtime = GuiRuntime(args, accept_clients=accept_clients,
                         stream_microphone=stream_microphone, enrollment=enrollment,
                         trust=trust, last_seen=last_seen, release_lock=release_lock,
                         updates=updates, approvals=approvals, event_log=event_log)
    try:
        window = runtime.start()
        from director.qt_installed import InstalledControl, NetworkNotice
        runtime.installed_control = InstalledControl(runtime)
        network_notice = None
        import os
        if os.name == 'nt':
            network_notice = NetworkNotice(window.network_bar, window.network_button)
        if getattr(args, 'tray', False) and QSystemTrayIcon.isSystemTrayAvailable():
            window.set_close_to_tray(True)
            window.hide()
            app.setQuitOnLastWindowClosed(False)
        else:
            window.show()
        try:
            app.exec()
        finally:
            if network_notice is not None: network_notice.close()
    finally:
        runtime.shutdown()
    return runtime.restart_requested
