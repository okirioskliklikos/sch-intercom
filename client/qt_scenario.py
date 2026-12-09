"""Παράθυρο σεναρίου στον Client (docs/scenarios.md §6, mockups ``senaria/client/v3`` και
``zontani-provoli/v4`` c-stopped).

- Πλαίσιο συστήματος, 75 % του πλάτους της οθόνης, σκηνή 16:9, τίτλος = όνομα σεναρίου,
  πάντα από πάνω. Το ✕ αγνοείται όσο τρέχει το σενάριο.
- Ανοίγει στο **πρώτο οπτικό** βήμα (σενάρια μόνο με ήχο δεν ανοίγουν παράθυρο), με fade 300 ms.
- «Βήμα 2/5» μικρό κάτω δεξιά.
- Τέλος: αν δεν φαίνεται τίποτα κλείνει (fade 300 ms)· αλλιώς μένει με «Ολοκληρώθηκε · ΩΩ:ΛΛ»
  και «Κλείσιμο».
- Διακοπή από τη Διεύθυνση: εικονίδιο + «Το σενάριο διακόπηκε από τη Διεύθυνση»,
  «Διακόπηκε · ΩΩ:ΛΛ» και «Κλείσιμο» (ανοίγει και σε σενάριο μόνο με ήχο, για να φανεί γιατί
  σταμάτησε).
- Ζωντανή ανακοίνωση όσο φαίνεται το παράθυρο (c1): η ανακοίνωση στην αριστερή στήλη (35 %),
  η σκηνή δεξιά σε μικρότερη κλίμακα.

Ο ScenarioPlayer τρέχει σε νήμα· τα γεγονότα του περνούν στο νήμα του Qt με σήμα
(``QtScenarioListener``).
"""
from __future__ import annotations

from collections.abc import Callable
import time

from PySide6.QtCore import QObject, QPropertyAnimation, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

from shared.ui import icons, theme
from shared.ui.scenario_stage import ScenarioStage, TEXT_COLOR, TEXT_PX

SCREEN_FRACTION = 0.75
MAX_HEIGHT_FRACTION = 0.9
WINDOW_FADE_MS = 300
FOOTER_H = 52                    # px του mockup (σε παράθυρο 1024)
STEP_COLOR = theme.SCENARIO_STEP
STEP_FONT = 13 / 1024            # κλάσμα του πλάτους
STOP_ICON = 120 / 1024
STOP_TEXT = 27 / 15              # × μέγεθος κειμένου 100 %
SPLIT = 0.35
SPLIT_MARGIN = 26 / 1024         # πάνω/κάτω από τη γραμμή, όπως στην ανακοίνωση
SPLIT_GAP = 20 / 1024
STOPPED = "Το σενάριο διακόπηκε από τη Διεύθυνση"
DONE = "Ολοκληρώθηκε · {time}"
STOPPED_FOOT = "Διακόπηκε · {time}"
CLOSE = "Κλείσιμο"


def step_label(number: int, total: int) -> str:
    return f"Βήμα {number}/{total}" if number and total else ""


class QtScenarioListener(QObject):
    """Γέφυρα νήμα αναπαραγωγής → νήμα Qt (ίδιες μέθοδοι με το client.scenario_player.
    ScenarioListener)."""

    event = Signal(str, object)

    def prepare(self, items):
        self.event.emit("prepare", (items,))

    def started(self, run, name, phases):
        self.event.emit("started", (run, name, phases))

    def phase(self, number, total, title):
        self.event.emit("phase", (number, total, title))

    def show(self, key, step, path, *, instant=False):
        self.event.emit("show", (key, step, path, instant))

    def hide(self, key, *, instant=False):
        self.event.emit("hide", (key, instant))

    def clear(self, area, *, instant=False):
        self.event.emit("clear", (area, instant))

    def waiting(self):
        self.event.emit("waiting", ())

    def paused(self, paused):
        self.event.emit("paused", (paused,))

    def finished(self, stopped):
        self.event.emit("finished", (stopped,))


class _StopView(QWidget):
    """Εικονίδιο (ο «άνθρωπος» με το κόκκινο stop) και το μήνυμα της Διακοπής."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.renderer = QSvgRenderer(str(theme.APP_ICON_SVG.with_name("man-stop.svg")))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, _event) -> None:   # noqa: N802 (Qt)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(theme.CARD_BG))
        width = self.width()
        icon = width * STOP_ICON
        font = QFont(QApplication.font())
        font.setWeight(QFont.Weight(600))
        font.setPixelSize(max(8, round(width * TEXT_PX * STOP_TEXT)))
        line = font.pixelSize() * 1.4
        gap = width * 18 / 1024
        top = (self.height() - icon - gap - line) / 2
        self.renderer.render(painter, QRectF((width - icon) / 2, top, icon, icon))
        painter.setFont(font)
        painter.setPen(QColor(TEXT_COLOR))
        painter.drawText(QRectF(0, top + icon + gap, width, line),
                         int(Qt.AlignmentFlag.AlignCenter), STOPPED)
        painter.end()


class ScenarioWindow(QWidget):
    """Το παράθυρο. ``levels``: επίπεδα ήχου για το Εφέ φάσματος (SpectrumTap.levels)."""

    closed = Signal()

    def __init__(self, *, levels: Callable[[], list[float] | None] | None = None,
                 clock: Callable[[], float] = time.monotonic, fade: bool = True):
        flags = (Qt.WindowType.Window | Qt.WindowType.CustomizeWindowHint |
                 Qt.WindowType.WindowTitleHint | Qt.WindowType.WindowSystemMenuHint |
                 Qt.WindowType.WindowCloseButtonHint | Qt.WindowType.WindowStaysOnTopHint)
        super().__init__(None, flags)
        self.setObjectName("scenarioWindow")
        self.setWindowIcon(icons.app_icon())
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.fade = fade
        self.stage = ScenarioStage(self, clock=clock, levels=levels)
        self.stop_view = _StopView(self)
        self.stop_view.hide()
        self.step = QLabel(self)
        self.step.setObjectName("scenarioStep")
        self.step.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.footer = QWidget(self)
        self.footer.setObjectName("scenarioFooter")
        self.footer_text = QLabel(self.footer)
        self.footer_text.setStyleSheet(f"color: {theme.TEXT_MUTED}; background: transparent;")
        self.close_button = QPushButton(CLOSE, self.footer)
        self.close_button.setObjectName("primaryAction")
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.clicked.connect(self.close_now)
        self.footer.hide()
        self.announcement: QWidget | None = None
        self.name = ""
        self.run: str | None = None
        self.running = False
        self.ended: str | None = None        # None, "done", "stopped"
        self.ended_at: float | None = None
        self.number = 0
        self.total = 0
        self.close_blocked = 0
        self.opened_t: int | None = None
        self.closed_t: int | None = None
        self._pending: list | None = None
        self._animation: QPropertyAnimation | None = None
        self._fit_to_screen()

    # --- γεγονότα του player ----------------------------------------------------------
    def handle(self, name: str, args: tuple) -> None:
        getattr(self, f"on_{name}")(*args)

    def on_prepare(self, items) -> None:
        self._pending = items

    def on_started(self, run, name, phases) -> None:
        if self.isVisible() and self.announcement is None:
            # Νέο σενάριο: το παράθυρο του προηγούμενου (π.χ. με «Ολοκληρώθηκε») φεύγει·
            # ανοίγει ξανά στο πρώτο οπτικό βήμα του νέου.
            self._animate(1.0, 1.0)
            self.hide()
            self.closed_t = time.monotonic_ns() // 1000
        self.run = run
        self.name = name
        self.running = True
        self.ended = None
        self.ended_at = None
        self.total = phases
        self.number = 0
        self.setWindowTitle(name)
        self.stage.reset()
        self.stop_view.hide()
        self.footer.hide()
        self._fit_to_screen()
        if self._pending:
            self.stage.prepare(self._pending, self.stage_size())
        self._pending = None
        self._layout()

    def on_phase(self, number, total, _title) -> None:
        self.number, self.total = number, total
        self.step.setText(step_label(number, total))
        self.step.adjustSize()
        self._layout()

    def on_show(self, key, step, path, instant) -> None:
        if not self.isVisible():
            self.open()
        self.stage.show_step(key, step, path, instant=instant)

    def on_hide(self, key, instant) -> None:
        self.stage.hide_step(key, instant=instant)

    def on_clear(self, area, instant) -> None:
        self.stage.clear(area, instant=instant)

    def on_waiting(self) -> None:
        pass

    def on_paused(self, _paused) -> None:
        pass

    def on_finished(self, stopped) -> None:
        self.running = False
        self.ended_at = time.time()
        if stopped:
            self.ended = "stopped"
            self.stage.reset()
            self.stop_view.show()
            self._show_footer(STOPPED_FOOT)
            if not self.isVisible():
                self.open()
            return
        self.ended = "done"
        if self.isVisible() and self.stage.has_content():
            self._show_footer(DONE)
        elif self.isVisible() and self.announcement is None:
            self.fade_out()

    # --- παράθυρο ---------------------------------------------------------------------
    def _fit_to_screen(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            width = 1024
            height_limit = 10_000
        else:
            area = screen.availableGeometry()
            width = round(area.width() * SCREEN_FRACTION)
            height_limit = round(area.height() * MAX_HEIGHT_FRACTION)
        height = round(width * 9 / 16)
        if height > height_limit:
            height = height_limit
            width = round(height * 16 / 9)
        self.setFixedSize(width, height)

    def stage_size(self) -> QSize:
        return QSize(self.width(), self.height())

    def px(self, fraction: float) -> int:
        return max(1, round(self.width() * fraction))

    def _show_footer(self, text: str) -> None:
        self.footer_text.setText(text.format(time=time.strftime(
            "%H:%M", time.localtime(self.ended_at))))
        self.footer_text.adjustSize()
        self.close_button.adjustSize()
        self.footer.show()
        self.step.hide()
        self._layout()

    def _layout(self) -> None:
        width, height = self.width(), self.height()
        footer = self.px(FOOTER_H / 1024) if self.footer.isVisible() else 0
        if self.footer.isVisible():
            self.footer.setGeometry(0, height - footer, width, footer)
            button = self.close_button.sizeHint()
            right = self.px(20 / 1024)
            self.close_button.setGeometry(width - right - button.width(),
                                          (footer - button.height()) // 2,
                                          button.width(), button.height())
            text = self.footer_text.sizeHint()
            self.footer_text.setGeometry(self.close_button.x() - self.px(16 / 1024) - text.width(),
                                         (footer - text.height()) // 2,
                                         text.width(), text.height())
        body_h = height - footer
        if self.announcement is not None:
            column = round(width * SPLIT)
            self.announcement.setGeometry(0, 0, column, body_h)
            left = column + 1 + self.px(SPLIT_GAP)
            right_w = width - left - self.px(SPLIT_GAP)
            stage_h = round(right_w * 9 / 16)
            self.stage.setGeometry(left, (body_h - stage_h) // 2, right_w, stage_h)
        else:
            self.stage.setGeometry(0, 0, width, body_h)
        self.stop_view.setGeometry(self.stage.geometry())
        self.stop_view.raise_()
        font = QFont(QApplication.font())
        font.setPixelSize(max(8, self.px(STEP_FONT)))
        self.step.setFont(font)
        self.step.setStyleSheet(f"color: {STEP_COLOR}; background: transparent;")
        self.step.adjustSize()
        self.step.move(width - self.px(14 / 1024) - self.step.width(),
                       body_h - self.px(6 / 1024) - self.step.height())
        self.step.setVisible(self.running and bool(self.step.text()))
        self.step.raise_()
        self.update()

    def paintEvent(self, _event) -> None:   # noqa: N802 (Qt)
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.CARD_BG))
        if self.announcement is not None:
            line = round(self.width() * SPLIT)
            margin = self.px(SPLIT_MARGIN)
            painter.fillRect(QRectF(line, margin, 1, self.height() - 2 * margin),
                             QColor(theme.CARD_BORDER))
        if self.footer.isVisible():
            painter.fillRect(QRectF(0, self.footer.y(), self.width(), 1),
                             QColor(theme.CARD_BORDER))
        painter.end()

    def open(self) -> None:
        self._layout()
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            self.move(area.x() + (area.width() - self.width()) // 2,
                      area.y() + (area.height() - self.height()) // 2)
        self.opened_t, self.closed_t = time.monotonic_ns() // 1000, None
        self._animate(0.0, 1.0)
        self.show()
        self.raise_()

    def _animate(self, start: float, end: float, done: Callable[[], None] | None = None) -> None:
        if self._animation is not None:
            self._animation.stop()
            self._animation = None
        if not self.fade:
            self.setWindowOpacity(end)
            if done is not None:
                done()
            return
        self.setWindowOpacity(start)
        animation = QPropertyAnimation(self, b"windowOpacity", self)
        animation.setDuration(WINDOW_FADE_MS)
        animation.setStartValue(start)
        animation.setEndValue(end)
        if done is not None:
            animation.finished.connect(done)
        animation.start()
        self._animation = animation

    def fade_out(self) -> None:
        self._animate(self.windowOpacity(), 0.0, self._hide_now)

    def _hide_now(self) -> None:
        self.hide()
        self.setWindowOpacity(1.0)
        self.closed_t = time.monotonic_ns() // 1000
        self.stage.reset()
        self.closed.emit()

    def close_now(self) -> None:
        if self.running:
            return
        self.fade_out()

    def closeEvent(self, event) -> None:   # noqa: N802 (Qt)
        event.ignore()
        if self.running:
            self.close_blocked += 1
            return
        self.close_now()

    def resizeEvent(self, event) -> None:   # noqa: N802 (Qt)
        super().resizeEvent(event)
        self._layout()

    # --- ζωντανή ανακοίνωση (c1) --------------------------------------------------------
    def wants_announcement(self) -> bool:
        return self.isVisible() and self.running

    def embed_announcement(self, popup) -> None:
        """Η ανακοίνωση μπαίνει αριστερά· όταν τελειώσει (``closed``) η σκηνή ξαναπλώνει."""
        self.announcement = popup
        footer = self.footer.height() if self.footer.isVisible() else 0
        popup.embed_in(self, round(self.width() * SPLIT), self.height() - footer)
        if not getattr(popup, "_scenario_hooked", False):
            popup._scenario_hooked = True
            popup.closed.connect(lambda: self._announcement_closed(popup))
        self._layout()

    def _announcement_closed(self, popup) -> None:
        if self.announcement is not popup:
            return                       # κανονικό παράθυρο ανακοίνωσης, όχι εδώ
        self.announcement = None
        QTimer.singleShot(0, lambda: popup.embed_in(None))
        self._layout()
        if not self.running and self.ended == "done" and not self.stage.has_content():
            self.fade_out()

    def dump(self) -> dict:
        return {"visible": self.isVisible(), "name": self.name, "running": self.running,
                "ended": self.ended, "step": self.step.text() if self.step.isVisible() else "",
                "footer": self.footer_text.text() if self.footer.isVisible() else "",
                "stopped_view": self.stop_view.isVisible(),
                "announcement": self.announcement is not None,
                "close_blocked": self.close_blocked,
                "width": self.width(), "height": self.height(),
                "stage": self.stage.dump(),
                "opened_t": self.opened_t, "closed_t": self.closed_t}


def connect(window: ScenarioWindow, listener: QtScenarioListener) -> None:
    listener.event.connect(window.handle, Qt.ConnectionType.QueuedConnection)


__all__ = ["QtScenarioListener", "ScenarioWindow", "connect", "step_label"]
