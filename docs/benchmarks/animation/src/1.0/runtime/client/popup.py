import math, random, numpy as np
RATE = 16_000                 # ίδιο με τη φωνή· οι ήχοι 48 kHz υποδειγματοληπτούνται
RING_WIDTH = 2.5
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

