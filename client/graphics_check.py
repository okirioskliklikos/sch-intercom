"""Έλεγχος γραφικών του Client (#125, απόφαση χρήστη 15/12/2026).

Τρέχει **στην πρώτη εκκίνηση** μετά την εγκατάσταση (όταν δεν υπάρχει έγκυρο προφίλ στο
client-settings.json· οι ενημερώσεις το κρατούν) και με «Επανέλεγχος» από τον διάλογο
«Animation ανακοίνωσης». Γράφει ένα προφίλ ``graphics`` (client.status.clean_graphics):

1. Υπάρχει OpenGL; Το OpenGL λογισμικού (llvmpipe, softpipe, Microsoft Basic Render,
   SwiftShader…) μετρά ως «Απουσία OpenGL».
2. Αν υπάρχει, σχεδιάζει το «Φάσμα» για :data:`SECONDS` s σε **κρυφή** επιφάνεια OpenGL, στο
   μέγεθος του παραθύρου ανακοίνωσης, με τον ίδιο κώδικα (``SpectrumRenderer``), 25 καρέ/s,
   με δικό του δείγμα ήχου (FFT σε κάθε καρέ). CPU της διεργασίας (user + system) ως % όλου
   του υπολογιστή· πάνω από ``popup.CPU_LIMIT`` προτείνεται «Απλό».

Ο έλεγχος τρέχει σε **ξεχωριστή διεργασία** (``python -m client.graphics_check``) με όριο
:data:`TIMEOUT` s, ώστε ένας οδηγός γραφικών που «σκάει» να μη ρίξει τον Client· ο Client
τον σταματά αμέσως αν ξεκινήσει ανακοίνωση ή σενάριο (:class:`GraphicsCheck`).
"""
from __future__ import annotations

import argparse
from collections.abc import Callable
import datetime as _dt
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

from client import status as st

#: Διάρκεια μέτρησης του «Φάσματος» και ζέσταμα πριν (δεν μετρά).
SECONDS = 8.0
WARMUP = 1.0
#: Όριο όλου του ελέγχου (εκκίνηση Python/Qt + μέτρηση).
TIMEOUT = 30.0
#: Καθυστέρηση του πρώτου ελέγχου μετά την εκκίνηση του Client (να ησυχάσει η εκκίνηση).
FIRST_DELAY = 10.0
#: Μόνο για δοκιμές σε μηχάνημα χωρίς κάρτα γραφικών (Xvfb + llvmpipe): το OpenGL λογισμικού
#: μετρά σαν κανονικό.
SOFTWARE_OK_ENV = "SCH_INTERCOM_TEST_SOFTWARE_GL"
#: Μόνο για το live test: άλλο όνομα renderer (π.χ. «llvmpipe» σε υπολογιστή με κάρτα
#: γραφικών) και διεργασία ελέγχου που «σκάει» μετά τον έλεγχο OpenGL.
FAKE_RENDERER_ENV = "SCH_INTERCOM_TEST_GL_RENDERER"
CRASH_ENV = "SCH_INTERCOM_TEST_GL_CRASH"
#: Ονόματα renderer του OpenGL λογισμικού (πεζά).
SOFTWARE_RENDERERS = ("llvmpipe", "softpipe", "swrast", "software rasterizer", "lavapipe",
                      "microsoft basic render", "gdi generic", "swiftshader")

EXIT_OK = 0
EXIT_NO_QT = 3


def is_software(info: dict | None) -> bool:
    """OpenGL λογισμικού (χωρίς κάρτα γραφικών)."""
    if not info:
        return False
    name = f"{info.get('renderer', '')} {info.get('vendor', '')}".lower()
    return any(item in name for item in SOFTWARE_RENDERERS)


def software_allowed() -> bool:
    return os.environ.get(SOFTWARE_OK_ENV) == "1"


def profile_from(result: dict, *, limit: float, now: _dt.datetime | None = None) -> dict:
    """Προφίλ ``graphics`` από την απάντηση της διεργασίας ελέγχου."""
    when = (now or _dt.datetime.now()).isoformat(timespec="minutes")
    kind = result.get("result")
    profile = {"result": st.GRAPHICS_NO_GL, "date": when,
               "renderer": str(result.get("renderer") or ""),
               "vendor": str(result.get("vendor") or ""), "percent": None,
               "software": bool(result.get("software"))}
    percent = result.get("percent")
    if kind == "measured" and (isinstance(percent, bool)
                               or not isinstance(percent, (int, float))
                               or not 0 <= percent <= 1000):
        kind = st.GRAPHICS_CRASH        # «μέτρησε» χωρίς έγκυρο ποσοστό: όχι «ok 0%»
    if kind == "measured":
        percent = float(percent)
        profile["percent"] = round(percent, 1)
        profile["result"] = st.GRAPHICS_CPU if percent > limit else st.GRAPHICS_OK
    elif kind in (st.GRAPHICS_TIMEOUT, st.GRAPHICS_CRASH):
        profile["result"] = kind
    return st.clean_graphics(profile)


def result_text(profile: dict | None, *, limit: float) -> str:
    """Η δεύτερη γραμμή της κάρτας «Έλεγχος γραφικών» του διαλόγου (mockup 5-grafika)."""
    if not profile:
        return "Δεν έχει γίνει ακόμη έλεγχος."
    result = profile["result"]
    suggestion = st.ANIMATION_LABELS[st.graphics_suggestion(profile)]
    card = f"Κάρτα γραφικών {profile['renderer']}" if profile["renderer"] else "Κάρτα γραφικών"
    percent = profile.get("percent")
    if result == st.GRAPHICS_OK:
        return f"{card} · «Φάσμα» {percent:.0f}% CPU. Προτείνεται «{suggestion}»."
    if result == st.GRAPHICS_CPU:
        return (f"{card} · «Φάσμα» {percent:.0f}% CPU (όριο {limit:.0f}%). "
                f"Προτείνεται «{suggestion}».")
    if result == st.GRAPHICS_TIMEOUT:
        return f"Ο έλεγχος δεν τελείωσε σε {TIMEOUT:.0f} s. Προτείνεται «{suggestion}»."
    if result == st.GRAPHICS_CRASH:
        return (f"{st.NO_GL_TEXT}: ο οδηγός γραφικών σταμάτησε κατά τον έλεγχο. "
                f"Προτείνεται «{suggestion}».")
    if result == st.GRAPHICS_RUNTIME:
        return (f"{st.NO_GL_TEXT}: σφάλμα OpenGL σε ανακοίνωση. Ισχύει μέχρι τον επόμενο "
                "έλεγχο.")
    if profile.get("software"):
        name = profile["renderer"] or "λογισμικό"
        return (f"{st.NO_GL_TEXT}: υπάρχει μόνο OpenGL λογισμικού ({name}). "
                f"Προτείνεται «{suggestion}».")
    return f"{st.NO_GL_TEXT}. Προτείνεται «{suggestion}»."


def stopped_text(profile: dict | None) -> str:
    """Ο επανέλεγχος διακόπηκε από ανακοίνωση (mockup d6)."""
    text = "Ο επανέλεγχος διακόπηκε επειδή ξεκίνησε ανακοίνωση."
    if not profile:
        return text + " Θα γίνει ξανά στην επόμενη εκκίνηση."
    if profile.get("percent") is not None:
        return text + f" Ισχύει ο προηγούμενος έλεγχος: «Φάσμα» {profile['percent']:.0f}% CPU."
    return text + " Ισχύει ο προηγούμενος έλεγχος."


def date_text(profile: dict | None) -> str:
    """« · 15/12/2026 22:31» για τον τίτλο της κάρτας."""
    if not profile or not profile.get("date"):
        return ""
    try:
        when = _dt.datetime.fromisoformat(profile["date"])
    except ValueError:
        return ""
    return f" · {when.day}/{when.month}/{when.year} {when:%H:%M}"


# --- Ο Client: διεργασία ελέγχου με όριο χρόνου -----------------------------------------------
class GraphicsCheck:
    """Τρέχει τον έλεγχο σε ξεχωριστή διεργασία και ενημερώνει την ``AnimationChoice``.

    ``start()`` (από οποιοδήποτε thread) → ``choice.set_check("running")``· στο τέλος
    ``choice.set_graphics(profile)``. ``cancel()`` (ανακοίνωση/σενάριο): η διεργασία
    σταματά, το προφίλ μένει όπως ήταν και ``choice.check = "stopped"``.
    """

    def __init__(self, choice, *, scale: Callable[[], float] = lambda: 1.0,
                 limit: float | None = None, seconds: float = SECONDS,
                 timeout: float = TIMEOUT, command: list[str] | None = None,
                 extra_env: dict | None = None, busy: Callable[[], bool] = lambda: False):
        from client import popup as pp
        self.choice = choice
        self.scale = scale
        self.limit = pp.CPU_LIMIT if limit is None else limit
        self.seconds = seconds
        self.timeout = timeout
        #: Για δοκιμές: άλλη εντολή (π.χ. διεργασία που «σκάει» ή κολλά).
        self.command = command
        self.extra_env = extra_env or {}
        #: Ανακοίνωση ή σενάριο σε εξέλιξη: ο έλεγχος σταματά αμέσως (και δεν ξεκινά).
        self.busy = busy
        self.last: dict | None = None
        self._process: subprocess.Popen | None = None
        self._cancelled = False
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def start(self, reason: str = "manual", *, delay: float = 0.0) -> bool:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._cancelled = False
            self._thread = threading.Thread(target=self._run, args=(reason, delay),
                                            name="graphics-check", daemon=True)
            thread = self._thread
        self.choice.set_check(st.CHECK_RUNNING)
        thread.start()
        return True

    def cancel(self) -> bool:
        """Σταματά τον έλεγχο που τρέχει (True αν έτρεχε)."""
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                return False
            self._cancelled = True
            process = self._process
        if process is not None:
            _kill(process)
        return True

    def wait(self, timeout: float | None = None) -> None:
        thread = self._thread
        if thread is not None:
            thread.join(timeout)

    def _args(self, out: Path) -> list[str]:
        if self.command is not None:
            return [*self.command, "--out", str(out)]
        return [sys.executable, "-m", "client.graphics_check", "--out", str(out),
                "--scale", f"{self.scale():.4f}", "--seconds", f"{self.seconds:g}"]

    def _should_stop(self) -> bool:
        if self._cancelled:
            return True
        try:
            return bool(self.busy())
        except Exception:  # noqa: BLE001
            return False

    def _run(self, reason: str, delay: float) -> None:
        deadline = time.monotonic() + delay
        while time.monotonic() < deadline:
            if self._should_stop():
                return self._stopped(reason)
            time.sleep(0.1)
        if self._should_stop():
            return self._stopped(reason)
        folder = Path(tempfile.mkdtemp(prefix="sch-intercom-graphics-"))
        out, log = folder / "result.json", folder / "output.txt"
        started = time.monotonic()
        env = dict(os.environ, **self.extra_env)
        env.setdefault("PYTHONIOENCODING", "utf-8")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        process = None
        try:
            with open(log, "wb") as output, self._lock:
                self._process = process = subprocess.Popen(
                    self._args(out), cwd=str(Path(__file__).resolve().parents[1]), env=env,
                    stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                    creationflags=flags)
            result: dict | None = None
            while process.poll() is None:
                if self._should_stop():
                    _kill(process)
                    process.wait()
                    return self._stopped(reason)
                if time.monotonic() - started > self.timeout:
                    _kill(process)
                    process.wait()
                    result = {"result": st.GRAPHICS_TIMEOUT}
                    break
                time.sleep(0.05)
            if self._cancelled:
                return self._stopped(reason)
            if result is None:
                result = _read(out) or {"result": st.GRAPHICS_CRASH, "code": process.returncode}
            try:
                text = log.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                text = ""
            if result.get("result") == "no-qt":
                print(f"[Client] Έλεγχος γραφικών: χωρίς Qt ({text[-200:]})", flush=True)
                self.choice.set_check(None)
                return
            profile = profile_from(result, limit=self.limit)
            self.last = {"reason": reason, "seconds": round(time.monotonic() - started, 1),
                         "raw": result, "profile": profile}
            if result.get("result") == st.GRAPHICS_CRASH:
                print(f"[Client] Έλεγχος γραφικών: η διεργασία σταμάτησε "
                      f"(κωδικός {process.returncode}): {text[-300:]}", flush=True)
            print(f"[Client] Έλεγχος γραφικών ({reason}): {_log(profile, result)}", flush=True)
            self.choice.set_graphics(profile)
        except OSError as exc:
            print(f"[Client] Έλεγχος γραφικών: δεν ξεκίνησε ({exc})", flush=True)
            self.choice.set_check(None)
        finally:
            with self._lock:
                self._process = None
            for path in (out, log, folder):
                try:
                    path.unlink() if path.is_file() else path.rmdir()
                except OSError:
                    pass

    def _stopped(self, reason: str) -> None:
        self.last = {"reason": reason, "stopped": True}
        print(f"[Client] Έλεγχος γραφικών ({reason}): διακόπηκε από ανακοίνωση", flush=True)
        self.choice.set_check(st.CHECK_STOPPED)


def _kill(process: subprocess.Popen) -> None:
    try:
        process.kill()
    except OSError:
        pass


def _read(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("result") else None


def _log(profile: dict, raw: dict) -> str:
    parts = [profile["result"]]
    if profile.get("renderer"):
        parts.append(profile["renderer"])
    if profile.get("percent") is not None:
        parts.append(f"«Φάσμα» {profile['percent']:.1f}% CPU")
    if raw.get("fps"):
        parts.append(f"{raw['fps']:.1f} καρέ/s, {raw.get('size', '?')} px")
    return " · ".join(parts)


# --- Η διεργασία ελέγχου (Qt) -----------------------------------------------------------------
def sample_voice(seconds: float) -> bytes:
    """Συνθετική «ομιλία» 16 kHz int16 (συλλαβές ~4/s, φωνήεντα, παύσεις)· σταθερή."""
    import numpy as np
    from client import popup as pp
    rate = pp.RATE
    rng = np.random.default_rng(7)
    n = int(seconds * rate)
    t = np.arange(n) / rate
    f0 = 165 + 25 * np.sin(2 * np.pi * .7 * t)
    phase = np.cumsum(2 * np.pi * f0 / rate)
    voice = sum((1 / k) * np.sin(k * phase) for k in range(1, 20))
    envelope = np.zeros(n)
    position = int(.2 * rate)
    while position < n:
        length = int(rng.uniform(.12, .3) * rate)
        end = min(n, position + length)
        envelope[position:end] = np.sin(np.linspace(0, np.pi, end - position)) * \
            rng.uniform(.5, 1.0)
        position = end + int(rng.uniform(.03, .12 if rng.random() > .15 else .5) * rate)
    signal = voice * envelope
    signal = signal / max(1e-6, np.abs(signal).max()) * .7
    return (signal * 32767).astype(np.int16).tobytes()


def _stage_size(scale: float) -> tuple[int, float, float]:
    """(πλευρά λογικά px, κλίμακα animation, dpr) όπως στο παράθυρο ανακοίνωσης."""
    from PySide6.QtGui import QGuiApplication
    from client import popup as pp
    screen = QGuiApplication.primaryScreen()
    width = screen.availableGeometry().width() if screen is not None else 0
    dpr = screen.devicePixelRatio() if screen is not None else 1.0
    ascale = pp.fit_scale(scale, width) * pp.ANIM_ZOOM
    half = max(1, int((pp.RADIUS + pp.WAVE_HEIGHT + 6) * ascale + 0.5))
    return 2 * half, ascale, dpr


class _Feed:
    """Δίνει το δείγμα ήχου στα Taps με τον ρυθμό του πραγματικού ήχου."""

    def __init__(self, taps, seconds: float):
        from client import popup as pp
        self.taps = taps
        self.data = sample_voice(seconds + WARMUP + 2)
        self.rate = pp.RATE
        self.start = time.monotonic()
        self.sent = 0

    def tick(self) -> None:
        due = int((time.monotonic() - self.start) * self.rate) * 2
        due = min(due, len(self.data))
        if due > self.sent:
            self.taps.voice.write(self.data[self.sent:due])
            self.sent = due


def run_hidden(scale: float, seconds: float) -> dict:
    """Ο κρυφός έλεγχος (ίδια διεργασία)· επιστρέφει την απάντηση για τον Client."""
    from PySide6.QtCore import QSize, Qt, QTimer
    from PySide6.QtGui import QOffscreenSurface, QOpenGLContext
    from PySide6.QtOpenGL import QOpenGLFramebufferObject
    from client import popup as pp
    from client.qt_spectrum_gl import SpectrumRenderer, gl_info

    info = gl_info()
    if info is None:
        return {"result": st.GRAPHICS_NO_GL}
    if os.environ.get(FAKE_RENDERER_ENV):
        info = dict(info, renderer=os.environ[FAKE_RENDERER_ENV])
    if os.environ.get(CRASH_ENV) == "1":
        os.abort()                          # σαν οδηγός γραφικών που «σκάει»
    base = {"renderer": info["renderer"], "vendor": info["vendor"], "version": info["version"]}
    if is_software(info) and not software_allowed():
        return {"result": st.GRAPHICS_NO_GL, "software": True, **base}
    context = QOpenGLContext()
    if not context.create():
        return {"result": st.GRAPHICS_NO_GL, **base, "error": "context"}
    surface = QOffscreenSurface()
    surface.setFormat(context.format())
    surface.create()
    if not surface.isValid() or not context.makeCurrent(surface):
        return {"result": st.GRAPHICS_NO_GL, **base, "error": "surface"}
    side, ascale, dpr = _stage_size(scale)
    physical = max(1, round(side * dpr))
    fbo = QOpenGLFramebufferObject(QSize(physical, physical))
    if not fbo.isValid() or not fbo.bind():
        return {"result": st.GRAPHICS_NO_GL, **base, "error": "framebuffer"}
    renderer = SpectrumRenderer(ascale)
    error = renderer.init()
    if error:
        return {"result": st.GRAPHICS_NO_GL, **base, "error": error.strip()[:300]}
    functions = context.functions()
    taps = pp.Taps()
    spectrum, idle = pp.Spectrum(), pp.IdleBumps()
    feed = _Feed(taps, seconds)
    meter = pp.CpuMeter()
    state = {"frames": 0, "measured": 0, "started": time.monotonic()}

    def frame() -> None:
        feed.tick()
        now = time.monotonic()
        levels = spectrum.update(taps.latest(pp.WINDOW))
        renderer.set_shape(pp.ribbon(levels), idle.update(now - state["started"]))
        functions.glViewport(0, 0, physical, physical)
        renderer.paint(context, side, side, dpr)
        functions.glFlush()
        state["frames"] += 1
        if meter.running:
            state["measured"] += 1

    from PySide6.QtCore import QEventLoop
    loop = QEventLoop()
    timer = QTimer()
    timer.setTimerType(Qt.TimerType.PreciseTimer)
    timer.setInterval(1000 // pp.FPS)
    timer.timeout.connect(frame)
    QTimer.singleShot(int(WARMUP * 1000), meter.start)
    result: dict = {}

    def finish() -> None:
        functions.glFinish()
        measured = meter.stop()
        timer.stop()
        result.update(measured=measured)
        loop.quit()

    QTimer.singleShot(int((WARMUP + seconds) * 1000), finish)
    timer.start()
    loop.exec()
    fbo.release()
    context.doneCurrent()
    wall, percent = result.get("measured") or (seconds, None)
    return {"result": "measured", **base, "percent": None if percent is None else round(percent, 2),
            "fps": round(state["measured"] / max(wall, 0.1), 1), "frames": renderer.frames,
            "seconds": round(wall, 2), "size": f"{physical}×{physical}",
            "cpus": meter.cpus, "software": is_software(info), "mode": "hidden"}


def run_visible(scale: float, seconds: float) -> dict:
    """Μόνο για το live test: το πραγματικό παράθυρο ανακοίνωσης με το ίδιο δείγμα ήχου,
    για σύγκριση με τον κρυφό έλεγχο (ίδια μέτρηση CPU)."""
    from PySide6.QtCore import QEventLoop, QTimer
    from client import popup as pp
    from client.qt_popup import AnnouncementPopup

    taps, presence = pp.Taps(), pp.Presence()
    choice = pp.AnimationChoice({"animation_manual": pp.SPECTRUM})
    popup = AnnouncementPopup(taps, choice, presence, scale=scale)
    presence.set_active(True)
    feed = _Feed(taps, seconds)
    feeder = QTimer()
    feeder.setInterval(20)
    feeder.timeout.connect(feed.tick)
    feeder.start()
    popup.begin()
    if popup.mode != pp.SPECTRUM:
        popup.hide()
        return {"result": st.GRAPHICS_NO_GL, "mode": "visible"}
    meter = pp.CpuMeter()
    loop = QEventLoop()
    result: dict = {}
    start_frames: list[int] = []

    def begin_measure() -> None:
        start_frames.append(popup.stage.frames if popup.stage is not None else 0)
        meter.start()

    def finish() -> None:
        result["measured"] = meter.stop()
        result["frames"] = (popup.stage.frames if popup.stage is not None else 0) - \
            (start_frames[0] if start_frames else 0)
        feeder.stop()
        popup.timer.stop()
        popup.hide()
        loop.quit()

    QTimer.singleShot(int(WARMUP * 1000), begin_measure)
    QTimer.singleShot(int((WARMUP + seconds) * 1000), finish)
    loop.exec()
    wall, percent = result.get("measured") or (seconds, None)
    stage = popup.stage
    return {"result": "measured", "percent": None if percent is None else round(percent, 2), "mode": "visible",
            "fps": round(result.get("frames", 0) / max(wall, 0.1), 1),
            "seconds": round(wall, 2), "cpus": meter.cpus,
            "size": f"{stage.width()}×{stage.height()}" if stage is not None else "?"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Έλεγχος γραφικών του Client (#125)")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scale", type=float, default=1.0,
                        help="κλίμακα του Client (όπως το παράθυρο ανακοίνωσης)")
    parser.add_argument("--seconds", type=float, default=SECONDS)
    parser.add_argument("--visible", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        if args.visible:
            from PySide6.QtWidgets import QApplication
            app = QApplication.instance() or QApplication(["sch-intercom-graphics-check"])
            from client.qt_client import setup_application
            setup_application()
        else:
            from PySide6.QtGui import QGuiApplication
            app = QGuiApplication.instance() or \
                QGuiApplication(["sch-intercom-graphics-check"])
    except ImportError as exc:
        args.out.write_text(json.dumps({"result": "no-qt", "error": str(exc)}), encoding="utf-8")
        return EXIT_NO_QT
    _keep = app  # noqa: F841 — η εφαρμογή Qt ζει όσο ο έλεγχος
    result = (run_visible if args.visible else run_hidden)(args.scale, args.seconds)
    args.out.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False), flush=True)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
