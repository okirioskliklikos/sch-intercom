"""Ρυθμίσεις → «Ήχοι» (Ζωντανή ανακοίνωση Α1, εγκεκριμένο mockup, ui-style.md §10).

Μία κάρτα «Ήχοι ανακοινώσεων» 760 px: ανά ήχο εικονίδιο, όνομα, αρχείο και διάρκεια στην
ίδια γραμμή, και τα κουμπιά σε δεύτερη γραμμή στοιχισμένα δεξιά. Μετά «Ένταση ανακοίνωσης»
(slider 40–100% ανά 5%, μέχρι δεξιά, «95%» δίπλα) και «Προτιμήσεις» (το κουτί «Οι ήχοι
ανακοινώσεων να ακούγονται και σε αυτόν τον υπολογιστή»). Mockup entasi/entasi-A7 (07/12/2026).
Η λογική είναι στο `director/sounds_view.py`.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QProgressBar, QPushButton, QSlider, QVBoxLayout, QWidget)

from director import sounds_view as sv
from director.qt_gui import ElidedLabel, _repolish, px
from director.qt_maintenance import _Busy, _card, _label, _set_elided
from director.sounds import SoundError
from shared import announcement_volume as av
from shared.ui import icons, theme

REFRESH_MS = 1000
PROGRESS_MS = 100


def _row_icon(name: str) -> QLabel:
    icon = QLabel()
    icon.setPixmap(icons.pixmap(name, theme.TEXT_MUTED, px(20)))
    icon.setFixedWidth(px(24))
    return icon


def _row_name(text: str) -> QLabel:
    label = _label(text, "soundName")
    label.setFixedWidth(px(theme.SOUNDS_NAME_COLUMN))
    return label


class VolumeLine(QFrame):
    """«Ένταση ανακοίνωσης»: slider 40–100% ανά 5% μέχρι δεξιά και η τιμή δίπλα.
    Η αλλαγή αποθηκεύεται όταν αφεθεί η λαβή (ή αμέσως με πληκτρολόγιο/κλικ)."""

    def __init__(self, model: sv.SoundsModel, parent=None):
        super().__init__(parent)
        self.model = model
        self.setObjectName("soundRow")
        box = QHBoxLayout(self)
        box.setContentsMargins(0, px(12), 0, px(12))
        box.setSpacing(px(14))
        box.addWidget(_row_icon("volume"))
        box.addWidget(_row_name(sv.TEXT_VOLUME))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setObjectName("volumeSlider")
        self.slider.setRange(av.MINIMUM, av.MAXIMUM)
        self.slider.setSingleStep(av.STEP)
        self.slider.setPageStep(av.STEP)
        self.slider.setAccessibleName(sv.TEXT_VOLUME)
        self.slider.setCursor(Qt.CursorShape.PointingHandCursor)
        box.addWidget(self.slider, 1)
        box.addSpacing(px(theme.SOUNDS_VALUE_GAP) - px(14))
        self.value = _label("", "soundName")
        self.value.setFixedWidth(self.value.fontMetrics().horizontalAdvance("100%") + px(2))
        box.addWidget(self.value)
        self.show_value(model.volume())
        self.slider.valueChanged.connect(self._moved)
        self.slider.sliderReleased.connect(self._save)

    def show_value(self, value: int) -> None:
        if self.slider.isSliderDown():
            return
        self.slider.blockSignals(True)
        self.slider.setValue(value)
        self.slider.blockSignals(False)
        self.value.setText(f"{value}%")

    def _moved(self, value: int) -> None:
        snapped = av.snap(value)
        if snapped != value:            # ανά 5% και με το ποντίκι
            self.slider.setValue(snapped)
            return
        self.value.setText(f"{snapped}%")
        if not self.slider.isSliderDown():
            self._save()

    def _save(self) -> None:
        value = self.model.set_volume(self.slider.value())
        self.value.setText(f"{value}%")


def _pill(text: str, icon: str) -> QPushButton:
    button = QPushButton(text)
    button.setObjectName("pill")
    button.setProperty("compact", "true")
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setIcon(icons.icon(icon, theme.TEXT, disabled_color=theme.TEXT_MUTED,
                              size=px(theme.ICON)))
    button.setIconSize(QSize(px(theme.ICON), px(theme.ICON)))
    return button


class SoundLine(QFrame):
    """Μία γραμμή ήχου (έναρξη, λήξη ή συναγερμός)."""

    def __init__(self, role: str, first: bool, parent=None):
        super().__init__(parent)
        self.role = role
        self.setObjectName("soundRowFirst" if first else "soundRow")
        grid = QGridLayout(self)
        grid.setContentsMargins(0, px(12), 0, px(12))
        grid.setHorizontalSpacing(px(14))
        grid.setVerticalSpacing(0)
        # Γραμμή 0: εικονίδιο, όνομα, αρχείο και διάρκεια στην ίδια γραμμή κειμένου.
        grid.addWidget(_row_icon(sv.ICONS[role]), 0, 0, Qt.AlignmentFlag.AlignVCenter)
        self.name = _label("", "soundName")
        self.name.setFixedWidth(px(theme.SOUNDS_NAME_COLUMN))
        grid.addWidget(self.name, 0, 1, Qt.AlignmentFlag.AlignVCenter)
        self.file = ElidedLabel("")
        self.file.setObjectName("soundFile")
        grid.addWidget(self.file, 0, 2, Qt.AlignmentFlag.AlignVCenter)
        grid.setColumnStretch(2, 1)
        self.duration = _label("", "soundDuration")
        self.duration.setFixedWidth(px(theme.SOUNDS_DURATION_COLUMN))
        self.duration.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(self.duration, 0, 3, Qt.AlignmentFlag.AlignVCenter)
        self.progress = QProgressBar()
        self.progress.setObjectName("updProgress")
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1000)
        self.progress.setFixedSize(px(theme.SOUNDS_PROGRESS), px(4))
        self.progress.hide()
        grid.addWidget(self.progress, 1, 2, Qt.AlignmentFlag.AlignLeft)
        self.error = _label("", "soundError")
        self.error.setWordWrap(True)
        self.error.setContentsMargins(0, px(8), 0, 0)
        self.error.hide()
        grid.addWidget(self.error, 2, 1, 1, 3)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, px(10), 0, 0)
        buttons.setSpacing(px(8))
        buttons.addStretch(1)
        self.play = _pill(sv.TEXT_PLAY, "play_outline")
        self.change = _pill(sv.TEXT_CHANGE, "folder")
        self.reset = _pill(sv.TEXT_DEFAULT, "restore")
        for button in (self.play, self.change, self.reset):
            buttons.addWidget(button)
        grid.addLayout(buttons, 3, 1, 1, 3)
        self.playing = False

    def show_row(self, row: sv.SoundRow) -> None:
        self.name.setText(row.title)
        _set_elided(self.file, row.file_text)
        _repolish(self.file, default="true" if row.default else "false")
        self.duration.setText(row.duration)
        self.error.setText(row.error or "")
        self.error.setVisible(bool(row.error))
        self.reset.setEnabled(not row.default)

    def set_playing(self, progress: float | None) -> None:
        playing = progress is not None
        if playing != self.playing:
            self.playing = playing
            self.play.setText(sv.TEXT_STOP if playing else sv.TEXT_PLAY)
            color = theme.PRIMARY if playing else theme.TEXT
            self.play.setIcon(icons.icon("stop" if playing else "play_outline", color,
                                         size=px(theme.ICON)))
            _repolish(self.play, playing="true" if playing else "false")
            self.progress.setVisible(playing)
        if playing:
            self.progress.setValue(int(progress * 1000))


class SoundsPanel(QWidget):
    """Το tab «Ήχοι». ``choose_open``/``player`` αντικαθίστανται στις δοκιμές."""

    def __init__(self, model: sv.SoundsModel, *,
                 choose_open: Callable[[QWidget, Path], Path | None] | None = None,
                 player=None, parent=None):
        super().__init__(parent)
        self.setObjectName("soundsBody")
        self.model = model
        self.choose_open = choose_open or self._choose_open
        self.player = player if player is not None else sv.LocalPlayer()
        self.folder = Path.home()
        self.playing_role: str | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, px(theme.SCROLL_GAP), 0)
        self.card, layout = _card(sv.TITLE)
        self.card.setFixedWidth(px(theme.SOUNDS_CARD))
        layout.setSpacing(0)
        self.lines: dict[str, SoundLine] = {}
        for index, row in enumerate(model.rows()):
            line = SoundLine(row.role, index == 0)
            line.play.clicked.connect(lambda _=False, role=row.role: self.toggle_play(role))
            line.change.clicked.connect(lambda _=False, role=row.role: self.change(role))
            line.reset.clicked.connect(lambda _=False, role=row.role: self.reset(role))
            layout.addWidget(line)
            self.lines[row.role] = line
        self.volume = VolumeLine(model)
        layout.addWidget(self.volume)
        self.local = None
        if model.local is not None:
            # Α2: τελευταία γραμμή «Προτιμήσεις», με την ίδια διαχωριστική γραμμή.
            row = QFrame()
            row.setObjectName("soundRow")
            box = QHBoxLayout(row)
            box.setContentsMargins(0, px(12), 0, 0)
            box.setSpacing(px(14))
            box.addWidget(_row_icon("settings"))
            box.addWidget(_row_name(sv.TEXT_PREFERENCES))
            self.local = QCheckBox(sv.TEXT_LOCAL)
            self.local.setChecked(model.local.value)
            self.local.toggled.connect(model.local.set)
            box.addWidget(self.local)
            box.addStretch(1)
            layout.addWidget(row)
        outer.addWidget(self.card, 0, Qt.AlignmentFlag.AlignLeft)
        outer.addStretch(1)
        self.refresh()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh)
        self._timer.start(REFRESH_MS)
        self._progress_timer = QTimer(self)
        self._progress_timer.timeout.connect(self._tick)

    def refresh(self) -> None:
        for row in self.model.rows():
            self.lines[row.role].show_row(row)
        self.volume.show_value(self.model.volume())   # π.χ. αλλαγή από τη γραμμή εντολών

    # -- ενέργειες ------------------------------------------------------------------
    def _choose_open(self, parent: QWidget, current: Path) -> Path | None:
        path, _ = QFileDialog.getOpenFileName(parent, sv.TEXT_CHOOSE, str(current), sv.FILTER)
        return Path(path) if path else None

    def change(self, role: str) -> None:
        chosen = self.choose_open(self, self.folder)
        if chosen is None:
            return
        self.folder = chosen.parent
        if self.playing_role == role:
            self.stop_playing()
        with _Busy():
            self.model.change(role, chosen)
        self.refresh()

    def reset(self, role: str) -> None:
        if self.playing_role == role:
            self.stop_playing()
        self.model.reset(role)
        self.refresh()

    def toggle_play(self, role: str) -> None:
        if self.playing_role == role:
            self.stop_playing()
            return
        self.stop_playing()
        row = next(item for item in self.model.rows() if item.role == role)
        try:
            self.player.play(row.path)
        except SoundError as exc:
            self.model.errors[role] = str(exc)
            self.refresh()
            return
        self.playing_role = role
        self.lines[role].set_playing(0.0)
        self._progress_timer.start(PROGRESS_MS)

    def stop_playing(self) -> None:
        self.player.stop()
        if self.playing_role is not None:
            self.lines[self.playing_role].set_playing(None)
        self.playing_role = None
        self._progress_timer.stop()

    def _tick(self) -> None:
        if self.playing_role is None:
            self._progress_timer.stop()
            return
        progress = self.player.progress
        if progress is None:
            self.stop_playing()
        else:
            self.lines[self.playing_role].set_playing(progress)

    def hideEvent(self, event) -> None:
        # Άλλη σελίδα/tab: η ακρόαση σταματά.
        self.stop_playing()
        super().hideEvent(event)
