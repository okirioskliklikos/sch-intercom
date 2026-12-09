"""Παράθυρο ανακοίνωσης στον Client (Ζωντανή ανακοίνωση Α3, PySide6).

Mockup: zontani-anakoinosi c-ribbon («Φάσμα») και A3/popup-apl («Απλό»), docs/ui-style.md §10.

- Παράθυρο με πλαίσιο συστήματος (τίτλος, εικονίδιο, ✕), περιεχόμενο 760×400 × κλίμακα (50% της οθόνης) στο κέντρο της
  οθόνης, πάντα από πάνω, και **παίρνει την εστίαση** (απόφαση χρήστη 1/12/2026· στα Windows
  με ``AttachThreadInput`` + ``SetForegroundWindow``, γιατί αλλιώς τα Windows μόνο
  αναβοσβήνουν το κουμπί στη γραμμή εργασιών).
- **Δεν κλείνει όσο διαρκεί η ανακοίνωση** (✕, Alt+F4 αγνοούνται)· ο ήχος έτσι κι αλλιώς δεν
  εξαρτάται από το παράθυρο. Μετά το τέλος κλείνει μόνο του σε 1 s (ανακοίνωση χωρίς κείμενο)·
  το ✕ σε αυτό το διάστημα το κρύβει.
- Ο timer του animation (25 fps) τρέχει μόνο όσο φαίνεται το παράθυρο.
- Α4, ανακοίνωση με κείμενο: animation αριστερά (35%), κείμενο δεξιά. «Μαζί» από την αρχή,
  «Στο τέλος» μόλις τελειώσει. Με κείμενο **δεν κλείνει ποτέ μόνο του**: στο τέλος το
  animation σταματά, γράφει «Ολοκληρώθηκε · ΩΩ:ΛΛ» και κάτω δεξιά βγαίνει «Κλείσιμο».
- Τίτλος «Ανακοίνωση» σε όλες τις ανακοινώσεις (6/12/2026): με κείμενο πάνω στο κέντρο της
  περιοχής του κειμένου, που κεντράρεται κάθετα στο κέντρο του κύκλου· χωρίς κείμενο πάνω στο
  κέντρο του παραθύρου και ο κύκλος λίγο πιο κάτω.
- «Φάσμα» σε GPU (``qt_spectrum_gl``)· χωρίς OpenGL κατευθείαν «Απλό». Η σχεδίαση QPainter του
  «Φάσματος» εδώ μένει μόνο για τα μικρά καρέ του διαλόγου (ίδια εικόνα).
"""
from __future__ import annotations

from collections.abc import Callable
import random
import sys
import time

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QGuiApplication, QImage, QPainter, QPainterPath,
                           QPen, QPixmap, QPolygonF)
from PySide6.QtWidgets import QApplication, QFrame, QLabel, QPushButton, QScrollArea, QWidget

from client import popup as pp
from shared.ui import icons, theme

#: Αποχρώσεις του token ``spectrum`` στην κορδέλα (όπως το demo 33 που εγκρίθηκε).
_GLOW = (176, 117, 242)
_EDGE = (139, 72, 221)
_IDLE_FILL = (157, 101, 224)
_IDLE_EDGE = (115, 61, 195)
_RING = (91, 43, 173)
_BANDS = ((0, .30), (.08, .35), (.17, .40), (.25, .45), (.33, .50), (.42, .55), (.50, .60))


def _rgb(color: str) -> tuple[int, int, int]:
    value = QColor(color)
    return value.red(), value.green(), value.blue()


def _pen(rgb, alpha: int, width: float) -> QPen:
    result = QPen(QColor(*rgb, alpha), width)
    result.setCapStyle(Qt.PenCapStyle.RoundCap)
    result.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return result


class AnnouncementPopup(QWidget):
    """Το παράθυρο· ``begin`` στην αρχή της ανακοίνωσης, κλείνει μόνο του (``Presence``)."""

    #: (διάρκεια s, % CPU) στο τέλος μιας εμφάνισης με μέτρηση.
    measured = Signal(float, float)
    closed = Signal()

    def __init__(self, taps: pp.Taps, choice: pp.AnimationChoice, presence: pp.Presence, *,
                 scale: float = 1.0, cpu: pp.CpuMeter | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 rng: random.Random | None = None,
                 gl: Callable[[], dict | None] | None = None):
        flags = (Qt.WindowType.Window | Qt.WindowType.CustomizeWindowHint |
                 Qt.WindowType.WindowTitleHint | Qt.WindowType.WindowSystemMenuHint |
                 Qt.WindowType.WindowCloseButtonHint | Qt.WindowType.WindowStaysOnTopHint)
        super().__init__(None, flags)
        self._window_flags = flags
        #: Σενάρια (c1): στήλη μέσα στο παράθυρο σεναρίου αντί για δικό του παράθυρο.
        self.embedded = False
        self.setObjectName("announcementPopup")
        self.setWindowTitle(pp.TITLE)
        self.setWindowIcon(icons.app_icon())
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        #: Πόσες φορές αγνοήθηκε ✕/Alt+F4 όσο έπαιζε η ανακοίνωση (για δοκιμές).
        self.close_blocked = 0
        self.taps = taps
        self.choice = choice
        self.presence = presence
        self.cpu = cpu or pp.CpuMeter()
        self.clock = clock
        self.rng = rng or random.Random()
        self.scale = scale
        #: Κλίμακα του Client· η κλίμακα του παραθύρου βγαίνει από την οθόνη (fit_scale).
        self.base_scale = scale
        #: Μεγέθυνση μόνο του animation (όχι αποστάσεων/κειμένου)· 1 στα καρέ του διαλόγου.
        self.zoom = pp.ANIM_ZOOM
        #: Ελάχιστο πάχος γραμμών (px)· μόνο στα μικρά καρέ του διαλόγου.
        self.min_pen = 0.0
        self.setFixedSize(self.px(pp.POPUP_W), self.px(pp.CONTENT_H))
        self.mode = choice.mode
        self.frames = 0
        self.dismissed = False
        #: Χρόνοι εμφάνισης/κλεισίματος (µs, ίδιο ρολόι με το --test-report).
        self.opened_t: int | None = None
        self.closed_t: int | None = None
        self._started = 0.0
        self._last = 0.0
        self._reset_models()
        self._ripples: list[tuple[float, float]] = []
        self._ribbon = np.zeros(pp.POINTS)
        self._bumps: list[np.ndarray] = []
        self._layer: QImage | None = None
        self._speaker: QPixmap | None = None
        #: «Φάσμα» σε GPU (απόφαση χρήστη 1/12/2026)· ``gl()`` → πληροφορίες OpenGL ή None.
        self.gl_probe = gl if gl is not None else _gl_probe
        self.stage: QWidget | None = None
        self._stage_failed = False
        # Α4: κείμενο ({id, mode, text} ή None), τέλος ανακοίνωσης με κείμενο, κουμπί.
        self.text_data: dict | None = None
        self.ended = False
        self.ended_at: float | None = None
        #: "auto" (1 s μετά το τέλος), "x" (✕), "button" («Κλείσιμο»).
        self.close_reason: str | None = None
        self.text_view = QScrollArea(self)
        self.text_view.setObjectName("popupText")
        self.text_view.setFrameShape(QFrame.Shape.NoFrame)
        self.text_view.setWidgetResizable(True)
        self.text_view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.text_view.setStyleSheet("QScrollArea#popupText, QScrollArea#popupText > QWidget"
                                     " > QWidget { background: transparent; }")
        self.text_label = QLabel()
        self.text_label.setWordWrap(True)
        self.text_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.text_label.setTextFormat(Qt.TextFormat.PlainText)
        self.text_label.setStyleSheet(f"color: {theme.TEXT}; background: transparent;")
        self.text_view.setWidget(self.text_label)
        self.text_view.hide()
        # Τίτλος «Ανακοίνωση» σε όλες τις ανακοινώσεις (6/12/2026).
        self.heading = QLabel(pp.HEADING, self)
        self.heading.setObjectName("popupHeading")
        self.heading.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.close_button = QPushButton(pp.CLOSE, self)
        self.close_button.setObjectName("primaryAction")
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.clicked.connect(self.close_now)
        self.close_button.hide()
        self.timer = QTimer(self)
        self.timer.setInterval(1000 // pp.FPS)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)   # Windows: αλλιώς ~20 fps
        self.timer.timeout.connect(self.tick)

    def px(self, value: float) -> int:
        return max(1, int(value * self.scale + 0.5))

    @property
    def ascale(self) -> float:
        """Κλίμακα του animation: του παραθύρου × ANIM_ZOOM."""
        return self.scale * self.zoom

    def apx(self, value: float) -> int:
        return max(1, int(value * self.ascale + 0.5))

    def _w(self, width: float) -> float:
        return max(width * self.ascale, self.min_pen)

    def _reset_models(self) -> None:
        self.meter = pp.LevelMeter()
        self.ripples = pp.Ripples(self.rng)
        self.spectrum = pp.Spectrum()
        self.idle = pp.IdleBumps(self.rng)

    # --- κύκλος ζωής -------------------------------------------------------------------
    def begin(self, text: dict | None = None) -> None:
        """Νέα ανακοίνωση: animation από τη ρύθμιση, κέντρο οθόνης, χωρίς ενεργοποίηση.
        ``text``: Α4, {id, mode, text} ή None."""
        self.mode = self.choice.mode
        self.text_data = dict(text) if text and text.get("text") else None
        self.ended = False
        self.ended_at = None
        self.close_reason = None
        self.close_button.hide()
        self.text_label.setText(self.text_data["text"] if self.text_data else "")
        self.dismissed = False
        self.frames = 0
        self._reset_models()
        self._started = self._last = self.clock()
        self.opened_t, self.closed_t = time.monotonic_ns() // 1000, None
        # CPU κάθε εμφάνισης (και του «Απλού»), μόνο για αναφορά/δοκιμές· ο κανόνας 15%
        # αφορά μόνο τη μέτρηση self.cpu του «Φάσματος».
        self._usage_meter = pp.CpuMeter(cpus=self.cpu.cpus)
        self._usage_meter.start()
        self.usage = None
        if self.mode == pp.SPECTRUM and not self._spectrum_stage():
            self.mode = pp.SIMPLE
        if self.stage is not None:
            self.stage.setVisible(self.mode == pp.SPECTRUM)
        if self.mode == pp.SPECTRUM and self.choice.should_measure:
            self.cpu.start()
        if self.embedded:
            self._apply_layout()
            self.show()
        else:
            self._fit_to_screen()
            self._apply_layout()
            self._center()
            self.show()
            self.raise_()
            self.activateWindow()
            _force_foreground(self)
        self.timer.start()
        self.tick()

    def embed_in(self, host: QWidget | None, width: int = 0, height: int = 0) -> None:
        """Σενάρια (c1): η ανακοίνωση γίνεται η αριστερή στήλη (35 %) του παραθύρου σεναρίου,
        με την ίδια διάταξη που έχει δίπλα σε κείμενο· ``None`` → ξανά δικό της παράθυρο."""
        if host is None:
            if not self.embedded:
                return
            self.hide()
            self.embedded = False
            self.setParent(None, self._window_flags)
            self.scale = self.base_scale
            self._layer = None
            self._speaker = None
            self.setFixedSize(self.px(pp.POPUP_W), self.px(pp.CONTENT_H))
            if self.stage is not None:
                self.stage.scale = self.ascale
                self.stage.setGeometry(self.stage_rect())
            return
        self.embedded = True
        if self.parent() is not host:
            self.setParent(host, Qt.WindowType.Widget)
        self.scale = max(0.3, width / pp.EMBEDDED_WIDTH)
        self.zoom = 1.0
        self._layer = None
        self._speaker = None
        self.setFixedSize(max(1, width), max(1, height))
        if self.stage is not None:
            self.stage.scale = self.ascale
            self.stage.setGeometry(self.stage_rect())

    def _spectrum_stage(self) -> bool:
        """Η περιοχή OpenGL του «Φάσματος»· χωρίς OpenGL → μόνιμα «Απλό» (False)."""
        if self.stage is not None and not self._stage_failed:
            return True
        if self.stage is not None:
            # Ο χρήστης ξαναδιάλεξε «Φάσμα» μετά από αποτυχία shader/οδηγού: το παλιό widget
            # έμεινε με ok=False και δεν θα ζωγράφιζε ποτέ. Νέο widget, νέα προσπάθεια· αν
            # αποτύχει ξανά, το _gl_failed γυρίζει πάλι μόνιμα στο «Απλό».
            self.stage.hide()
            self.stage.setParent(None)
            self.stage.deleteLater()
            self.stage = None
        self._stage_failed = False
        info = self.gl_probe()
        if info is None:
            self.choice.no_gl("χωρίς OpenGL")
            return False
        try:
            from client.qt_spectrum_gl import SpectrumGL
        except ImportError as exc:
            self.choice.no_gl(f"χωρίς Qt OpenGL: {exc}")
            return False
        self.stage = SpectrumGL(self.ascale, self)
        self.stage.setGeometry(self.stage_rect())
        self.stage.failed.connect(self._gl_failed)
        self.heading.raise_()              # ο τίτλος πάντα πάνω από την επιφάνεια OpenGL
        return True

    def _gl_failed(self, error: str) -> None:
        """Ο shader/οδηγός απέτυχε: αυτή η ανακοίνωση συνεχίζει με «Απλό», και μόνιμα."""
        print(f"[Client] «Φάσμα» σε OpenGL απέτυχε: {error.strip()[:300]}", flush=True)
        self.cpu.stop()                      # η μέτρηση δεν αφορά το «Φάσμα»
        self._stage_failed = True
        self.choice.no_gl("σφάλμα OpenGL")
        self.mode = pp.SIMPLE
        if self.stage is not None:
            self.stage.hide()
        self.update()

    def _fit_to_screen(self) -> None:
        """Μέγεθος ανάλογο της οθόνης (απόφαση χρήστη 2/12/2026): animation και αποστάσεις
        μεγαλώνουν, το κείμενο μένει στο μέγεθος γραμμάτων του Client."""
        screen = QGuiApplication.primaryScreen()
        width = screen.availableGeometry().width() if screen is not None else 0
        scale = pp.fit_scale(self.base_scale, width)
        if abs(scale - self.scale) < 1e-6 and self.width() == self.px(pp.POPUP_W):
            return
        self.scale = scale
        self._layer = None
        self._speaker = None
        self.setFixedSize(self.px(pp.POPUP_W), self.px(pp.CONTENT_H))
        if self.stage is not None:
            self.stage.scale = self.ascale
            self.stage.setGeometry(self.stage_rect())

    def _center(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        self.move(area.x() + (area.width() - self.width()) // 2,
                  area.y() + (area.height() - self.height()) // 2)

    def _stop_meters(self) -> None:
        """Τέλος του animation: η μέτρηση CPU κλείνει εδώ (μία φορά ανά εμφάνιση)."""
        self.timer.stop()
        result = self.cpu.stop()
        meter = getattr(self, "_usage_meter", None)
        if meter is not None:
            self.usage = meter.stop()
            self._usage_meter = None
        if result is not None:
            seconds, percent = result
            self.measured.emit(seconds, percent)
            self.choice.measured(seconds, percent)

    def finish(self, reason: str = "auto") -> None:
        """Τέλος εμφάνισης (μόνο του, ✕ ή «Κλείσιμο»)."""
        self._stop_meters()
        self.close_reason = reason
        self.hide()
        self.closed_t = time.monotonic_ns() // 1000
        self.closed.emit()

    def close_now(self) -> None:
        """«Κλείσιμο» (Α4): μόνο αφού τελειώσει η ανακοίνωση."""
        if self.presence.playing():
            return
        self.finish("button")

    def _end_with_text(self) -> None:
        """Α4: τέλος ανακοίνωσης με κείμενο· μένει ανοιχτό με «Κλείσιμο»."""
        self.ended = True
        self.ended_at = time.time()
        self._stop_meters()
        self._ripples = []
        self._ribbon = np.zeros(pp.POINTS)
        self._bumps = []
        if self.stage is not None:
            self.stage.set_shape(self._ribbon, self._bumps)
        self._apply_layout()
        self.close_button.show()
        self.update()

    # --- διάταξη με κείμενο (Α4) ----------------------------------------------------------
    @property
    def split(self) -> bool:
        return pp.text_visible(self.text_data, self.ended)

    def anim_center_x(self) -> float:
        return self.width() * pp.SPLIT_ANIM / 2 if self.split else self.width() / 2

    def separator_x(self) -> int:
        return int(self.width() * pp.SPLIT_ANIM)

    def _apply_layout(self) -> None:
        """Θέσεις κειμένου/κουμπιού/animation· το animation ×ANIM_ZOOM μόνο χωρίς κείμενο."""
        zoom = 1.0 if self.split or self.embedded else pp.ANIM_ZOOM
        if zoom != self.zoom:
            self.zoom = zoom
            self._layer = None
            self._speaker = None
        if self.stage is not None:
            self.stage.scale = self.ascale
            self.stage.setGeometry(self.stage_rect())
        # Το κείμενο έχει το μέγεθος γραμμάτων του Client (μόνο η «Κλίμακα» της εφαρμογής το
        # ορίζει· δεν μεγαλώνει ποτέ με την οθόνη ή το παράθυρο, απόφαση χρήστη 2/12/2026).
        # Έντονα, χωρίς μεγαλύτερα γράμματα (απόφαση χρήστη 4/12/2026).
        bold = QFont(QApplication.font())
        bold.setWeight(QFont.Weight(pp.TEXT_WEIGHT))
        self.text_label.setFont(bold)
        self.close_button.adjustSize()
        top, right, bottom, left = (self.px(v) for v in pp.TEXT_PAD)
        x = self.separator_x() + 1 + self.px(pp.SEPARATOR_GAP) + left
        bottom_edge = self.height() - bottom
        if self.ended:
            button = self.close_button.sizeHint()
            self.close_button.setGeometry(self.width() - right - button.width(),
                                          bottom_edge - button.height(),
                                          button.width(), button.height())
            bottom_edge -= button.height() + self.px(12)
        # Τίτλος: γράμματα του Client × HEADING_FONT (μόνο η «Κλίμακα», όπως το κείμενο).
        pt = QApplication.font().pointSizeF() * pp.HEADING_FONT
        self.heading.setStyleSheet(f"color: {theme.TEXT}; background: transparent;"
                                   f" font-size: {pt:.1f}pt; font-weight: {pp.HEADING_WEIGHT};")
        self.heading.adjustSize()
        if self.embedded:
            heading_x = (self.width() - self.heading.width()) // 2
            heading_y = self.px(pp.HEADING_TOP_SOLO)
        elif self.split:
            area = self.separator_x() + 1
            heading_x = area + (self.width() - area - self.heading.width()) // 2
            heading_y = top
        else:
            heading_x = (self.width() - self.heading.width()) // 2
            heading_y = self.px(pp.HEADING_TOP_SOLO)
        self.heading.move(heading_x, heading_y)
        # Κείμενο: όλο το πλάτος, κεντραρισμένο κάθετα στο κέντρο του κύκλου· μεγάλο κείμενο
        # ξεκινά κάτω από τον τίτλο και κυλάει.
        width = max(1, self.width() - right - x)
        first = heading_y + self.heading.height() + self.px(pp.HEADING_GAP)
        needed = self.text_label.heightForWidth(width)
        y = max(first, self.center_y() - needed // 2)
        y = max(first, min(y, bottom_edge - needed))
        self.text_view.setGeometry(x, y, width, max(1, bottom_edge - y))
        self.text_view.setVisible(self.split)

    def center_y(self) -> int:
        """Κέντρο του animation· χωρίς κείμενο πιο κάτω, κάτω από τον τίτλο."""
        if self.embedded:
            return self.height() // 2
        return self.px(pp.CENTER_Y if self.split else pp.CENTER_Y_SOLO)

    def caption_y(self) -> int:
        if self.embedded:
            return self.height() - self.px(pp.EMBEDDED_CAPTION_BOTTOM)
        return self.px(pp.CAPTION_Y if self.split else pp.CAPTION_Y_SOLO)

    def changeEvent(self, event) -> None:   # noqa: N802 (Qt)
        """Ελαχιστοποίηση όσο παίζει η ανακοίνωση (Linux: το κουμπί το βάζει ο window manager)
        → επαναφορά. Στο Wayland ο Qt δεν μαθαίνει την ελαχιστοποίηση, οπότε εκεί δεν πιάνει."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and self.isMinimized() \
                and self.presence.playing():
            self.close_blocked += 1
            QTimer.singleShot(0, self.showNormal)

    def closeEvent(self, event) -> None:   # noqa: N802 (Qt)
        """✕/Alt+F4: αγνοείται όσο παίζει η ανακοίνωση· μετά κρύβει (όπως το αυτόματο κλείσιμο)."""
        event.ignore()
        if not self.isVisible():
            return
        if self.presence.playing():
            self.close_blocked += 1
            return
        self.dismiss()

    def dismiss(self) -> None:
        """✕: κρύβεται μέχρι την επόμενη ανακοίνωση· ο ήχος δεν σταματά."""
        self.dismissed = True
        self.finish("x")

    # --- animation -----------------------------------------------------------------------
    def tick(self) -> None:
        now = self.clock()
        dt = min(0.2, max(0.0, now - self._last))
        self._last = now
        if self.mode == pp.SIMPLE:
            level = self.meter.update(self.taps.latest(pp.LEVEL_WINDOW), dt)
            self._ripples = self.ripples.update(now - self._started, level)
        else:
            levels = self.spectrum.update(self.taps.latest(pp.WINDOW))
            self._ribbon = pp.ribbon(levels)
            self._bumps = self.idle.update(now - self._started)
            if self.stage is not None:
                self.stage.set_shape(self._ribbon, self._bumps)
                self.stage.update()
        self.frames += 1
        # Μόνο η περιοχή του animation ξαναζωγραφίζεται (τίτλος/κείμενο μένουν).
        self.update(self.stage_rect())
        if self.presence.should_close():
            if self.text_data is not None:
                self._end_with_text()       # Α4: με κείμενο δεν κλείνει ποτέ μόνο του
            else:
                self.finish()

    # --- σχεδίαση ------------------------------------------------------------------------
    def stage_rect(self) -> QRect:
        half = self.apx(pp.RADIUS + pp.WAVE_HEIGHT + 6)
        center_y = self.center_y()
        center_x = int(self.anim_center_x())
        return QRect(center_x - half, center_y - half, 2 * half, 2 * half)

    def paintEvent(self, _event) -> None:   # noqa: N802 (Qt)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = self.width()
        painter.fillRect(self.rect(), QColor(theme.CARD_BG))
        center = QPointF(self.anim_center_x(), self.center_y())
        if self.split:
            line = self.separator_x()
            painter.fillRect(QRectF(line, self.px(pp.SEPARATOR_MARGIN), 1,
                                    self.height() - 2 * self.px(pp.SEPARATOR_MARGIN)),
                             QColor(theme.CARD_BORDER))
        if self.mode == pp.SIMPLE:
            self._paint_simple(painter, center)
        elif self.stage is None:
            self._paint_spectrum(painter, center)   # μόνο στα καρέ του διαλόγου
        caption = QFont(QApplication.font())
        painter.setFont(caption)
        painter.setPen(QColor(theme.TEXT_MUTED))
        column = self.separator_x() if self.split else width
        caption_text = pp.done_caption(self.ended_at) if self.ended else pp.CAPTION
        painter.drawText(QRectF(0, self.caption_y() - self.px(15), column, self.px(30)),
                         Qt.AlignmentFlag.AlignCenter, caption_text)
        painter.end()

    def _paint_simple(self, painter: QPainter, center: QPointF) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        for radius, alpha in self._ripples:
            color = QColor(theme.LIVE)
            color.setAlphaF(max(0.0, min(1.0, alpha)))
            painter.setBrush(color)
            painter.drawEllipse(center, radius * self.ascale, radius * self.ascale)
        painter.setPen(QPen(QColor(theme.LIVE_DARK), self._w(pp.CIRCLE_BORDER)))
        painter.setBrush(QColor(theme.LIVE))
        radius = pp.CIRCLE / 2 * self.ascale
        painter.drawEllipse(center, radius, radius)
        size = self.apx(pp.ICON_SIZE)
        if self._speaker is None or self._speaker.width() != size * 2:
            self._speaker = icons.pixmap("announcements", theme.WHITE, size, stroke_width=2.0)
        painter.drawPixmap(QPointF(center.x() - size / 2, center.y() - size / 2), self._speaker)

    def _contour(self, center: QPointF, span: np.ndarray) -> list[QPointF]:
        radius = (pp.RADIUS + span) * self.ascale
        xs = center.x() + radius * pp.COS
        ys = center.y() + radius * pp.SIN
        return [QPointF(x, y) for x, y in zip(xs.tolist(), ys.tolist())]

    def _outline(self, center: QPointF, span: np.ndarray) -> QPainterPath:
        path = QPainterPath()
        previous = False
        for point, active in zip(self._contour(center, span), (np.abs(span) > .22).tolist()):
            if active:
                if previous:
                    path.lineTo(point)
                else:
                    path.moveTo(point)
            previous = active
        return path

    @staticmethod
    def _band(painter: QPainter, outer: list[QPointF], inner: list[QPointF], rgb,
              alpha: int) -> None:
        path = QPainterPath()
        path.addPolygon(QPolygonF(outer + inner[::-1]))
        path.closeSubpath()
        painter.fillPath(path, QColor(*rgb, alpha))

    def _paint_spectrum(self, painter: QPainter, center: QPointF) -> None:
        main = _rgb(theme.SPECTRUM)
        circle = self._contour(center, np.zeros(pp.POINTS)) if self._bumps else []
        for span in self._bumps:
            self._band(painter, self._contour(center, span), circle, _IDLE_FILL, 90)
            painter.strokePath(self._outline(center, span), _pen(_IDLE_EDGE, 90, self._w(.9)))
        span = self._ribbon
        if span.max() > .22:
            side = self.apx(pp.SIDE)
            ratio = self.devicePixelRatioF()
            pixels = round(side * ratio)
            if self._layer is None or self._layer.width() != pixels:
                # Στην ανάλυση της οθόνης (π.χ. 125%), ώστε η κορδέλα να μη θολώνει.
                self._layer = QImage(pixels, pixels, QImage.Format.Format_ARGB32_Premultiplied)
                self._layer.setDevicePixelRatio(ratio)
            self._layer.fill(Qt.GlobalColor.transparent)
            local = QPointF(side / 2, side / 2)
            layer = QPainter(self._layer)
            layer.setRenderHint(QPainter.RenderHint.Antialiasing)
            outer = self._contour(local, span)
            opacity = 0.0
            for position, target in _BANDS:
                alpha = round(255 * (target - opacity) / (1 - opacity))
                self._band(layer, outer, self._contour(local, span * position), main, alpha)
                opacity += (1 - opacity) * alpha / 255
            edge = self._outline(local, span)
            layer.strokePath(edge, _pen(_GLOW, 55, self._w(3.8)))
            layer.strokePath(edge, _pen(_EDGE, 100, self._w(1.9)))
            layer.strokePath(edge, _pen(main, 255, self._w(.8)))
            layer.end()
            corner = QPointF(center.x() - side / 2, center.y() - side / 2)
            painter.save()
            painter.translate(center)
            painter.rotate(90)
            painter.setOpacity(.5)
            painter.drawImage(QPointF(-side / 2, -side / 2), self._layer)
            painter.restore()
            painter.drawImage(corner, self._layer)
        painter.setPen(_pen(_RING, 225, self._w(pp.RING_WIDTH)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        radius = pp.RADIUS * self.ascale
        painter.drawEllipse(center, radius, radius)

    def dump(self) -> dict:
        return {"visible": self.isVisible(), "mode": self.mode, "frames": self.frames,
                "dismissed": self.dismissed, "measuring": self.cpu.running,
                "active": self.isActiveWindow(), "close_blocked": self.close_blocked,
                "opened_t": self.opened_t, "closed_t": self.closed_t,
                "gl_frames": getattr(self.stage, "frames", None),
                "usage": getattr(self, "usage", None),
                "width": self.width(), "height": self.height(), "scale": round(self.scale, 3),
                "screen": _screen_size(),
                # Α4
                "text_mode": (self.text_data or {}).get("mode"),
                "text_chars": len((self.text_data or {}).get("text", "")),
                "text_shown": self.isVisible() and self.text_view.isVisible(),
                "ended": self.ended, "close_button": self.close_button.isVisible(),
                "heading": _rect(self.heading) if self.heading.isVisible() else None,
                "text_rect": _rect(self.text_view) if self.text_view.isVisible() else None,
                "close_reason": self.close_reason}


def _rect(widget: QWidget) -> list[int]:
    geometry = widget.geometry()
    return [geometry.x(), geometry.y(), geometry.width(), geometry.height()]


def _screen_size() -> list[int] | None:
    screen = QGuiApplication.primaryScreen()
    if screen is None:
        return None
    area = screen.availableGeometry()
    return [area.width(), area.height()]


def _force_foreground(widget: QWidget) -> None:
    """Windows: ένα πρόγραμμα του παρασκηνίου (tray) δεν παίρνει την εστίαση με απλό
    ``activateWindow`` (τα Windows μόνο αναβοσβήνουν το κουμπί). Σύνδεση με το νήμα του
    ενεργού παραθύρου για μια στιγμή και ``SetForegroundWindow``. Αλλού: τίποτα."""
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        hwnd = int(widget.winId())
        foreground = user32.GetForegroundWindow()
        if foreground == hwnd:
            return
        theirs = user32.GetWindowThreadProcessId(foreground, None)
        ours = kernel32.GetCurrentThreadId()
        attached = bool(theirs and theirs != ours and user32.AttachThreadInput(ours, theirs, True))
        try:
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        finally:
            if attached:
                user32.AttachThreadInput(ours, theirs, False)
    except Exception as exc:  # noqa: BLE001 — η εστίαση δεν σταματά ποτέ την ανακοίνωση
        print(f"[Client] Το παράθυρο ανακοίνωσης δεν πήρε την εστίαση: {exc}", flush=True)


def _gl_probe() -> dict | None:
    try:
        from client.qt_spectrum_gl import gl_info
    except ImportError:
        return None
    return gl_info()


#: Περιοχή γύρω από το κέντρο που φαίνεται στα εικονίδια του διαλόγου (px του mockup).
PREVIEW_HALF = pp.RADIUS + pp.WAVE_HEIGHT + 6   # οι μύτες της κορδέλας χωρούν


def _preview_voice() -> np.ndarray:
    """Συνθετικό φωνήεν (160 Hz με αρμονικές και δύο formants) για το καρέ του «Φάσματος»."""
    t = np.arange(pp.WINDOW) / pp.RATE
    voice = np.zeros_like(t)
    for k in range(1, 40):
        f = 160 * k
        if f >= pp.RATE / 2:
            break
        gain = 1 / k + .8 * np.exp(-((f - 600) / 250) ** 2) + .5 * np.exp(-((f - 1800) / 400) ** 2)
        voice += gain * np.sin(2 * np.pi * f * t + k)
    return (voice / np.abs(voice).max() * .45).astype(np.float32)


def _spectrum_frame(popup: "AnnouncementPopup") -> None:
    """Το καρέ του «Φάσματος» που διάλεξε ο χρήστης για το εικονίδιο (2/12/2026): 60 καρέ
    (2.4 s) πραγματικού animation με σταθερό συνθετικό ήχο, ρολόι και τυχαιότητα."""
    clock = [0.0]
    taps = pp.Taps(clock=lambda: clock[0])
    popup.taps, popup.clock = taps, (lambda: clock[0])
    popup.rng = random.Random(4)
    popup._reset_models()
    popup._started = popup._last = 0.0
    popup.presence.set_active(True)
    t = np.arange(pp.RATE * 3) / pp.RATE
    sound = ((.5 * np.sin(2 * np.pi * 220 * t) + .3 * np.sin(2 * np.pi * 660 * t)
              + .2 * np.sin(2 * np.pi * 1500 * t)) * (.6 + .4 * np.sin(2 * np.pi * 3 * t)))
    block = pp.RATE // pp.FPS
    for i in range(60):
        clock[0] = (i + 1) / pp.FPS
        taps.voice.write(sound[i * block:(i + 1) * block].astype(np.float32))
        popup.tick()


def preview_pixmap(mode: str, size: int, *, ratio: float = 2.0) -> QPixmap:
    """Ένα καρέ του πραγματικού animation (ίδιος κώδικας σχεδίασης) για τον διάλογο."""
    pixels = max(1, round(size * ratio))
    popup = AnnouncementPopup(pp.Taps(), pp.AnimationChoice(), pp.Presence(),
                              rng=random.Random(3), gl=lambda: None)
    popup.mode = mode
    popup.zoom = 1.0
    popup.scale = pixels / (2 * PREVIEW_HALF)
    popup.min_pen = ratio
    if mode == pp.SIMPLE:
        popup._ripples = [(pp.CIRCLE / 2 + 60, .07), (pp.CIRCLE / 2 + 40, .2),
                          (pp.CIRCLE / 2 + 18, .33)]
    else:
        _spectrum_frame(popup)
    image = QImage(pixels, pixels, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    center = QPointF(pixels / 2, pixels / 2)
    if mode == pp.SIMPLE:
        popup._paint_simple(painter, center)
    else:
        popup._paint_spectrum(painter, center)
    painter.end()
    popup.deleteLater()
    result = QPixmap.fromImage(image)
    result.setDevicePixelRatio(ratio)
    return result


class PopupController:
    """Ανοίγει το παράθυρο μία φορά ανά ανακοίνωση (``live_since`` της κατάστασης)."""

    def __init__(self, popup: AnnouncementPopup, host: Callable[[], object] | None = None):
        self.popup = popup
        self._shown_for: float | None = None
        #: Σενάρια: → παράθυρο σεναρίου που δέχεται την ανακοίνωση ως στήλη, ή None.
        self.host = host

    def update(self, live_since: float | None, text: dict | None = None) -> None:
        if live_since is None or live_since == self._shown_for:
            return
        self._shown_for = live_since
        host = self.host() if self.host is not None else None
        if host is not None and not (self.popup.isVisible() and not self.popup.embedded):
            # Όσο τρέχει σενάριο το κείμενο ανακοίνωσης δεν στέλνεται (k14).
            host.embed_announcement(self.popup)
            self.popup.begin(None)
            return
        # Α4: παράθυρο που έμεινε ανοιχτό με κείμενο από την προηγούμενη → νέα εμφάνιση.
        if not self.popup.isVisible() or self.popup.ended:
            self.popup.begin(text)


__all__ = ["AnnouncementPopup", "PopupController", "preview_pixmap"]
