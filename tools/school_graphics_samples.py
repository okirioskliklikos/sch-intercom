"""Δείγματα κινούμενων εικόνων για τις μετρήσεις στο σχολικό PC (docs/scenarios.md §3.7).

Πιο «βαριά» από τα συνθετικά του ``shared.anim_selftest`` (που είναι σχεδόν μονόχρωμα και
αποκωδικοποιούνται πολύ γρήγορα): χρωματιστές διαβαθμίσεις, μαλακές άκρες διαφάνειας και
κόκκος σε όλο το καρέ, ώστε ο VP9 να δουλεύει όσο με ένα πραγματικό βίντεο.

* ``kinisi-1920.webm``: 1920×1080, 6 s, 25 καρέ/s, VP9 με διαφάνεια (το όριο εισαγωγής
  του Manager είναι 1920 px στη μεγάλη πλευρά).
* ``kinisi.gif``: 640×360, 60 καρέ των 0,05 s, με διαφάνεια.
* ``fasma-violet-mid.webm``: το Εφέ φάσματος σεναρίου (Βιολετί · Μεσαία), όπως το φτιάχνει
  ο Manager (``director.spectrum_video``), 480×480, 12 s.

Φτιάχνονται μία φορά, στον υπολογιστή που χτίζει το φορητό zip (``tools/make_portable.py
--graphics``), ώστε το σχολικό PC να μην κωδικοποιεί. Αν λείπουν, το
``tools/school_graphics_test.py`` τα φτιάχνει μόνο του (πιο αργά).
"""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path
import time

WEBM = "kinisi-1920.webm"
GIF = "kinisi.gif"
FASMA = "fasma-violet-mid.webm"
NAMES = (WEBM, GIF, FASMA)

WEBM_SIZE = (1920, 1080)
WEBM_SECONDS = 6
WEBM_FPS = 25
GIF_SIZE = (640, 360)
GIF_FRAMES = 60
GIF_DELAY_CS = 5


def _np():
    import numpy as np  # noqa: PLC0415
    return np


def _hue(h):
    """Χρώμα (0–1) από απόχρωση 0–1, σε πίνακα numpy (…, 3)."""
    np = _np()
    h = (h % 1.0) * 6.0
    c = np.ones_like(h)
    x = 1.0 - np.abs(h % 2.0 - 1.0)
    z = np.zeros_like(h)
    sector = h.astype(int) % 6
    r = np.choose(sector, [c, x, z, z, x, c])
    g = np.choose(sector, [x, c, c, x, z, z])
    b = np.choose(sector, [z, z, x, c, c, x])
    return np.stack([r, g, b], axis=-1)


class _Scene:
    """Καρέ RGBA: δύο κύκλοι με μαλακές άκρες που κινούνται, περιστρεφόμενες ρίγες χρώματος
    μέσα τους και κόκκος σε όλο το ορατό μέρος. Υπολογίζεται στο μισό μέγεθος και
    μεγαλώνει ×2 (γρήγορο), ο κόκκος μπαίνει στο πλήρες μέγεθος."""

    def __init__(self, width: int, height: int, seed: int = 7):
        np = _np()
        self.width, self.height = width, height
        self.hw, self.hh = max(1, width // 2), max(1, height // 2)
        y, x = np.mgrid[0:self.hh, 0:self.hw].astype(np.float32)
        self.x = x / self.hw
        self.y = y / self.hh
        self.aspect = self.hw / self.hh
        rng = np.random.default_rng(seed)
        self.grain = [rng.integers(-28, 29, (height, width, 1), dtype=np.int16)
                      for _ in range(4)]

    def frame(self, t: float):
        np = _np()
        x, y, a = self.x, self.y, self.aspect
        alpha = np.zeros_like(x)
        color = np.zeros(x.shape + (3,), np.float32)
        for k, (cx, cy, r, speed, hue0) in enumerate(((0.35, 0.5, 0.33, 1.0, 0.0),
                                                       (0.65, 0.45, 0.28, -1.4, 0.45))):
            px = cx + 0.18 * np.sin(speed * t * 1.3 + k)
            py = cy + 0.15 * np.cos(speed * t * 0.9 + 2 * k)
            d = np.sqrt(((x - px) * a) ** 2 + (y - py) ** 2)
            soft = np.clip((r - d) / 0.06, 0.0, 1.0)            # μαλακή άκρη
            angle = np.arctan2(y - py, (x - px) * a)
            stripes = 0.5 + 0.5 * np.sin(9 * angle + 14 * d - 4 * speed * t)
            hue = hue0 + 0.15 * stripes + 0.1 * t
            layer = _hue(hue) * (0.55 + 0.45 * stripes[..., None])
            color = color * (1 - soft[..., None]) + layer * soft[..., None]
            alpha = np.maximum(alpha, soft * (0.75 + 0.25 * stripes))
        half = np.dstack([color * 255, alpha[..., None] * 255]).astype(np.int16)
        full = half.repeat(2, axis=0).repeat(2, axis=1)[:self.height, :self.width]
        if full.shape[0] < self.height or full.shape[1] < self.width:
            pad = np.zeros((self.height, self.width, 4), np.int16)
            pad[:full.shape[0], :full.shape[1]] = full
            full = pad
        grain = self.grain[int(t * 25) % len(self.grain)]
        visible = full[..., 3:4] > 0
        full[..., :3] += np.where(visible, grain, 0)
        return full.clip(0, 255).astype(np.uint8)


def make_webm(path: Path, size: tuple[int, int] = WEBM_SIZE, seconds: int = WEBM_SECONDS,
              fps: int = WEBM_FPS) -> Path:
    """VP9 με διαφάνεια, ίδιες ρυθμίσεις με τα αντίγραφα του Client (shared.anim_derive)."""
    import av  # noqa: PLC0415
    from shared.anim_derive import WEBM_OPTIONS
    scene = _Scene(*size)
    path = Path(path)
    partial = path.with_name(path.name + ".part")
    with av.open(str(partial), "w", format="webm") as out:
        stream = out.add_stream("libvpx-vp9", rate=fps)
        ctx = stream.codec_context
        ctx.width, ctx.height = size
        ctx.pix_fmt = "yuva420p"
        ctx.options = dict(WEBM_OPTIONS)
        for index in range(seconds * fps):
            frame = av.VideoFrame.from_ndarray(scene.frame(index / fps), format="rgba")
            frame.pts = index
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
    partial.replace(path)
    return path


def make_gif(path: Path, size: tuple[int, int] = GIF_SIZE, frames: int = GIF_FRAMES,
             delay_cs: int = GIF_DELAY_CS) -> Path:
    """GIF με διαφάνεια: παλέτα 255 αποχρώσεων + διάφανο (θέση 0)."""
    import av  # noqa: PLC0415
    np = _np()
    scene = _Scene(*size)
    palette = np.zeros((256, 4), np.uint8)                       # BGRA
    rgb = (_hue(np.arange(255, dtype=np.float32) / 255) * 255).astype(np.uint8)
    palette[1:, 0], palette[1:, 1], palette[1:, 2] = rgb[:, 2], rgb[:, 1], rgb[:, 0]
    palette[1:, 3] = 255
    path = Path(path)
    partial = path.with_name(path.name + ".part")
    with av.open(str(partial), "w", format="gif") as out:
        stream = out.add_stream("gif")
        ctx = stream.codec_context
        ctx.width, ctx.height, ctx.pix_fmt = size[0], size[1], "pal8"
        ctx.time_base = Fraction(1, 100)
        stream.time_base = Fraction(1, 100)
        for i in range(frames):
            rgba = scene.frame(i * delay_cs / 100)
            r, g, b = (rgba[..., c].astype(np.float32) / 255 for c in range(3))
            hi, lo = np.maximum(np.maximum(r, g), b), np.minimum(np.minimum(r, g), b)
            span = np.maximum(hi - lo, 1e-6)
            hue = np.where(hi == r, (g - b) / span % 6,
                           np.where(hi == g, (b - r) / span + 2, (r - g) / span + 4)) / 6
            index = (1 + (hue % 1.0) * 254).astype(np.uint8)
            index[rgba[..., 3] < 128] = 0
            frame = av.VideoFrame.from_ndarray((index, palette), format="pal8")
            frame.pts = i * delay_cs
            frame.time_base = Fraction(1, 100)
            for packet in stream.encode(frame):
                packet.duration = delay_cs
                out.mux(packet)
        for packet in stream.encode():
            packet.duration = delay_cs
            out.mux(packet)
    partial.replace(path)
    return path


def make_fasma(path: Path) -> Path:
    """Το Εφέ φάσματος σεναρίου όπως το φτιάχνει ο Manager (Βιολετί · Μεσαία)."""
    from director import spectrum_video
    from shared import scenario as sc
    return spectrum_video.render(sc.spectrum_key({"palette": "violet", "intensity": "mid"}),
                                 Path(path))


MAKERS = {WEBM: make_webm, GIF: make_gif, FASMA: make_fasma}


def ensure(folder: Path, report=print) -> dict[str, Path]:
    """Τα δείγματα στο ``folder``· όσα λείπουν φτιάχνονται τώρα."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    found = {}
    for name in NAMES:
        path = folder / name
        if not path.is_file():
            report(f"Δημιουργία δείγματος {name}...")
            started = time.monotonic()
            MAKERS[name](path)
            report(f"  {name}: {path.stat().st_size / 1e6:.1f} MB σε "
                   f"{time.monotonic() - started:.0f} s")
        found[name] = path
    return found


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    ensure(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("samples"))
