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

Κινούμενες εικόνες (απόφαση 15/12/2026, docs/scenarios.md §3.2–3.3): κάθε βήμα έχει δικό
του ``AnimPlayer`` (FFmpeg/PyAV, GIF/WebM με διαφάνεια), με κυλιόμενη ουρά λίγων καρέ σε νήμα,
ήδη μικραμένων στο μέγεθος εμφάνισης· η σκηνή ζητά σε κάθε σχεδίαση το καρέ του χρόνου της.
Ο player κλείνει (και τερματίζει το νήμα του) όταν το βήμα σβήσει, στο ``reset`` και όταν η
σκηνή κρυφτεί. Αν το αρχείο δεν παίζει, φαίνεται το πρώτο καρέ (Qt ή FFmpeg). Στατικές
εικόνες: Qt, όρθιες κατά EXIF.
"""
from __future__ import annotations

from collections.abc import Callable
import math
from pathlib import Path
import threading
import time

from PySide6.QtCore import QObject, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QImage, QImageReader, QLinearGradient, QPainter, QPainterPath,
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
#: Καρέ στην ουρά κάθε κινούμενης εικόνας (shared/anim_decode.py).
ANIM_DEPTH = 4
#: Ο player ξεκινά ξανά σε μεγαλύτερο μέγεθος μόνο αν η εμφάνιση μεγάλωσε πάνω από 25 %.
ANIM_REGROW = 1.25
ANIM_REGROW_WAIT = 3.0          # s: αν ο νέος player δεν φτάσει τον χρόνο ως τότε, εγκαταλείπεται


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
    """Στατική εικόνα (QImage, ήδη στο μέγεθος εμφάνισης) ή SVG, έτοιμη για σχεδίαση.

    Οι κινούμενες εικόνες δεν φορτώνονται εδώ: κάθε βήμα «Κινούμενη εικόνα» έχει δικό του
    ``AnimPlayer`` (shared/anim_decode.py, κυλιόμενη ουρά λίγων καρέ σε νήμα)."""

    def __init__(self, image: QImage | None, natural: QSize, svg=None):
        self.image = image
        self.natural = natural
        self.svg = svg                       # QSvgRenderer (διανυσματικό: σε κάθε μέγεθος)


def _read_qimage(path: Path) -> tuple[QImage, QSize]:
    """Πρώτο (ή μόνο) καρέ με Qt, όρθιο κατά EXIF· (εικόνα, φυσικό μέγεθος)."""
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    image = reader.read()
    if image.isNull():
        raise ValueError(reader.errorString() or "Δεν διαβάζεται η εικόνα")
    return image, image.size()


def load_media(path: Path, box: QSize | None = None) -> Media:
    """Φορτώνει στατική εικόνα ή SVG· ``box`` = μέγιστο μέγεθος εμφάνισης (px)."""
    path = Path(path)
    if path.suffix.lower() == ".svg":
        from PySide6.QtSvg import QSvgRenderer
        renderer = QSvgRenderer(str(path))
        if not renderer.isValid():
            raise ValueError("Άκυρο SVG")
        size = renderer.defaultSize()
        return Media(None, size if size.isValid() else QSize(400, 400), svg=renderer)
    image, natural = _read_qimage(path)
    if box is not None and box.width() > 0 and box.height() > 0 and (
            image.width() > box.width() or image.height() > box.height()):
        image = image.scaled(box, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    return Media(image, natural)


def first_frame(path: Path) -> Media:
    """Εφεδρεία κινούμενης εικόνας που δεν παίζει: μόνο το πρώτο καρέ (Qt ή FFmpeg)."""
    try:
        return load_media(path)
    except Exception:  # noqa: BLE001 — π.χ. WebM, που το Qt δεν διαβάζει
        from shared.anim_decode import iter_frames
        frame = next(iter(iter_frames(path)))
        return Media(_frame_image(frame), QSize(frame.width, frame.height))


def _frame_image(frame) -> QImage:
    image = QImage(frame.rgba.data, frame.width, frame.height, 4 * frame.width,
                   QImage.Format.Format_RGBA8888)
    return image.copy()                      # δεν μένει δεμένη με τον buffer του numpy


def anim_natural(path: Path) -> QSize:
    """Φυσικό μέγεθος κινούμενης εικόνας (αποκωδικοποιεί μόνο το πρώτο καρέ)."""
    from shared.anim_decode import probe
    info = probe(Path(path))
    return QSize(info.width, info.height)


class MediaCache:
    """Προφόρτωση σε νήμα (``prepare``) και ανάκτηση στη σχεδίαση (``get``).

    Κρατά στατικές εικόνες έτοιμες στο μέγεθος εμφάνισης και, για τις κινούμενες, μόνο το
    φυσικό τους μέγεθος (``natural``)· τα καρέ τους δεν αποθηκεύονται ποτέ όλα μαζί."""

    def __init__(self):
        self._lock = threading.Lock()
        self._items: dict[str, Media | None] = {}
        self._naturals: dict[str, QSize | None] = {}
        self._threads: list[threading.Thread] = []

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self._naturals.clear()

    def prepare(self, jobs: list[tuple[Path, QSize | None]], on_ready: Callable[[], None],
                anims: list[Path] | None = None) -> None:
        jobs = [(Path(p), box) for p, box in jobs if p is not None]
        anims = [Path(p) for p in (anims or []) if p is not None]
        if not jobs and not anims:
            return

        def work():
            for path in anims:
                self.natural(path)
            for path, box in jobs:
                key = str(path)
                with self._lock:
                    if key in self._items:
                        continue
                try:
                    media = load_media(path, box)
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

    def natural(self, path: Path) -> QSize | None:
        """Φυσικό μέγεθος κινούμενης εικόνας (None αν δεν ανοίγει)."""
        key = str(path)
        with self._lock:
            if key in self._naturals:
                return self._naturals[key]
        try:
            size = anim_natural(Path(path))
        except Exception as exc:  # noqa: BLE001 — π.χ. κινούμενο PNG (δεν γίνεται πια δεκτό): πρώτο καρέ με Qt
            try:
                size = first_frame(Path(path)).natural
            except Exception:  # noqa: BLE001
                print(f"[Σενάρια] Δεν ανοίγει η κινούμενη εικόνα {Path(path).name}: {exc}",
                      flush=True)
                size = None
        with self._lock:
            self._naturals.setdefault(key, size)
            return self._naturals[key]

    def fallback(self, path: Path) -> Media | None:
        """Πρώτο καρέ (cache) όταν η κινούμενη εικόνα δεν παίζει."""
        key = "first:" + str(path)
        with self._lock:
            if key in self._items:
                return self._items[key]
        try:
            media = first_frame(Path(path))
        except Exception:  # noqa: BLE001
            media = None
        with self._lock:
            self._items.setdefault(key, media)
            return self._items[key]


# --- σκηνή ------------------------------------------------------------------------------
class _Item:
    def __init__(self, key, step: dict, path, born: float, instant: bool):
        self.key = key
        self.step = step
        self.path = path
        self.born = born - 2 * FADE if instant else born
        self.dying: float | None = None
        self.levels = [0.0] * BARS
        self.player = None                  # AnimPlayer (κινούμενη εικόνα)
        self.player_size: tuple[int, int] | None = None
        self.player_offset = 0.0            # χρόνος βήματος όταν ξεκίνησε ο πρώτος player
        self.next_player = None             # ίδιο αρχείο σε μεγαλύτερη ανάλυση, ίδια θέση
        self.next_size: tuple[int, int] | None = None
        self.next_since = 0.0               # πότε ξεκίνησε ο νέος (χρόνος βήματος)
        self.regrow_blocked = False         # ο νέος δεν πρόλαβε ποτέ: μένει ο παλιός
        self.frame = None                   # τελευταίο Frame και η QImage του
        self.frame_image: QImage | None = None
        self.failed = False                 # δεν παίζει: μόνο πρώτο καρέ

    def close_player(self) -> None:
        for player in (self.player, self.next_player):
            if player is not None:
                player.close()
        self.player = self.next_player = None
        self.player_size = self.next_size = None
        self.frame = self.frame_image = None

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
        jobs, anims = [], []
        for step, path in items:
            if path is None or step["type"] not in ("image", "anim"):
                continue
            if step["type"] == "anim":
                anims.append(Path(path))
                continue
            box = fit_box(area_rect(size.width(), size.height(), step["area"]), step, None)
            jobs.append((Path(path), QSize(max(1, int(box.width())), max(1, int(box.height())))))
        self.media.prepare(jobs, lambda: None, anims)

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
        self.release()
        self.items = []
        self.media.clear()
        self._changed()

    def release(self) -> None:
        """Κλείνει όλους τους players κινούμενων εικόνων (ξαναρχίζουν αν ξαναφανούν)."""
        for item in self.items:
            item.close_player()

    def players(self) -> list:
        """Οι ενεργοί players (για tests και διαγνωστικά)."""
        return [player for item in self.items for player in (item.player, item.next_player)
                if player is not None]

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
        kept = []
        for item in self.items:
            if item.gone(now):
                item.close_player()
            else:
                kept.append(item)
        self.items = kept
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
        self.release()

    # -- σχεδίαση -------------------------------------------------------------------------
    def paintEvent(self, _event) -> None:   # noqa: N802 (Qt)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(self.rect(), QColor(theme.CARD_BG))
        try:
            self.render_into(painter, QRectF(self.rect()))
        finally:                            # ποτέ ανοιχτός QPainter μετά από σφάλμα (crash)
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
                scale = 1.0
                if target == QRectF(self.rect()) and self.text_basis and self.text_basis > width:
                    scale = self.text_basis / width
                self._paint_media(painter, area, item, now, scale)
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

    def _paint_media(self, painter: QPainter, area: QRectF, item: _Item, now: float,
                     scale: float = 1.0) -> None:
        if item.step["type"] == "anim":
            self._paint_anim(painter, area, item, now, scale)
            return
        box = fit_box(area, item.step, None)
        media = self.media.get(item.path, QSize(int(box.width()), int(box.height())))
        if media is None:
            return
        rect = fit_box(area, item.step, media.natural)
        if media.svg is not None:
            media.svg.render(painter, rect)
        elif media.image is not None:
            painter.drawImage(rect, media.image)

    def _paint_anim(self, painter: QPainter, area: QRectF, item: _Item, now: float,
                    scale: float) -> None:
        if item.path is None:
            return
        natural = self.media.natural(Path(item.path))
        if natural is None:
            return
        rect = fit_box(area, item.step, natural)
        image = None
        if not item.failed:
            try:
                image = self._anim_image(item, now, rect, scale)
            except Exception as exc:  # noqa: BLE001 — ένα αρχείο δεν ρίχνει τη σκηνή
                print(f"[Σενάρια] Η κινούμενη εικόνα {Path(item.path).name} δεν παίζει: {exc}",
                      flush=True)
                item.failed = True
                item.close_player()
        if image is None and item.failed:
            media = self.media.fallback(Path(item.path))
            image = media.image if media is not None else None
        if image is not None:
            painter.drawImage(rect, image)

    def _anim_image(self, item: _Item, now: float, rect: QRectF, scale: float) -> QImage | None:
        """Καρέ του χρόνου ``now`` από τον player του βήματος (τον δημιουργεί αν χρειάζεται)."""
        from shared.anim_decode import AnimPlayer
        # Μέγεθος αποκωδικοποίησης: όπως θα φανεί στην πλήρη σκηνή (και όταν στενεύει για
        # ανακοίνωση), ώστε να μη θολώνει όταν ξαναπλατύνει.
        want = (max(1, round(rect.width() * scale)), max(1, round(rect.height() * scale)))
        natural = self.media.natural(Path(item.path))
        if natural is not None and want[0] > natural.width():
            want = (natural.width(), natural.height())   # ποτέ μεγέθυνση στον decoder· ο QPainter
                                                         # μεγεθύνει στη σχεδίαση
        elapsed = max(0.0, now - item.born - FADE)
        if item.player is None:
            item.player = AnimPlayer(Path(item.path), want, depth=ANIM_DEPTH, loops=0)
            item.player_size = want
            item.player_offset = elapsed
        position = elapsed - item.player_offset     # χρόνος στο χρονολόγιο του player
        # Μεγαλύτερη περιοχή: νέος player στην ίδια θέση· ο παλιός δείχνει καρέ ώσπου ο νέος
        # να έχει έτοιμο το δικό του (χωρίς κενό, χωρίς επιστροφή στην αρχή, και σε παύση).
        if item.next_player is None and item.player_size is not None \
                and not item.regrow_blocked and want[0] > item.player_size[0] * ANIM_REGROW:
            item.next_player = AnimPlayer(Path(item.path), want, depth=ANIM_DEPTH, loops=0,
                                          position=position)
            item.next_size = want
            item.next_since = elapsed
        if item.next_player is not None:
            if item.next_player.error is not None:
                self._anim_failed(item, item.next_player.error)
                return None
            # Ο νέος καταναλώνει όσα καρέ του έχουν μείνει πίσω· αλλαγή μόνο όταν το καρέ του
            # καλύπτει τον τρέχοντα χρόνο (ανοχή ενός καρέ) και δεν είναι πριν από το καρέ
            # που ήδη φαίνεται: ποτέ επιστροφή σε προηγούμενη θέση.
            ahead = item.next_player.frame_at(position)
            shown = item.frame
            if ahead is not None and ahead.start + 2 * ahead.duration >= position \
                    and (shown is None or ahead.start >= shown.start):
                item.player.close()
                item.player, item.player_size = item.next_player, item.next_size
                item.next_player = item.next_size = None
            elif elapsed - item.next_since > ANIM_REGROW_WAIT:
                # Ο decoder δεν προλαβαίνει τη μεγαλύτερη ανάλυση: μένει η τρέχουσα, χωρίς
                # δεύτερο νήμα που δουλεύει άσκοπα.
                item.next_player.close()
                item.next_player = item.next_size = None
                item.regrow_blocked = True
        frame = item.player.frame_at(position)
        if item.player.error is not None:           # και στη μέση του αρχείου
            self._anim_failed(item, item.player.error)
            return None
        if frame is None:
            return item.frame_image             # μέχρι να έρθει το πρώτο καρέ: το προηγούμενο
        if frame is not item.frame:
            item.frame = frame
            item.frame_image = _frame_image(frame)
        return item.frame_image

    @staticmethod
    def _anim_failed(item: _Item, error) -> None:
        print(f"[Σενάρια] Η κινούμενη εικόνα {Path(item.path).name} δεν παίζει: {error}",
              flush=True)
        item.failed = True
        item.close_player()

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


__all__ = ["QtScenarioListener", "ScenarioStage", "MediaCache", "area_rect", "fit_box", "first_frame",
           "load_media", "split_text_px", "text_font", "text_px", "window_size"]
