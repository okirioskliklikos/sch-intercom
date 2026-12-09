"""Παράθυρο ανακοίνωσης στον Client (Ζωντανή ανακοίνωση Α3), χωρίς Qt.

Εδώ η λογική που ελέγχεται χωρίς γραφικά:

- :class:`AudioTap`: τα δείγματα που **παίζουν** (φωνή και ήχοι έναρξης/λήξης), από τα
  callbacks ήχου, για το animation.
- :class:`LevelMeter` και :class:`Ripples`: το «Απλό» (κύματα από τον κόκκινο κύκλο, mockup
  A3 / βίντεο apl-omilia-3, τιμές που κλείδωσε ο χρήστης 1/12/2026).
- :class:`Spectrum` και :func:`ribbon`: το «Φάσμα» (μωβ κορδέλα, demo 33).
- :class:`CpuMeter` και :class:`AnimationChoice`: μέτρηση CPU μόνο στις πρώτες
  :data:`SPECTRUM_CHECKS` χρήσεις του «Φάσματος»· πάνω από 15% → **μόνιμα** «Απλό»
  (απόφαση χρήστη 1/12/2026).
- :class:`Presence`: πότε κλείνει το παράθυρο (1 s αφού τελειώσει ο ήχος λήξης).
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import datetime as _dt
import math
import os
import random
import threading
import time

import numpy as np

from client import status as st

RATE = 16_000                 # ίδιο με τη φωνή· οι ήχοι 48 kHz υποδειγματοληπτούνται
TAP_SECONDS = 0.5
#: Δείγματα χωρίς νέο γράψιμο για τόσο → σιωπή (π.χ. ο ήχος τελείωσε).
TAP_STALE_SECONDS = 0.15
FPS = 25

# --- Παράθυρο (mockup c-ribbon / popup-apl) ------------------------------------------
POPUP_W, POPUP_H = 760, 400
#: Πλάτος του παραθύρου ως μέρος της οθόνης (απόφαση χρήστη 2/12/2026)· ποτέ μικρότερο από
#: POPUP_W × κλίμακα του Client. Animation και αποστάσεις μεγαλώνουν, το κείμενο όχι.
SCREEN_FRACTION = 0.5
TITLE_H = 40
#: Περιοχή περιεχομένου του παραθύρου (ο τίτλος είναι πλέον του συστήματος, απόφαση 1/12/2026).
CONTENT_H = 400               # ψηλότερο για μεγαλύτερο animation (απόφαση χρήστη 2/12/2026)
#: Το animation σχεδιάζεται ×ANIM_ZOOM σε σχέση με τα px του mockup (2/12/2026)· οι προεπισκοπήσεις 1.
ANIM_ZOOM = 1.25
#: Πάχος του δαχτυλιδιού γύρω από τον κύκλο του «Φάσματος» (px mockup· ήταν 1.35, 2/12/2026).
RING_WIDTH = 2.5
CENTER_Y = 175                # κέντρο animation από την κορυφή του περιεχομένου
CAPTION_Y = 350
#: Χωρίς κείμενο ο κύκλος και η λεζάντα κατεβαίνουν κάτω από τον τίτλο (6/12/2026).
CENTER_Y_SOLO = 190
CAPTION_Y_SOLO = 367
#: Σενάρια (c1): λεζάντα της στήλης ανακοίνωσης, απόσταση από το κάτω άκρο (px του mockup).
EMBEDDED_CAPTION_BOTTOM = 33
#: Πλάτος στήλης (px του mockup client/v3 c-ann) για το οποίο το animation έχει κλίμακα 1.
EMBEDDED_WIDTH = 400
CLOSE_AFTER_SECONDS = 1.0     # μετά το τέλος του ήχου λήξης
TITLE = "Ανακοίνωση από τη Διεύθυνση"
CAPTION = "Μετάδοση ανακοίνωσης…"

# --- Κείμενο ανακοίνωσης (Α4, mockup #c-with / #c-end-done) ----------------------------------
#: Πλάτος της στήλης του animation όταν υπάρχει κείμενο (η αναλογία που ενέκρινε ο χρήστης).
SPLIT_ANIM = 0.35
SEPARATOR_MARGIN = 26         # πάνω/κάτω από τη διαχωριστική γραμμή
SEPARATOR_GAP = 22            # γραμμή → κείμενο (+ TEXT_PAD_LEFT)
TEXT_PAD = (28, 30, 20, 6)    # πάνω, δεξιά, κάτω, αριστερά
#: Γράμματα του κειμένου × γράμματα της εφαρμογής (21 px στο mockup έναντι 14).
CLOSE = "Κλείσιμο"
#: Βάρος γραμμάτων του κειμένου ανακοίνωσης: semibold, ίδιο μέγεθος (απόφαση χρήστη 4/12/2026).
TEXT_WEIGHT = 600
DONE = "Ολοκληρώθηκε · {time}"
#: Τίτλος μέσα στο παράθυρο, σε όλες τις ανακοινώσεις (απόφαση χρήστη 6/12/2026, mockup
#: eikonidia/titlos/e-*): γράμματα του Client × HEADING_FONT (ακολουθεί μόνο την «Κλίμακα»).
#: Με κείμενο: πάνω, στο κέντρο της περιοχής του κειμένου· το κείμενο κεντράρεται κάθετα στο
#: κέντρο του κύκλου (ποτέ πάνω από τον τίτλο + HEADING_GAP). Χωρίς κείμενο: πάνω στο κέντρο
#: και ο κύκλος κατεβαίνει στο CENTER_Y_SOLO.
HEADING = "Ανακοίνωση"
HEADING_FONT = 1.4
HEADING_WEIGHT = 600
HEADING_TOP_SOLO = 22
HEADING_GAP = 12
TEXT_WITH = "with"
TEXT_END = "end"


def text_visible(text: dict | None, ended: bool) -> bool:
    """Α4: «Μαζί» από την αρχή, «Στο τέλος» μόλις τελειώσει η ανακοίνωση."""
    if not text or not text.get("text"):
        return False
    return text.get("mode") == TEXT_WITH or ended


def done_caption(when: float | None = None) -> str:
    return DONE.format(time=time.strftime("%H:%M", time.localtime(when)))

# --- Ρύθμιση ---------------------------------------------------------------------------
SPECTRUM = st.ANIMATION_SPECTRUM
SIMPLE = st.ANIMATION_SIMPLE
MODES = (SPECTRUM, SIMPLE)
LABELS = st.ANIMATION_LABELS
DESCRIPTIONS = {SPECTRUM: "Κορδέλα που ακολουθεί τη φωνή",
                SIMPLE: "Κύματα που ακολουθούν την ένταση, ελάχιστη επιβάρυνση"}
DEFAULT_MODE = SPECTRUM
#: Όριο CPU του «Φάσματος» (% όλου του υπολογιστή) και πόσες φορές μετριέται.
CPU_LIMIT = 15.0  # όλης της διεργασίας του Client (απόφαση χρήστη 2/12/2026, ήταν 10)
SPECTRUM_CHECKS = 3
#: Ελάχιστη διάρκεια μέτρησης· πιο σύντομη εμφάνιση δεν μετρά ως χρήση.
CPU_MIN_SECONDS = 3.0
AUTO_NOTE = st.ANIMATION_AUTO_NOTE
DIALOG_TITLE = "Animation ανακοίνωσης"
DIALOG_INTRO = "Τι δείχνει το παράθυρο της ανακοίνωσης σε αυτόν τον υπολογιστή."
DIALOG_NOTE = "Ισχύει από την επόμενη ανακοίνωση."
DIALOG_APPLY = "Εφαρμογή"
TOAST_TITLE = "Το animation άλλαξε σε «Απλό»"
TOAST_TEXT = ("Το «Φάσμα» χρειαζόταν πάνω από 15% της CPU σε αυτόν τον υπολογιστή. "
              "Μπορείτε να το επιλέξετε ξανά από τις Ρυθμίσεις.")


def auto_text(auto: dict) -> str:
    """Η κίτρινη σημείωση του διαλόγου όταν το «Απλό» μπήκε αυτόματα."""
    if auto.get("reason") == st.ANIMATION_REASON_GL:
        return ("Ενεργοποιήθηκε αυτόματα το «Απλό», γιατί αυτός ο υπολογιστής δεν υποστηρίζει "
                "OpenGL, που χρειάζεται το «Φάσμα».")
    when = auto.get("date") or ""
    try:
        day = _dt.date.fromisoformat(when)
        when = f"{day.day}/{day.month}/{day.year}"
    except ValueError:
        pass
    measured = f" (μετρήθηκε {when}: {auto.get('percent', 0):.0f}%)" if when else ""
    return ("Ενεργοποιήθηκε αυτόματα το «Απλό», γιατί το «Φάσμα» χρειάζεται πάνω από 15% "
            f"της CPU σε αυτόν τον υπολογιστή{measured}.")


# --- Δείγματα που παίζουν ------------------------------------------------------------------
class AudioTap:
    """Τα τελευταία δείγματα μιας εξόδου ήχου, mono float στα 16 kHz.

    ``write`` καλείται από το callback ήχου (γρήγορο, χωρίς allocation μεγάλων πινάκων)·
    ``latest`` από το GUI. ``delay``: καθυστέρηση της κάρτας ήχου (s), ώστε το animation να
    ακολουθεί ό,τι ακούγεται, όχι ό,τι μπήκε στην ουρά.
    """

    def __init__(self, *, seconds: float = TAP_SECONDS, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.delay = 0.0
        self._ring = np.zeros(int(seconds * RATE), np.float32)
        self._written = 0
        self._last: float | None = None
        self._lock = threading.Lock()

    def write(self, data, rate: int = RATE) -> None:
        samples = np.frombuffer(data, dtype=np.int16)
        if rate != RATE:
            step = max(1, round(rate / RATE))
            usable = len(samples) // step * step
            samples = samples[:usable].reshape(-1, step).mean(axis=1)
        values = samples.astype(np.float32) / 32768.0
        size = len(self._ring)
        if len(values) > size:
            values = values[-size:]
        with self._lock:
            start = self._written % size
            end = start + len(values)
            if end <= size:
                self._ring[start:end] = values
            else:
                split = size - start
                self._ring[start:] = values[:split]
                self._ring[:end - size] = values[split:]
            self._written += len(values)
            self._last = self.clock()

    def latest(self, count: int) -> np.ndarray:
        """Τα ``count`` δείγματα που ακούγονται τώρα (μηδενικά όσα δεν υπάρχουν)."""
        out = np.zeros(count, np.float32)
        with self._lock:
            if self._last is None:
                return out
            since = self.clock() - self._last
            if since > TAP_STALE_SECONDS + self.delay:
                return out
            # Το callback γράφει μπροστά από ό,τι ακούγεται κατά ``delay``· ανάμεσα στα
            # callbacks ο χρόνος κυλά, οπότε το τέλος μετακινείται ομαλά.
            behind = int(max(0.0, self.delay - since) * RATE)
            end = self._written - behind
            size = len(self._ring)
            start = max(end - count, self._written - size, 0)
            if end <= start:
                return out
            indices = np.arange(start, end) % size
            out[count - (end - start):] = self._ring[indices]
        return out

    def clear(self) -> None:
        with self._lock:
            self._ring[:] = 0
            self._written = 0
            self._last = None


class Taps:
    """Φωνή + ήχοι έναρξης/λήξης (σπάνια ταυτόχρονα· αθροίζονται)."""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic):
        self.voice = AudioTap(clock=clock)
        self.chime = AudioTap(clock=clock)

    def latest(self, count: int) -> np.ndarray:
        return self.voice.latest(count) + self.chime.latest(count)


# --- «Απλό» ----------------------------------------------------------------------------
CIRCLE = 76                   # διάμετρος κεντρικού κύκλου (px του mockup)
CIRCLE_BORDER = 3             # περίγραμμα live_dark
ICON_SIZE = 30
REACH_MIN, REACH_MAX = 15, 65 # πόσο βγαίνει το κύμα έξω από τον κύκλο, ανάλογα με την ένταση
LIFE_QUIET, LIFE_LOUD = 2.8, 1.4
ALPHA_QUIET, ALPHA_LOUD = 0.25, 0.50
LOUD = 0.7                    # πάνω από εδώ: νέο κύμα αμέσως
BURST_GAP = 0.25
IDLE_GAP = (0.7, 1.4)
LEVEL_WINDOW = 640            # 40 ms
ATTACK, RELEASE = 18.0, 5.0


def level_of(samples: np.ndarray) -> float:
    """Στάθμη 0..1 από RMS: −48 dBFS → 0, −8 dBFS → 1."""
    if len(samples) == 0:
        return 0.0
    rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float64))))
    return min(1.0, max(0.0, (20 * math.log10(max(rms, 1e-6)) + 48) / 40))


class LevelMeter:
    """Γρήγορο ανέβασμα, αργό πέσιμο (όπως στο βίντεο που εγκρίθηκε)."""

    def __init__(self):
        self.level = 0.0

    def update(self, samples: np.ndarray, dt: float) -> float:
        target = level_of(samples)
        speed = ATTACK if target > self.level else RELEASE
        self.level += (target - self.level) * min(1.0, dt * speed)
        return self.level


@dataclass
class Ripple:
    born: float
    life: float
    alpha: float
    reach: float


class Ripples:
    """Γεμάτοι κύκλοι που απομακρύνονται και σβήνουν· κάθε κύμα κρατά την ένταση της
    στιγμής που γεννήθηκε (διάρκεια, αρχική αδιαφάνεια, απόσταση)."""

    def __init__(self, rng: random.Random | None = None):
        self.rng = rng or random.Random()
        self.waves: list[Ripple] = []
        self.next_spawn = 0.0
        self.last_spawn = -math.inf
        self.was_loud = False

    def update(self, now: float, level: float) -> list[tuple[float, float]]:
        """Επιστρέφει (ακτίνα, αδιαφάνεια) για κάθε ζωντανό κύμα, από το μεγαλύτερο."""
        loud = level > LOUD
        if (loud and not self.was_loud and now - self.last_spawn >= BURST_GAP) \
                or now >= self.next_spawn:
            self.waves.append(Ripple(now, LIFE_QUIET - (LIFE_QUIET - LIFE_LOUD) * level,
                                     ALPHA_QUIET + (ALPHA_LOUD - ALPHA_QUIET) * level,
                                     REACH_MIN + (REACH_MAX - REACH_MIN) * level))
            self.last_spawn = now
            self.next_spawn = now + self.rng.uniform(*IDLE_GAP)
        self.was_loud = loud
        alive, shapes = [], []
        for wave in self.waves:
            progress = (now - wave.born) / wave.life
            if progress >= 1:
                continue
            alive.append(wave)
            eased = 1 - (1 - max(0.0, progress)) ** 3
            shapes.append((CIRCLE / 2 + wave.reach * eased, wave.alpha * (1 - progress)))
        self.waves = alive
        return sorted(shapes, reverse=True)


# --- «Φάσμα» (demo 33) -------------------------------------------------------------------
BANDS = 18
WINDOW = 2720                 # ~170 ms στα 16 kHz (όπως 4096 στα 24 kHz του demo)
RADIUS = 67.15
WAVE_HEIGHT = 38.85
SIDE = 228
RIGHT_WEIGHTS = np.array([
    .33928494, .38467844, .37655984, .39789526, .36712134, .39288437,
    .46660519, .666451, .94799805, .90620146, .88445072, .8913322,
    .77895793, .73019872, .73570041, .3849506, .64678886, .82747991,
])
#: Σημεία γύρω από τον κύκλο (κάθε 1,5°· το demo είχε 721, ίδια εικόνα με λιγότερη CPU).
POINTS = 241
ANGLES = np.linspace(-math.pi, math.pi, POINTS)
COS, SIN = np.cos(ANGLES), np.sin(ANGLES)


class Spectrum:
    """18 ζώνες 45 Hz–7,8 kHz (Nyquist 8 kHz) με ομαλό ανέβασμα/πέσιμο."""

    def __init__(self):
        self.window = np.hanning(WINDOW).astype(np.float32)
        self.norm = float(self.window.sum())
        frequencies = np.fft.rfftfreq(2 * WINDOW, 1 / RATE)
        edges = np.geomspace(45, 7800, BANDS + 1)
        self.slices = []
        for low, high in zip(edges, edges[1:]):
            index = np.nonzero((frequencies >= low) & (frequencies < high))[0]
            if len(index) == 0:     # πολύ στενή ζώνη: το κοντινότερο bin
                index = np.array([int(np.argmin(np.abs(frequencies - low)))])
            self.slices.append((int(index[0]), int(index[-1]) + 1))
        self.levels = np.zeros(BANDS)

    def update(self, samples: np.ndarray) -> np.ndarray:
        chunk = samples[-WINDOW:]
        if len(chunk) < WINDOW:
            chunk = np.pad(chunk, (WINDOW - len(chunk), 0))
        magnitude = 2 * np.abs(np.fft.rfft(chunk * self.window, n=2 * WINDOW)) / self.norm
        peaks = np.array([magnitude[a:b].max() for a, b in self.slices])
        target = np.clip((peaks - .012) / .20, 0, 1) ** .78
        speed = np.where(target > self.levels, .64, .34)
        self.levels += speed * (target - self.levels)
        return np.where(self.levels > .012, self.levels, 0.)


def _geometry():
    angle_from_top = np.arcsin(SIN) + math.pi / 2
    right_edges = np.r_[0, np.cumsum(RIGHT_WEIGHTS)] * math.pi / RIGHT_WEIGHTS.sum()
    left = angle_from_top * BANDS / math.pi
    right = np.interp(angle_from_top, right_edges, np.arange(BANDS + 1))
    shifted = np.where(COS >= 0, 2 * BANDS - right, left) - .5
    index = np.floor(shifted).astype(int)
    fraction = shifted - index
    half = np.mod(2 * fraction, 1)
    return index % (2 * BANDS), (index + 1) % (2 * BANDS), fraction < .5, half**2 * (3 - 2*half)


GEOMETRY = _geometry()


def ribbon(levels: np.ndarray) -> np.ndarray:
    """Πόσο βγαίνει η κορδέλα (px) σε κάθε γωνία (ANGLES), από τις 18 ζώνες."""
    left_index, right_index, first_half, ease = GEOMETRY
    repeated = np.tile(levels, 2)
    left, right = repeated[left_index], repeated[right_index]
    valley = .84 * np.minimum(left, right)
    start = np.where(first_half, left, valley)
    end = np.where(first_half, valley, right)
    return WAVE_HEIGHT * (start + (end - start) * ease)


class IdleBumps:
    """Μικρά «κυματάκια» στον κύκλο όταν δεν μιλά κανείς (όπως στο demo 33)."""

    def __init__(self, rng: random.Random | None = None):
        self.rng = rng or random.Random()
        self.active: list[tuple] = []

    def _add(self, now: float) -> None:
        occupied = {wave[2] for wave in self.active}
        free = [slot for slot in range(12) if slot not in occupied]
        if not free:
            return
        slot = self.rng.choice(free)
        self.active.append((now, self.rng.uniform(.65, 1.42), slot,
                            slot * math.tau / 12 + self.rng.uniform(-.10, .10),
                            self.rng.uniform(-.13, .13), self.rng.uniform(4.5, 5.5)))

    def update(self, now: float) -> list[np.ndarray]:
        self.active = [w for w in self.active if now < w[0] + w[1]]
        if len(self.active) < self.rng.randint(1, 6):
            self._add(now)
        spans = []
        for start, duration, _, angle, velocity, height in self.active:
            progress = (now - start) / duration
            envelope = math.sin(math.pi * progress) ** 2
            motion = -math.cos(math.tau * progress)
            relative = ANGLES - angle - velocity * progress
            relative = np.arctan2(np.sin(relative), np.cos(relative))
            arc = .5 + .5 * np.cos(math.pi * np.minimum(1, np.abs(relative) / .34))
            span = height * envelope * motion * arc
            if np.max(np.abs(span)) > .22:
                spans.append(span)
        return spans


# --- CPU και επιλογή animation ---------------------------------------------------------------
class CpuMeter:
    """CPU της διεργασίας του Client ως % όλου του υπολογιστή (όλοι οι πυρήνες)."""

    def __init__(self, *, process_time: Callable[[], float] = time.process_time,
                 clock: Callable[[], float] = time.monotonic, cpus: int | None = None):
        self.process_time = process_time
        self.clock = clock
        self.cpus = max(1, cpus or os.cpu_count() or 1)
        self._start: tuple[float, float] | None = None

    def start(self) -> None:
        self._start = (self.clock(), self.process_time())

    @property
    def running(self) -> bool:
        return self._start is not None

    def stop(self) -> tuple[float, float] | None:
        """(διάρκεια s, % CPU) ή None αν δεν μετρούσε."""
        if self._start is None:
            return None
        wall0, cpu0 = self._start
        self._start = None
        wall = self.clock() - wall0
        if wall <= 0:
            return None
        return wall, 100.0 * (self.process_time() - cpu0) / (wall * self.cpus)


REASON_CPU = st.ANIMATION_REASON_CPU
REASON_GL = st.ANIMATION_REASON_GL


def clean_auto(auto) -> dict | None:
    return st.clean_animation_auto(auto)


def clean_settings(data: dict) -> dict:
    """Οι ρυθμίσεις animation από το client-settings.json (άκυρες τιμές → προεπιλογές)."""
    mode = data.get("animation")
    auto = data.get("animation_auto")
    checks = data.get("spectrum_checks")
    auto = clean_auto(auto)
    return {"animation": mode if mode in MODES else DEFAULT_MODE,
            "animation_auto": auto,
            "spectrum_checks": checks if type(checks) is int and 0 <= checks <= SPECTRUM_CHECKS
            else 0}


class AnimationChoice:
    """Ποιο animation παίζει και ο κανόνας CPU.

    - Μέτρηση μόνο στις πρώτες :data:`SPECTRUM_CHECKS` χρήσεις του «Φάσματος» (≥ 3 s).
    - Πάνω από :data:`CPU_LIMIT` → μόνιμα «Απλό», ``on_auto`` μία φορά (ειδοποίηση).
    - Αν ο χρήστης ξαναδιαλέξει «Φάσμα», δεν ξαναμετράται ποτέ.

    ``save(**fields)`` γράφει στο client-settings.json.
    """

    def __init__(self, settings: dict | None = None, *,
                 save: Callable[..., object] | None = None,
                 on_auto: Callable[[dict], None] | None = None,
                 today: Callable[[], _dt.date] = _dt.date.today,
                 limit: float = CPU_LIMIT):
        data = clean_settings(settings or {})
        self.mode: str = data["animation"]
        self.auto: dict | None = data["animation_auto"]
        self.checks: int = data["spectrum_checks"]
        self.save = save
        self.on_auto = on_auto
        #: Αλλαγή χωρίς ειδοποίηση (π.χ. χωρίς OpenGL): το GUI ενημερώνει τις Πληροφορίες.
        self.on_change: Callable[[], None] | None = None
        self.today = today
        #: Όριο % CPU (μόνο οι πραγματικές δοκιμές το αλλάζουν, κρυφό --test-cpu-limit).
        self.limit = limit
        #: Τελευταία μέτρηση (διάρκεια s, % CPU), για τις δοκιμές και το log.
        self.last: tuple[float, float] | None = None
        self._lock = threading.Lock()

    def snapshot(self) -> dict:
        with self._lock:
            return {"mode": self.mode, "auto": dict(self.auto) if self.auto else None,
                    "checks": self.checks,
                    "last": [round(v, 2) for v in self.last] if self.last else None}

    @property
    def should_measure(self) -> bool:
        with self._lock:
            return self.mode == SPECTRUM and self.checks < SPECTRUM_CHECKS

    def choose(self, mode: str) -> None:
        """Επιλογή του χρήστη από τον διάλογο."""
        if mode not in MODES:
            raise ValueError(mode)
        with self._lock:
            self.mode = mode
            self.auto = None
            if mode == SPECTRUM:
                self.checks = SPECTRUM_CHECKS   # ο χρήστης το θέλει: χωρίς νέα μέτρηση
        self._persist()

    def no_gl(self, detail: str = "") -> None:
        """Χωρίς OpenGL (ή σφάλμα shader): κατευθείαν και μόνιμα «Απλό», χωρίς ειδοποίηση."""
        with self._lock:
            if self.mode != SPECTRUM:
                return
            self.mode = SIMPLE
            self.auto = {"reason": REASON_GL, "date": self.today().isoformat()}
        self._persist()
        print(f"[Client] «Φάσμα» χωρίς OpenGL ({detail or '—'}) → μόνιμα «Απλό»", flush=True)
        if self.on_change is not None:
            self.on_change()

    def measured(self, seconds: float, percent: float) -> bool:
        """Αποτέλεσμα μίας χρήσης του «Φάσματος»· True αν πέρασε μόνιμα στο «Απλό»."""
        with self._lock:
            if self.mode != SPECTRUM or self.checks >= SPECTRUM_CHECKS \
                    or seconds < CPU_MIN_SECONDS:
                return False
            self.checks += 1
            self.last = (seconds, percent)
            switched = percent > self.limit
            if switched:
                self.mode = SIMPLE
                self.auto = {"reason": REASON_CPU, "percent": round(percent, 1),
                             "date": self.today().isoformat()}
            auto = dict(self.auto) if self.auto else None
        self._persist()
        print(f"[Client] «Φάσμα»: CPU {percent:.1f}% σε {seconds:.0f} s (μέτρηση {self.checks}/"
              f"{SPECTRUM_CHECKS})" + (" → μόνιμα «Απλό»" if switched else ""), flush=True)
        if switched and self.on_auto is not None:
            try:
                self.on_auto(auto)
            except Exception:  # noqa: BLE001 — η ειδοποίηση δεν σταματά τίποτα
                pass
        return switched

    def _persist(self) -> None:
        if self.save is None:
            return
        with self._lock:
            fields = {"animation": self.mode, "animation_auto": self.auto,
                      "spectrum_checks": self.checks}
        try:
            self.save(**fields)
        except (OSError, ValueError) as exc:
            print(f"[Client] Δεν αποθηκεύτηκε η ρύθμιση animation: {exc}", flush=True)


# --- Πότε φαίνεται το παράθυρο ---------------------------------------------------------------
class Presence:
    """Ανακοίνωση σε εξέλιξη ή ήχος που ακόμη παίζει (φωνή στην ουρά, ήχος λήξης).

    ``busy`` το δίνει η λήψη ήχου (``attach``)· το GUI ρωτά ``should_close`` στο ρυθμό του
    animation.
    """

    def __init__(self, *, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self._busy: Callable[[], bool] | None = None
        self._active = False
        self._idle_since: float | None = None
        self._lock = threading.Lock()

    def attach(self, busy: Callable[[], bool] | None) -> None:
        with self._lock:
            self._busy = busy

    def set_active(self, active: bool) -> None:
        with self._lock:
            self._active = active
            self._idle_since = None

    @property
    def active(self) -> bool:
        with self._lock:
            return self._active

    def playing(self) -> bool:
        with self._lock:
            if self._active:
                return True
            busy = self._busy
        if busy is None:
            return False
        try:
            return bool(busy())
        except Exception:  # noqa: BLE001
            return False

    def should_close(self) -> bool:
        if self.playing():
            with self._lock:
                self._idle_since = None
            return False
        now = self.clock()
        with self._lock:
            if self._idle_since is None:
                self._idle_since = now
            return now - self._idle_since >= CLOSE_AFTER_SECONDS


def fit_scale(base: float, screen_width: float) -> float:
    """Κλίμακα του παραθύρου ανακοίνωσης: SCREEN_FRACTION της οθόνης, όχι κάτω από ``base``."""
    if screen_width <= 0:
        return base
    return max(base, SCREEN_FRACTION * screen_width / POPUP_W)


__all__ = ["AnimationChoice", "AudioTap", "CpuMeter", "IdleBumps", "LevelMeter", "Presence",
           "Ripples", "Spectrum", "Taps", "auto_text", "clean_settings", "fit_scale", "level_of", "ribbon"]
