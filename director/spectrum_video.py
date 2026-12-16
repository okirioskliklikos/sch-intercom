"""Εφέ φάσματος των σεναρίων ως βίντεο (απόφαση 15/12/2026, PR 124, docs/scenarios.md §3.4).

Ο Manager «ψήνει» το Φάσμα της ζωντανής ανακοίνωσης (κορδέλα, κύκλος, σωματίδια) σε WebM
(VP9 με διαφάνεια) που παίζει σε loop· οι Clients το παίζουν όπως κάθε κινούμενη εικόνα.
Επιλογές του βήματος: χρώματα (Βιολετί / Κόκκινο-πορτοκαλί / δικό σας χρώμα) και ένταση του
κυματισμού (Χαμηλή / Μεσαία / Υψηλή). Δεν ακολουθεί ήχο.

- Κορδέλα και κύκλος: η γεωμετρία του ``client.popup`` (18 ζώνες, ``ribbon``), 7 ζώνες
  γεμίσματος, glow/edge/κύρια γραμμή, 2ο κύμα στραμμένο 90° στο 50 % (όπως το Φάσμα).
- Σωματίδια: τα ίδια δεδομένα με τον shader (``client.spectrum_particles``: 239 ακτίνες,
  21.749 τελείες) και ο ίδιος τύπος κίνησης/μεγέθους/διαφάνειας, υπολογισμένα σε numpy (χωρίς GPU).
- Loop 12 s: τα χρώματα κάνουν μία στροφή, ο κυματισμός 11 κύκλους, κάθε τελεία ακέραιους
  κύκλους (η ταχύτητά της στρογγυλεύεται, έως ±8 %), το «τρεμόπαιγμα» 4 κύκλους· έτσι το
  τέλος ενώνεται με την αρχή χωρίς να φαίνεται.

Το βίντεο φτιάχνεται σε **ξεχωριστή διεργασία** (χαμηλή προτεραιότητα), ώστε ο ήχος της
ζωντανής ανακοίνωσης στον Manager να μη διακόπτεται: ``python -m director.spectrum_video
render <κλειδί> <αρχείο.webm>``. ``SpectrumMaker`` φτιάχνει στο παρασκήνιο όσα λείπουν από το
``ScenarioStore``.
"""
from __future__ import annotations

from collections.abc import Callable
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time

import numpy as np

from shared import scenario as sc

LOOP = 12.0                    # s
FPS = 25                       # όσο και το Φάσμα της ανακοίνωσης
SIZE = 480                     # px (τετράγωνο)
CRF = "38"                     # crf 30: 15–18 MB· 45: χάνονται οι αχνές τελείες (μέτρηση 15/12)
COLOR_TURNS = 1                # στροφές των χρωμάτων ανά loop (0,52 rad/s)
WAVE_CYCLES = 11               # κύκλοι κυματισμού ανά loop (5,76 rad/s· PR 124: 6)
TWINKLE_CYCLES = 4             # «τρεμόπαιγμα» σωματιδίων (2,09 rad/s· Φάσμα: 1,7 × 1,2)
#: Στάθμη των 18 ζωνών: βάση + πλάτος × ημίτονο (PR 124: 0,48 + 0,43 sin(0,75 i + 6 t)).
INTENSITY = {"low": (0.30, 0.16), "mid": (0.40, 0.30), "high": (0.48, 0.43)}
RENDER_TIMEOUT = 600.0         # s
BELOW_NORMAL = 0x00004000      # Windows: BELOW_NORMAL_PRIORITY_CLASS
NO_WINDOW = 0x08000000         # Windows: CREATE_NO_WINDOW

_KEY = re.compile(r"^s(\d+)-(violet|alarm|custom)(?:-([0-9a-f]{6}))?-(low|mid|high)$")


def parse_key(key: str) -> dict:
    """«s1-custom-0e7490-mid» → ρυθμίσεις βήματος (ValueError αν δεν είναι έγκυρο)."""
    match = _KEY.fullmatch(key or "")
    if not match or int(match[1]) != sc.SPECTRUM_VERSION \
            or (match[2] == "custom") != (match[3] is not None):
        raise ValueError(f"Μη έγκυρο κλειδί εφέ φάσματος: {key}")
    step = {"palette": match[2], "intensity": match[4]}
    if match[3]:
        step["color"] = f"#{match[3]}"
    if sc.spectrum_key(step) != key:
        raise ValueError(f"Μη έγκυρο κλειδί εφέ φάσματος: {key}")
    return step


def file_name(key: str) -> str:
    """Όνομα του αρχείου στο scenarios.json: «Εφέ φάσματος · Κόκκινο-πορτοκαλί · Υψηλή»."""
    return f"Εφέ φάσματος · {sc.spectrum_label(parse_key(key))}"


# --- χρώματα --------------------------------------------------------------------------------
def _rgb(color: str) -> tuple[float, float, float]:
    color = color.lstrip("#")
    return tuple(int(color[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _mix(a, b, t: float):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


class Palette:
    """Χρώματα ανά γωνία (στροφή 0–1): κορδέλα (main), glow, edge, κύκλος, σωματίδια."""

    def __init__(self, step: dict):
        from shared.ui import theme
        options = sc.check_spectrum(step)
        if options["palette"] == "violet":
            # Ίδια χρώματα με το Φάσμα της ζωντανής ανακοίνωσης (client/qt_popup.py).
            self.stops = [_rgb(theme.SPECTRUM)]
            self.fixed = {"glow": (176 / 255, 117 / 255, 242 / 255),
                          "edge": (139 / 255, 72 / 255, 221 / 255),
                          "ring": (91 / 255, 43 / 255, 173 / 255),
                          "dots": _rgb(theme.SPECTRUM_PARTICLES)}
        elif options["palette"] == "alarm":
            red, orange, gold = (_rgb(theme.SPECTRUM_ALARM_RED),
                                 _rgb(theme.SPECTRUM_ALARM_ORANGE),
                                 _rgb(theme.SPECTRUM_ALARM_GOLD))
            self.stops = [red, orange, gold, orange, red]
            self.fixed = {}
        else:
            self.stops = [_rgb(options["color"])]
            self.fixed = {}

    def main(self, turn: np.ndarray) -> np.ndarray:
        """(n,) στροφές → (n, 3) χρώματα, κυκλικά."""
        stops = np.array(self.stops + [self.stops[0]])
        pos = np.mod(turn, 1.0) * (len(stops) - 1)
        index = np.minimum(pos.astype(int), len(stops) - 2)
        frac = (pos - index)[:, None]
        return stops[index] * (1 - frac) + stops[index + 1] * frac

    def role(self, name: str, turn: np.ndarray) -> np.ndarray:
        if name in self.fixed:
            return np.broadcast_to(np.array(self.fixed[name]), (len(turn), 3))
        main = self.main(turn)
        if name == "glow":
            return main + (1 - main) * 0.45
        if name == "edge":
            return main + (1 - main) * 0.18
        if name == "ring":
            return main * 0.82
        return main                                    # «main» και «dots»


# --- σχεδίαση ενός καρέ ---------------------------------------------------------------------
_BAND_EDGES = (0, .08, .17, .25, .33, .42, .50, 1.0)
_BAND_ALPHA = (.30, .35, .40, .45, .50, .55, .60)
_LUT = 360


class Renderer:
    """Καρέ του loop ως premultiplied RGBA float (SIZE × SIZE × 4)."""

    def __init__(self, step: dict, size: int = SIZE):
        from client import popup as pp
        from client import spectrum_particles as rain
        self.pp, self.rain = pp, rain
        self.options = sc.check_spectrum(step)
        self.palette = Palette(step)
        self.size = size
        self.scale = size / pp.SIDE
        self.unit = pp.RADIUS * self.scale / 472.0
        data = np.frombuffer(rain.particle_data(), np.float32).reshape(-1, 7).astype(np.float64)
        self.rx, self.ry, self.rz, self.rw, self.start, speeds, self.dsize = data.T
        self.cycles = np.maximum(1, np.round(speeds * rain.SPEED * LOOP))
        self.angle = np.arctan2(self.ry, self.rx)
        turns = np.arange(_LUT) / _LUT
        self.lut = {name: self.palette.role(name, turns) for name in
                    ("main", "glow", "edge", "ring", "dots")}

    def levels(self, t: float) -> np.ndarray:
        base, amp = INTENSITY[self.options["intensity"]]
        wave = math.tau * WAVE_CYCLES / LOOP
        return np.array([base + amp * math.sin(0.75 * i + wave * t)
                         for i in range(self.pp.BANDS)])

    def _gradient(self, name: str, center, offset_deg: float):
        from PySide6.QtGui import QColor, QConicalGradient
        gradient = QConicalGradient(center, offset_deg)
        colors = self.lut[name]
        steps = 1 if len(self.palette.stops) == 1 else 24
        for k in range(steps + 1):
            r, g, b = colors[int(k / max(steps, 1) * (_LUT - 1)) % _LUT]
            gradient.setColorAt(k / max(steps, 1), QColor.fromRgbF(r, g, b))
        return gradient

    def _contour(self, span: np.ndarray):
        from PySide6.QtCore import QPointF
        pp, c = self.pp, self.size / 2
        radius = (pp.RADIUS + span) * self.scale
        return [QPointF(x, y) for x, y in zip((c + radius * pp.COS).tolist(),
                                               (c + radius * pp.SIN).tolist())]

    def _ribbon(self, painter, span: np.ndarray, offset: float, opacity: float) -> None:
        from PySide6.QtGui import QPainterPath, QPen, QPolygonF
        from PySide6.QtCore import QPointF
        center = QPointF(self.size / 2, self.size / 2)
        fill = self._gradient("main", center, offset)
        for low, high, alpha in zip(_BAND_EDGES, _BAND_EDGES[1:], _BAND_ALPHA):
            path = QPainterPath()
            path.addPolygon(QPolygonF(self._contour(span * high)
                                      + self._contour(span * low)[::-1]))
            path.closeSubpath()
            painter.setOpacity(alpha * opacity)
            painter.fillPath(path, fill)
        edge = QPainterPath()
        edge.addPolygon(QPolygonF(self._contour(span)))
        for name, width, alpha in (("glow", 3.8, 55 / 255), ("edge", 1.9, 100 / 255),
                                   ("main", 0.8, 1.0)):
            painter.setOpacity(alpha * opacity)
            painter.strokePath(edge, QPen(self._gradient(name, center, offset), width * self.scale))
        painter.setOpacity(1.0)

    def shape(self, t: float) -> np.ndarray:
        """Κορδέλα + κύκλος (QPainter), premultiplied RGBA float."""
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QImage, QPainter, QPen
        image = QImage(self.size, self.size, QImage.Format.Format_RGBA8888_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            center = QPointF(self.size / 2, self.size / 2)
            span = self.pp.ribbon(self.levels(t))
            offset = -360.0 * COLOR_TURNS * t / LOOP
            painter.save()
            painter.translate(center)
            painter.rotate(90)
            painter.translate(-center)
            self._ribbon(painter, span, offset - 90, 0.5)
            painter.restore()
            self._ribbon(painter, span, offset, 1.0)
            painter.setOpacity(225 / 255)
            painter.setPen(QPen(self._gradient("ring", center, offset),
                                self.pp.RING_WIDTH * self.scale))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            radius = self.pp.RADIUS * self.scale
            painter.drawEllipse(center, radius, radius)
        finally:
            painter.end()
        raw = np.frombuffer(image.constBits(), np.uint8).reshape(self.size, self.size, 4)
        return raw.astype(np.float64) / 255.0

    def particles(self, t: float) -> np.ndarray:
        """Τα σωματίδια όπως οι PARTICLE_VERTEX/FRAGMENT του client/qt_spectrum_gl.py."""
        rain, size, unit = self.rain, self.size, self.unit
        limit = 1.0 - rain.CENTER
        d = np.mod(self.start + self.cycles * t / LOOP, 1.0)
        p = d / limit
        r = 468.0 * (1 - d)
        margin = max(1.6 * unit, 1.5625) + 1 + 4.1 * unit
        edge = np.clip(((472.0 - r) * unit - margin) / 1.5, 0, 1)
        twinkle = math.tau * TWINKLE_CYCLES / LOOP
        opacity = self.rw * (.84 + .16 * np.sin(self.rz + t * twinkle)) \
            * np.clip(1 - p, 0, 1) ** .65 * np.minimum(1, p * 35) * edge
        keep = (d < limit) & (opacity > 0.002)
        cx = size / 2 + self.rx[keep] * r[keep] * unit
        cy = size / 2 + self.ry[keep] * r[keep] * unit     # y του GL επάνω, της εικόνας κάτω
        half = .95 * self.dsize[keep] * (1 - .65 * p[keep]) * unit * .886226925
        opacity = opacity[keep]
        # Ίδια γωνία χρώματος με την κορδέλα (QConicalGradient: αριστερόστροφα από τα δεξιά).
        turn = (np.degrees(-self.angle[keep]) + 360.0 * COLOR_TURNS * t / LOOP) / 360.0
        colors = self.lut["dots"][(np.mod(turn, 1.0) * _LUT).astype(int) % _LUT]
        log_clear = np.zeros((size, size))
        color_sum = np.zeros((size, size, 3))
        weight = np.zeros((size, size))
        x0, y0 = np.floor(cx).astype(int), np.floor(cy).astype(int)
        for dx in range(-2, 3):
            for dy in range(-2, 3):
                x, y = x0 + dx, y0 + dy
                cover_x = np.clip(np.minimum(1, np.minimum(2 * half, .5 + half - np.abs(x + .5 - cx))), 0, 1)
                cover_y = np.clip(np.minimum(1, np.minimum(2 * half, .5 + half - np.abs(y + .5 - cy))), 0, 1)
                alpha = np.minimum(.999, .85 * rain.GAIN * opacity * cover_x * cover_y)
                ok = (alpha > 0) & (x >= 0) & (y >= 0) & (x < size) & (y < size)
                where = (y[ok], x[ok])
                np.add.at(log_clear, where, np.log1p(-alpha[ok]))
                np.add.at(weight, where, alpha[ok])
                for channel in range(3):
                    np.add.at(color_sum[..., channel], where, alpha[ok] * colors[ok, channel])
        alpha = 1 - np.exp(log_clear)
        rgb = color_sum / np.maximum(weight, 1e-9)[..., None]
        return np.dstack([rgb * alpha[..., None], alpha])

    def frame(self, t: float) -> np.ndarray:
        """Straight RGBA uint8: σωματίδια πάνω από κορδέλα/κύκλο (όπως στο Φάσμα)."""
        dots = self.particles(t)
        out = dots + self.shape(t) * (1 - dots[..., 3:4])
        alpha = out[..., 3:4]
        rgb = np.where(alpha > 0, out[..., :3] / np.maximum(alpha, 1e-9), 0)
        return (np.dstack([rgb, alpha]) * 255 + .5).clip(0, 255).astype(np.uint8)


def frame_count() -> int:
    return int(round(LOOP * FPS))


def render(key: str, out: Path, *, size: int = SIZE,
           cancel: Callable[[], bool] = lambda: False) -> Path:
    """Φτιάχνει το WebM του ``key`` στο ``out`` (ατομικά: πρώτα .part)."""
    import av
    from shared.anim_derive import WEBM_OPTIONS
    renderer = Renderer(parse_key(key), size)
    out = Path(out)
    partial = out.with_name(out.name + ".part")
    try:
        with av.open(str(partial), "w", format="webm") as container:
            stream = container.add_stream("libvpx-vp9", rate=FPS)
            ctx = stream.codec_context
            ctx.width = ctx.height = size
            ctx.pix_fmt = "yuva420p"
            ctx.options = dict(WEBM_OPTIONS, crf=CRF)
            for index in range(frame_count()):
                if cancel():
                    raise InterruptedError("Ακυρώθηκε")
                frame = av.VideoFrame.from_ndarray(renderer.frame(index / FPS), format="rgba")
                frame.pts = index
                for packet in stream.encode(frame):
                    container.mux(packet)
            for packet in stream.encode():
                container.mux(packet)
        os.replace(partial, out)
    finally:
        partial.unlink(missing_ok=True)
    return out


# --- στο παρασκήνιο του Manager -------------------------------------------------------------
def render_command(key: str, out: Path) -> list[str]:
    return [sys.executable, "-m", "director.spectrum_video", "render", key, str(out)]


class RenderCancelled(Exception):
    """Ο Manager κλείνει: η διεργασία δημιουργίας τερματίστηκε, δεν έμεινε αρχείο."""


def run_render(key: str, out: Path, *, timeout: float = RENDER_TIMEOUT,
               cancel: Callable[[], bool] = lambda: False) -> None:
    """Σε ξεχωριστή διεργασία χαμηλής προτεραιότητας (RuntimeError με το μήνυμά της).
    ``cancel()`` ελέγχεται κάθε 0,2 s: True → η διεργασία τερματίζεται (RenderCancelled)."""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    root = str(Path(__file__).resolve().parents[1])
    env["PYTHONPATH"] = os.pathsep.join(p for p in (root, env.get("PYTHONPATH")) if p)
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = BELOW_NORMAL | NO_WINDOW
    else:
        kwargs["preexec_fn"] = lambda: os.nice(10)
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(render_command(key, out), env=env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=errors, **kwargs)
        deadline = time.monotonic() + timeout
        try:
            while True:
                try:
                    code = process.wait(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    if cancel():
                        raise RenderCancelled() from None
                    if time.monotonic() > deadline:
                        raise RuntimeError(f"δεν τελείωσε σε {timeout:.0f} s") from None
        except BaseException:
            process.kill()
            process.wait()
            Path(out).unlink(missing_ok=True)
            Path(str(out) + ".part").unlink(missing_ok=True)
            raise
        if code != 0 or not Path(out).is_file():
            errors.seek(0)
            lines = errors.read().decode("utf-8", "replace").strip().splitlines()
            raise RuntimeError(lines[-1] if lines else f"κωδικός {code}")


class SpectrumMaker:
    """Φτιάχνει στο παρασκήνιο τα βίντεο που λείπουν (``store.missing_spectra()``), ένα τη φορά,
    και τα δίνει στο ``store.add_spectrum``. ``render``: (κλειδί, αρχείο, cancel=) → None.
    ``stop()`` (κλείσιμο του Manager, πριν από επαναφορά backup) τερματίζει και τη διεργασία που
    τρέχει· μετά από αυτό δεν μπαίνει κανένα αρχείο."""

    def __init__(self, store, *, log: Callable[[str], None] = print,
                 render: Callable[..., None] = run_render, retry_seconds: float = 300.0):
        self.store = store
        self.log = log
        self.render = render
        self.retry_seconds = retry_seconds
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._failed: dict[str, float] = {}
        self.current: str | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="spectrum-maker",
                                            daemon=True)
            self._thread.start()
        self._wake.set()

    def request(self) -> None:
        self._wake.set()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def pending(self) -> set[str]:
        """Κλειδιά που λείπουν ή φτιάχνονται τώρα (για τη σημείωση στον επεξεργαστή)."""
        return set(self.store.missing_spectra())

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(timeout=self.retry_seconds)
            self._wake.clear()
            self.run_once()

    def run_once(self) -> int:
        """Φτιάχνει όσα λείπουν· επιστρέφει πόσα έφτιαξε."""
        made = 0
        for key in sorted(self.store.missing_spectra()):
            if self._stop.is_set():
                break
            failed = self._failed.get(key)
            if failed is not None and time.monotonic() - failed < self.retry_seconds:
                continue
            self.current = key
            started = time.monotonic()
            with tempfile.TemporaryDirectory(prefix="spectrum-") as folder:
                out = Path(folder) / f"{key}.webm"
                try:
                    self.render(key, out, cancel=self._stop.is_set)
                    if self._stop.is_set():
                        break
                    self.store.add_spectrum(key, out)
                except RenderCancelled:
                    break
                except Exception as exc:  # noqa: BLE001 — ξαναδοκιμάζει αργότερα
                    self._failed[key] = time.monotonic()
                    self.log(f"[Σενάρια] Δεν φτιάχτηκε το {file_name(key)}: {exc}")
                    continue
                finally:
                    self.current = None
            self._failed.pop(key, None)
            made += 1
            self.log(f"[Σενάρια] Έτοιμο το {file_name(key)} "
                     f"({time.monotonic() - started:.0f} s)")
        return made


def _main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(prog="python -m director.spectrum_video")
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("render", help="φτιάχνει το WebM ενός εφέ φάσματος")
    cmd.add_argument("key", help="π.χ. s1-alarm-high ή s1-custom-0e7490-mid")
    cmd.add_argument("out")
    cmd.add_argument("--size", type=int, default=SIZE)
    args = parser.parse_args(argv)
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QGuiApplication
    _app = QGuiApplication.instance() or QGuiApplication([])   # για το QPainter
    started = time.monotonic()
    try:
        render(args.key, Path(args.out), size=args.size)
    except (ValueError, OSError, RuntimeError) as exc:
        print(f"Σφάλμα: {exc}", file=sys.stderr)
        return 1
    print(f"{args.out}: {Path(args.out).stat().st_size / 1024:.0f} KB "
          f"σε {time.monotonic() - started:.0f} s", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(_main())
