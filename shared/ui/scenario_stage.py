"""Σκηνή σεναρίου 3×3 (docs/scenarios.md §6): κοινή για Client, Προεπισκόπηση, Ζωντανή προβολή.

Mockup ``senaria/client/v3``: λευκή σκηνή 16:9, 3×3 περιοχές χωρίς ορατό πλέγμα (περιθώριο
2,5 % και κενό 1,5 % του πλάτους). Κάθε οπτικό βήμα (κείμενο, εικόνα, κινούμενη εικόνα, εφέ
φάσματος) πιάνει ένα ορθογώνιο περιοχών, με στοίχιση και μέγεθος. Όλα τα μεγέθη είναι ανάλογα
του πλάτους της σκηνής, ώστε Client, Προεπισκόπηση και μικρογραφία να δείχνουν το ίδιο.

- Κείμενο: έντονα (600), 100 % = το μέγεθος του κειμένου της ανακοίνωσης στον Client (γράμματα
  της εφαρμογής, μαζί με την «Κλίμακα»), όταν η σκηνή έχει το πλάτος του παραθύρου σεναρίου του
  Client (απόφαση 9/12, §12.13). Σε μικρότερη σκηνή (Προεπισκόπηση, μισή οθόνη στην ανακοίνωση)
  μικραίνει ανάλογα. Εύρος 70–250 %.
- Εικόνα / κινούμενη: χωρά στο ``μέγεθος %`` της περιοχής, κρατώντας τις αναλογίες.
- Εφέ φάσματος: 18 μπάρες (ίδιες με το mockup) από τα επίπεδα του ήχου που παίζει
  (``levels()`` → 18 τιμές 0–1) ή ήπια κίνηση χωρίς ήχο.
- Κείμενο με ζωντανή ανακοίνωση (σκηνή στενότερη, απόφαση 9/12): αναλογικό αλλά ποτέ κάτω από
  το 100 %· μικραίνει περισσότερο μόνο αν δεν χωρά στην περιοχή (``split_text_px``).
- Ζωντανή ανακοίνωση (απόφαση 9/12, §12.31): το Εφέ φάσματος σβήνει (fade 300 ms), ώστε να
  μη φαίνονται δύο φάσματα, και ξαναφαίνεται στο τέλος της αν το βήμα του τρέχει ακόμα.
- Μεταβάσεις (απόφαση 9/12): fade 600 ms· νέο οπτικό σε περιοχή που επικαλύπτει παλιό → το
  παλιό σβήνει ολόκληρο (crossfade)· χωρίς slide/zoom.

Οι κινούμενες εικόνες αποκωδικοποιούνται **μία φορά** (``prepare``, σε νήμα) σε καρέ ήδη
μικραμένα στο μέγεθος που θα φανούν, με όριο μνήμης· η εναλλαγή γίνεται με timer.
"""
from __future__ import annotations

from collections.abc import Callable
import math
from pathlib import Path
import threading
import time

from PySide6.QtCore import QObject, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPainterPath,
                           QPen)
from PySide6.QtWidgets import QApplication, QWidget

from shared import scenario as sc
from shared.ui import theme

FADE = 0.6                       # s, εμφάνιση/σβήσιμο οπτικών
#: s, το Εφέ φάσματος σβήνει/ξαναφαίνεται όταν ξεκινά/τελειώνει ζωντανή ανακοίνωση (§12.31)
SPECTRUM_FADE = 0.3
PAD = 0.025                      # περιθώριο σκηνής (κλάσμα του πλάτους)
GAP = 0.015                      # κενό ανάμεσα στις περιοχές
TEXT_PX = 15 / 1024              # εφεδρικό (χωρίς QApplication)
#: Παράθυρο σεναρίου του Client: κλάσμα της οθόνης (πλάτος) και όριο ύψους.
WINDOW_FRACTION = 0.75
WINDOW_MAX_HEIGHT = 0.9
TEXT_WEIGHT = 600
TEXT_LINE = 1.3
TEXT_COLOR = theme.TEXT
GRID_COLOR = theme.SCENARIO_GRID
HIGHLIGHT = theme.PRIMARY
BARS = 18
BAR_TOP = theme.SCENARIO_BAR_LIGHT
BAR_MID = theme.SCENARIO_BAR
FPS = 30
#: Όριο μνήμης για τα καρέ όλων των κινούμενων εικόνων ενός σεναρίου.
ANIM_MEMORY = 192 * 1024 * 1024
MIN_FRAME_MS = 20


def area_rect(width: float, height: float, area) -> QRectF:
    """Το ορθογώνιο της περιοχής ``[r0, c0, r1, c1]`` σε σκηνή ``width × height``."""
    pad, gap = width * PAD, width * GAP
    cell_w = (width - 2 * pad - 2 * gap) / 3
    cell_h = (height - 2 * pad - 2 * gap) / 3
    r0, c0, r1, c1 = area
    return QRectF(pad + c0 * (cell_w + gap), pad + r0 * (cell_h + gap),
                  (c1 - c0 + 1) * cell_w + (c1 - c0) * gap,
                  (r1 - r0 + 1) * cell_h + (r1 - r0) * gap)


def fit_box(area: QRectF, step: dict, natural: QSize | None) -> QRectF:
    """Το ορθογώνιο μιας εικόνας/εφέ μέσα στην περιοχή (μέγεθος %, αναλογίες, στοίχιση)."""
    size = step.get("size", 100) / 100.0
    box_w, box_h = area.width() * size, area.height() * size
    if natural is not None and natural.width() > 0 and natural.height() > 0:
        ratio = min(box_w / natural.width(), box_h / natural.height())
        box_w, box_h = natural.width() * ratio, natural.height() * ratio
    halign, valign = step.get("halign", "center"), step.get("valign", "middle")
    x = area.x() + {"left": 0.0, "center": 0.5, "right": 1.0}[halign] * (area.width() - box_w)
    y = area.y() + {"top": 0.0, "middle": 0.5, "bottom": 1.0}[valign] * (area.height() - box_h)
    return QRectF(x, y, box_w, box_h)


def window_size(width: int, height: int) -> tuple[int, int]:
    """Μέγεθος παραθύρου σεναρίου (16:9) του Client σε διαθέσιμη περιοχή ``width × height``."""
    w = round(width * WINDOW_FRACTION)
    h = round(w * 9 / 16)
    limit = round(height * WINDOW_MAX_HEIGHT)
    if h > limit:
        h = limit
        w = round(h * 16 / 9)
    return w, h


def reference_width() -> float:
    """Πλάτος σκηνής στο οποίο το 100 % ισούται με τα γράμματα της εφαρμογής."""
    from PySide6.QtGui import QGuiApplication
    screen = QGuiApplication.primaryScreen()
    if screen is None:
        return 1024.0
    area = screen.availableGeometry()
    return float(window_size(area.width(), area.height())[0]) or 1024.0


def text_px(stage_width: float) -> float:
    """px κειμένου 100 % για σκηνή πλάτους ``stage_width``."""
    app = QApplication.instance()
    if app is None:
        return stage_width * TEXT_PX
    from PySide6.QtGui import QFontInfo
    base = QFontInfo(QApplication.font()).pixelSize() or 15
    return base * stage_width / reference_width()


def split_text_px(width: float, basis: float, size: float) -> tuple[int, int]:
    """Κείμενο σε σκηνή που στένεψε για ζωντανή ανακοίνωση (απόφαση χρήστη 9/12/2026).

    (μέγεθος, ελάχιστο) σε px: μικραίνει αναλογικά όπως οι εικόνες, αλλά ποτέ κάτω από ό,τι
    θα είχε στο 100 % (κείμενα 70–100 % μένουν ίδια). Αν δεν χωρά στο ύψος της περιοχής,
    μικραίνει μόνο τότε, έως το ``ελάχιστο`` = το απλό αναλογικό (που χωρά πάντα)."""
    full = text_px(basis) * size / 100
    proportional = full * width / basis if basis > 0 else full
    keep = max(proportional, min(full, text_px(basis)))
    return max(6, round(keep)), max(6, round(proportional))


def text_font(stage_width: float, step: dict) -> QFont:
    font = QFont(QApplication.font())
    font.setWeight(QFont.Weight(TEXT_WEIGHT))
    font.setPixelSize(max(6, round(text_px(stage_width) * step.get("size", 100) / 100)))
    return font


# --- εικόνες ----------------------------------------------------------------------------
class Media:
    """Μία εικόνα ή κινούμενη εικόνα, έτοιμη για σχεδίαση."""

    def __init__(self, frames: list[QImage], durations: list[int], natural: QSize,
                 svg=None):
        self.frames = frames
        self.durations = durations
        self.natural = natural
        self.svg = svg                       # QSvgRenderer (διανυσματικό: σε κάθε μέγεθος)
        self.total = sum(durations) or 1

    @property
    def animated(self) -> bool:
        return len(self.frames) > 1

    def frame_at(self, elapsed: float) -> QImage | None:
        if not self.frames:
            return None
        if len(self.frames) == 1:
            return self.frames[0]
        ms = int(elapsed * 1000) % self.total
        for frame, duration in zip(self.frames, self.durations):
            if ms < duration:
                return frame
            ms -= duration
        return self.frames[-1]


def _pil_to_qimage(image) -> QImage:
    rgba = image.convert("RGBA")
    data = rgba.tobytes("raw", "RGBA")
    result = QImage(data, rgba.width, rgba.height, 4 * rgba.width, QImage.Format.Format_RGBA8888)
    return result.copy()                      # τα bytes της Python δεν μένουν δεμένα


def load_media(path: Path, box: QSize | None = None, *, budget: int = ANIM_MEMORY) -> Media:
    """Φορτώνει εικόνα/κινούμενη εικόνα· ``box`` = μέγιστο μέγεθος εμφάνισης (px)."""
    path = Path(path)
    if path.suffix.lower() == ".svg":
        from PySide6.QtSvg import QSvgRenderer
        renderer = QSvgRenderer(str(path))
        if not renderer.isValid():
            raise ValueError("Άκυρο SVG")
        size = renderer.defaultSize()
        return Media([], [], size if size.isValid() else QSize(400, 400), svg=renderer)
    from PIL import Image, ImageSequence
    with Image.open(path) as image:
        natural = QSize(image.width, image.height)
        count = getattr(image, "n_frames", 1)
        scale = 1.0
        if box is not None and box.width() > 0 and box.height() > 0:
            scale = min(1.0, box.width() / image.width, box.height() / image.height)
        if count > 1:
            # Όριο μνήμης: μικρότερα καρέ αν όλα μαζί ξεπερνούν το budget.
            needed = count * image.width * image.height * 4 * scale * scale
            if needed > budget:
                scale *= math.sqrt(budget / needed)
        target = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
        frames, durations = [], []
        for frame in ImageSequence.Iterator(image):
            durations.append(max(MIN_FRAME_MS, int(frame.info.get("duration") or 100)))
            rgba = frame.convert("RGBA")
            if rgba.size != target:
                rgba = rgba.resize(target, Image.Resampling.LANCZOS)
            frames.append(_pil_to_qimage(rgba))
            if count == 1:
                break
    return Media(frames, durations if len(frames) > 1 else [1], natural)


class MediaCache:
    """Προφόρτωση σε νήμα (``prepare``) και ανάκτηση στη σχεδίαση (``get``)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._items: dict[str, Media | None] = {}
        self._threads: list[threading.Thread] = []

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def prepare(self, jobs: list[tuple[Path, QSize | None]], on_ready: Callable[[], None]) -> None:
        jobs = [(Path(p), box) for p, box in jobs if p is not None]
        if not jobs:
            return
        budget = ANIM_MEMORY // max(1, len(jobs))

        def work():
            for path, box in jobs:
                key = str(path)
                with self._lock:
                    if key in self._items:
                        continue
                try:
                    media = load_media(path, box, budget=budget)
                except Exception as exc:  # noqa: BLE001 — αρχείο που δεν ανοίγει: παράλειψη
                    print(f"[Σενάρια] Δεν ανοίγει η εικόνα {path.name}: {exc}", flush=True)
                    media = None
                with self._lock:
                    self._items.setdefault(key, media)
            on_ready()
        thread = threading.Thread(target=work, daemon=True, name="scenario-media")
        self._threads.append(thread)
        thread.start()

    def get(self, path: Path | None, box: QSize | None = None) -> Media | None:
        if path is None:
            return None
        key = str(path)
        with self._lock:
            if key in self._items:
                return self._items[key]
        try:
            media = load_media(Path(path), box)
        except Exception as exc:  # noqa: BLE001
            print(f"[Σενάρια] Δεν ανοίγει η εικόνα {Path(path).name}: {exc}", flush=True)
            media = None
        with self._lock:
            self._items[key] = media
        return media


# --- σκηνή ------------------------------------------------------------------------------
class _Item:
    def __init__(self, key, step: dict, path, born: float, instant: bool):
        self.key = key
        self.step = step
        self.path = path
        self.born = born - 2 * FADE if instant else born
        self.dying: float | None = None
        self.levels = [0.0] * BARS

    def opacity(self, now: float) -> float:
        value = min(1.0, max(0.0, (now - self.born) / FADE))
        if self.dying is not None:
            value = min(value, max(0.0, 1.0 - (now - self.dying) / FADE))
        return value

    def gone(self, now: float) -> bool:
        return self.dying is not None and now - self.dying >= FADE


class ScenarioStage(QWidget):
    """Η σκηνή. ``levels``: callable → 18 επίπεδα 0–1 του ήχου (Εφέ φάσματος) ή None."""

    def __init__(self, parent: QWidget | None = None, *,
                 clock: Callable[[], float] = time.monotonic,
                 levels: Callable[[], list[float] | None] | None = None,
                 media: MediaCache | None = None):
        super().__init__(parent)
        self.setObjectName("scenarioStage")
        self.clock = clock
        self.levels = levels
        self.media = media or MediaCache()
        self.items: list[_Item] = []
        self.grid = False
        self.highlight = None
        self.frozen = False                  # Προεπισκόπηση σε παύση: animations σταματούν
        self._frozen_at: float | None = None
        # Σβήσιμο του φάσματος στην ανακοίνωση: (από, προς, πότε), σε πραγματικό χρόνο, ώστε
        # να ολοκληρώνεται και όταν το σενάριο κάνει παύση.
        self._spectrum = (1.0, 1.0, 0.0)
        #: Πλάτος της σκηνής σε πλήρη προβολή όσο αυτή στενεύει για ζωντανή ανακοίνωση (Client)·
        #: None = πλήρης προβολή. Βλ. ``split_text_px`` (απόφαση 9/12/2026).
        self.text_basis: float | None = None
        self.timer = QTimer(self)
        self.timer.setInterval(1000 // FPS)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        self.setAutoFillBackground(False)

    # -- περιεχόμενο ----------------------------------------------------------------------
    def now(self) -> float:
        return self._frozen_at if self._frozen_at is not None else self.clock()

    def prepare(self, items: list[tuple[dict, object]], size: QSize | None = None) -> None:
        """Προφόρτωση εικόνων στο μέγεθος που θα φανούν (σε σκηνή ``size``)."""
        size = size or self.size()
        jobs = []
        for step, path in items:
            if path is None or step["type"] not in ("image", "anim"):
                continue
            box = fit_box(area_rect(size.width(), size.height(), step["area"]), step, None)
            jobs.append((Path(path), QSize(max(1, int(box.width())), max(1, int(box.height())))))
        self.media.prepare(jobs, lambda: None)

    def show_step(self, key, step: dict, path=None, *, instant: bool = False) -> None:
        now = self.now()
        area = step["area"]
        for item in self.items:
            if item.dying is None and (item.key == key or sc.overlaps(item.step["area"], area)):
                item.dying = now - FADE if instant else now
        self.items.append(_Item(key, step, path, now, instant))
        self._changed()

    def hide_step(self, key, *, instant: bool = False) -> None:
        now = self.now()
        for item in self.items:
            if item.key == key and item.dying is None:
                item.dying = now - FADE if instant else now
        self._changed()

    def clear(self, area=None, *, instant: bool = False) -> None:
        now = self.now()
        for item in self.items:
            if item.dying is None and (area is None or sc.overlaps(item.step["area"], area)):
                item.dying = now - FADE if instant else now
        self._changed()

    def reset(self) -> None:
        self.items = []
        self.media.clear()
        self._changed()

    def visible_keys(self) -> list:
        return [item.key for item in self.items if item.dying is None]

    def has_content(self) -> bool:
        return any(item.dying is None for item in self.items)

    def set_grid(self, on: bool, highlight=None) -> None:
        self.grid = on
        self.highlight = highlight
        self.update()

    def freeze(self, frozen: bool) -> None:
        """Παύση της Προεπισκόπησης: οι μεταβάσεις και τα animations παγώνουν."""
        if frozen and self._frozen_at is None:
            self._frozen_at = self.clock()
        elif not frozen and self._frozen_at is not None:
            shift = self.clock() - self._frozen_at
            for item in self.items:
                item.born += shift
                if item.dying is not None:
                    item.dying += shift
            self._frozen_at = None
        self._changed()

    def spectrum_factor(self, at: float | None = None) -> float:
        start, target, since = self._spectrum
        at = time.monotonic() if at is None else at
        done = min(1.0, max(0.0, (at - since) / SPECTRUM_FADE))
        return start + (target - start) * done

    @property
    def spectrum_hidden(self) -> bool:
        return self._spectrum[1] == 0.0

    def hide_spectrum(self, hidden: bool) -> None:
        """Ζωντανή ανακοίνωση: σβήνει (True) / ξαναδείχνει (False) τα Εφέ φάσματος."""
        target = 0.0 if hidden else 1.0
        if self._spectrum[1] == target:
            return
        now = time.monotonic()
        self._spectrum = (self.spectrum_factor(now), target, now)
        if self.isVisible() and not self.timer.isActive():
            self.timer.start()
        self.update()

    def _changed(self) -> None:
        if self.items and self._frozen_at is None and self.isVisible():
            if not self.timer.isActive():
                self.timer.start()
        self.update()

    def _busy(self, now: float) -> bool:
        for item in self.items:
            if item.dying is not None or now - item.born < FADE:
                return True
            if item.step["type"] in ("anim", "spectrum"):
                return True
        return False

    def _tick(self) -> None:
        now = self.now()
        self.items = [item for item in self.items if not item.gone(now)]
        fading = time.monotonic() - self._spectrum[2] < SPECTRUM_FADE
        if not fading and (self._frozen_at is not None or not self._busy(now)):
            self.timer.stop()
        self.update()

    def showEvent(self, event) -> None:   # noqa: N802 (Qt)
        super().showEvent(event)
        self._changed()

    def hideEvent(self, event) -> None:   # noqa: N802 (Qt)
        super().hideEvent(event)
        self.timer.stop()

    # -- σχεδίαση -------------------------------------------------------------------------
    def paintEvent(self, _event) -> None:   # noqa: N802 (Qt)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(self.rect(), QColor(theme.CARD_BG))
        self.render_into(painter, QRectF(self.rect()))
        painter.end()

    def render_into(self, painter: QPainter, target: QRectF) -> None:
        """Σχεδιάζει τη σκηνή στο ``target`` (και για μικρογραφίες/στιγμιότυπα)."""
        width, height = target.width(), target.height()
        painter.save()
        painter.translate(target.topLeft())
        if self.grid:
            pen = QPen(QColor(GRID_COLOR), 1, Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for r in range(3):
                for c in range(3):
                    painter.drawRect(area_rect(width, height, [r, c, r, c]))
        if self.highlight is not None:
            rect = area_rect(width, height, self.highlight)
            fill = QColor(HIGHLIGHT)
            fill.setAlphaF(0.07)
            painter.setPen(QPen(QColor(HIGHLIGHT), 1.5))
            painter.setBrush(fill)
            painter.drawRect(rect)
        now = self.now()
        spectrum = self.spectrum_factor()
        for item in self.items:
            alpha = item.opacity(now)
            if item.step["type"] == "spectrum":
                alpha *= spectrum
            if alpha <= 0:
                continue
            painter.setOpacity(alpha)
            area = area_rect(width, height, item.step["area"])
            kind = item.step["type"]
            if kind == "text":
                basis = self.text_basis if target == QRectF(self.rect()) else None
                self._paint_text(painter, area, item.step, width, basis)
            elif kind in ("image", "anim"):
                self._paint_media(painter, area, item, now)
            elif kind == "spectrum":
                self._paint_spectrum(painter, area, item, now)
        painter.setOpacity(1.0)
        painter.restore()

    @staticmethod
    def _paint_text(painter: QPainter, area: QRectF, step: dict, width: float,
                    basis: float | None = None) -> None:
        font = text_font(width, step)
        if basis is not None and basis > width:
            size, smallest = split_text_px(width, basis, step.get("size", 100))
            wrap = int(Qt.TextFlag.TextWordWrap)
            text = step.get("text", "")
            while True:
                font.setPixelSize(size)
                needed = QFontMetrics(font).boundingRect(area.toRect(), wrap, text).height()
                if needed <= area.height() or size <= smallest:
                    break
                size = max(smallest, size - 1)
        painter.setFont(font)
        painter.setPen(QColor(TEXT_COLOR))
        flags = ({"left": Qt.AlignmentFlag.AlignLeft, "center": Qt.AlignmentFlag.AlignHCenter,
                  "right": Qt.AlignmentFlag.AlignRight}[step.get("halign", "center")]
                 | {"top": Qt.AlignmentFlag.AlignTop, "middle": Qt.AlignmentFlag.AlignVCenter,
                    "bottom": Qt.AlignmentFlag.AlignBottom}[step.get("valign", "middle")]
                 | Qt.TextFlag.TextWordWrap)
        painter.drawText(area, int(flags), step.get("text", ""))

    def _paint_media(self, painter: QPainter, area: QRectF, item: _Item, now: float) -> None:
        box = fit_box(area, item.step, None)
        media = self.media.get(item.path, QSize(int(box.width()), int(box.height())))
        if media is None:
            return
        rect = fit_box(area, item.step, media.natural)
        if media.svg is not None:
            media.svg.render(painter, rect)
            return
        frame = media.frame_at(now - item.born - FADE if item.step["type"] == "anim" else 0)
        if frame is not None:
            painter.drawImage(rect, frame)

    def _paint_spectrum(self, painter: QPainter, area: QRectF, item: _Item, now: float) -> None:
        rect = fit_box(area, item.step, QSize(300, 200))
        live = self.levels() if self.levels is not None else None
        if live is None:
            # Χωρίς ήχο (Προεπισκόπηση σε σίγαση, μικρογραφία): ήπια κίνηση.
            live = [0.25 + 0.2 * math.sin(now * 2.1 + i * 0.7) * math.sin(now * 0.9 + i * 0.3)
                    for i in range(BARS)]
        # Ομαλή κίνηση: γρήγορη άνοδος, πιο αργή πτώση.
        for i in range(BARS):
            target = max(0.0, min(1.0, float(live[i])))
            current = item.levels[i]
            item.levels[i] = current + (target - current) * (0.6 if target > current else 0.18)
        slot = rect.width() / BARS
        gradient = QLinearGradient(0, rect.top(), 0, rect.bottom())
        gradient.setColorAt(0.0, QColor(BAR_TOP))
        gradient.setColorAt(0.5, QColor(BAR_MID))
        gradient.setColorAt(1.0, QColor(BAR_TOP))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        center = rect.center().y()
        for i, level in enumerate(item.levels):
            # Σχήμα όπως στο mockup: ψηλότερες στη μέση.
            shape = 1 - abs(i - BARS / 2) / (BARS * 0.75)
            bar_h = max(slot * 0.6, (0.12 + 0.88 * level) * shape * rect.height() * 0.9)
            x = rect.x() + i * slot + slot * 0.2
            path = QPainterPath()
            path.addRoundedRect(QRectF(x, center - bar_h / 2, slot * 0.6, bar_h),
                                slot * 0.3, slot * 0.3)
            painter.drawPath(path)

    def dump(self) -> dict:
        return {"items": [{"key": item.key, "type": item.step["type"],
                           "dying": item.dying is not None} for item in self.items],
                "visible": self.visible_keys(), "grid": self.grid,
                "spectrum_hidden": self.spectrum_hidden}


class QtScenarioListener(QObject):
    """Γέφυρα νήμα αναπαραγωγής → νήμα Qt (ίδιες μέθοδοι με το shared.scenario_player.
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


__all__ = ["QtScenarioListener", "ScenarioStage", "MediaCache", "area_rect", "fit_box", "load_media", "split_text_px", "text_font", "text_px",
           "window_size"]
