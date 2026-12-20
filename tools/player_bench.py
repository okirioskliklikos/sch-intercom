"""Μέτρηση player για τα σενάρια MP3/MP4 (PR 147, docs/scenario-editor.md): QtMultimedia ή PyAV.

Παίζει το ίδιο MP4 με δύο τρόπους, ο καθένας σε δική του διεργασία ώστε οι μετρήσεις να μην
επηρεάζουν η μία την άλλη:

A. **QtMultimedia**: ``QMediaPlayer`` + ``QVideoWidget`` + ``QAudioOutput`` (PySide6-Addons).
   Το Qt αποκωδικοποιεί (στα Windows και με την κάρτα γραφικών, όπου γίνεται) και συγχρονίζει
   εικόνα και ήχο.
B. **PyAV**: αποκωδικοποίηση με το ``av`` που ήδη έχουμε, ήχος σε ``sounddevice`` και καρέ σε
   δικό μας ``QWidget``· ο ήχος ορίζει τον ρυθμό της εικόνας.

Για κάθε τρόπο, με το παράθυρο μεγιστοποιημένο:

- έναρξη: χρόνος από το «παίξε» ως το πρώτο καρέ στην οθόνη (≤ 500 ms)
- καρέ: όσα εμφανίστηκαν στο πρώτο κομμάτι, ως ποσοστό των αναμενόμενων (≥ 95%)
- μετάβαση στα 30 s: χρόνος ως το πρώτο καρέ μετά (≤ 1000 ms) και πόσο απέχει από τη θέση
  (≤ 100 ms)
- CPU της διεργασίας (μέσος όρος, % όλου του υπολογιστή, ≤ 25%) και μέγιστη RAM (≤ 600 MB)

Στο τέλος: σύγκριση A/B, σύνολο PASS/FAIL και ``player-<υπολογιστής>-<ημερομηνία>.txt``/
``.json`` στο ``--report-dir``. Χωρίς ``--file`` φτιάχνει (μία φορά, στο ``--samples``)
δοκιμαστικό MP4 1920×1080 30 fps H.264 + AAC, 45 s.

    python tools/player_bench.py [--file X.mp4] [--samples DIR] [--report-dir DIR]
                                 [--modes qt,pyav] [--seconds 12]

Οι αριθμοί CPU έχουν νόημα μόνο σε πραγματικό υπολογιστή με κάρτα γραφικών· σε VM ή σε
Linux χωρίς γραφικό περιβάλλον η δοκιμή ελέγχει μόνο ότι όλα δουλεύουν.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
from pathlib import Path
import platform
import queue
import subprocess
import sys
import threading
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = sys.platform == "win32"
SAMPLE_NAME = "player-1080p30-h264-aac.mp4"
SAMPLE_SECONDS = 45
SAMPLE_SIZE = (1920, 1080)
SAMPLE_FPS = 30
SEEK_TO_MS = 30_000
MODES = ("qt", "pyav")
LABELS = {"qt": "A. QtMultimedia", "pyav": "B. PyAV"}
#: Όρια PASS/FAIL (πρόταση· αλλάζουν μετά τις πρώτες μετρήσεις στο σχολικό PC).
LIMITS = {"start_ms": 500, "frames_pct": 95.0, "seek_ms": 1000, "seek_error_ms": 100,
          "cpu_pct": 25.0, "ram_mb": 600}


# --- υπολογισμοί (χωρίς Qt, ελέγχονται στα tests) --------------------------------------------
def cpu_percent(cpu_seconds: float, wall_seconds: float, cores: int) -> float:
    """CPU της διεργασίας ως % όλου του υπολογιστή (100% = όλοι οι πυρήνες γεμάτοι)."""
    if wall_seconds <= 0 or cores <= 0:
        return 0.0
    return cpu_seconds / wall_seconds / cores * 100


def frames_percent(shown: int, seconds: float, fps: float) -> float:
    expected = seconds * fps
    return 0.0 if expected <= 0 else shown / expected * 100


def checks(result: dict, limits: dict = LIMITS) -> list[tuple[str, bool, str]]:
    """(τίτλος, PASS, λεπτομέρειες) για έναν τρόπο αναπαραγωγής."""
    if result.get("error"):
        return [("Αναπαραγωγή", False, result["error"])]
    out = []
    start = result.get("start_ms")
    out.append(("Έναρξη ως το πρώτο καρέ",
                start is not None and start <= limits["start_ms"],
                "κανένα καρέ" if start is None else f"{start:.0f} ms (όριο {limits['start_ms']})"))
    pct = result.get("frames_pct", 0.0)
    # > 105%: το ρολόι τρέχει πιο γρήγορα από τον πραγματικό χρόνο (π.χ. κάρτα ήχου χωρίς ρυθμό)
    out.append(("Καρέ στην οθόνη", limits["frames_pct"] <= pct <= 105.0,
                f"{result.get('frames', 0)} καρέ = {pct:.1f}% των αναμενόμενων "
                f"(όρια {limits['frames_pct']:.0f}–105%)"))
    seek, error = result.get("seek_ms"), result.get("seek_error_ms")
    ok = seek is not None and error is not None and seek <= limits["seek_ms"] \
        and abs(error) <= limits["seek_error_ms"]
    out.append((f"Μετάβαση στα {SEEK_TO_MS // 1000} s", ok,
                "κανένα καρέ μετά τη μετάβαση" if seek is None else
                f"{seek:.0f} ms, απόκλιση {error:+.0f} ms "
                f"(όρια {limits['seek_ms']} / ±{limits['seek_error_ms']})"))
    cpu = result.get("cpu_pct")
    out.append(("CPU", cpu is not None and cpu <= limits["cpu_pct"],
                f"{cpu:.1f}% του υπολογιστή ({result.get('cpu_core_pct', 0):.0f}% ενός πυρήνα), "
                f"όριο {limits['cpu_pct']:.0f}%" if cpu is not None else "δεν μετρήθηκε"))
    ram = result.get("ram_mb")
    out.append(("Μέγιστη RAM", ram is not None and ram <= limits["ram_mb"],
                f"{ram:.0f} MB (όριο {limits['ram_mb']})" if ram is not None else "δεν μετρήθηκε"))
    return out


def compare(results: dict) -> str:
    """Μία γραμμή σύγκρισης A/B (μόνο πληροφορία)."""
    qt, pa = results.get("qt") or {}, results.get("pyav") or {}
    if qt.get("error") or pa.get("error") or "cpu_pct" not in qt or "cpu_pct" not in pa:
        return "Δεν υπάρχουν και οι δύο μετρήσεις για σύγκριση"
    parts = []
    for key, label, unit in (("cpu_pct", "CPU", "%"), ("ram_mb", "RAM", " MB"),
                             ("start_ms", "έναρξη", " ms"), ("seek_ms", "μετάβαση", " ms")):
        a, b = qt.get(key), pa.get(key)
        if a is None or b is None:
            continue
        better = "A" if a < b else ("B" if b < a else "ίδια")
        parts.append(f"{label} A {a:.1f}{unit} / B {b:.1f}{unit} → {better}")
    return "; ".join(parts)


def report_name(computer: str, when: _dt.datetime) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in computer) or "pc"
    return f"player-{safe}-{when:%Y%m%d-%H%M%S}"


# --- μνήμη διεργασίας -----------------------------------------------------------------------
def peak_ram_mb() -> float | None:
    if WINDOWS:
        import ctypes
        from ctypes import wintypes

        class _Counters(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t),
                        ("PeakPagefileUsage", ctypes.c_size_t)]
        counters = _Counters()
        counters.cb = ctypes.sizeof(_Counters)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        # Ρητοί τύποι: χωρίς αυτούς η ψευδο-λαβή (HANDLE −1) κόβεται σε int 32 bit και η
        # κλήση αποτυγχάνει στα Windows 64 bit.
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        query = kernel32.K32GetProcessMemoryInfo
        query.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Counters), wintypes.DWORD]
        query.restype = wintypes.BOOL
        if query(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            return counters.PeakWorkingSetSize / 2**20
        return None
    try:
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024  # KB στο Linux
    except (ImportError, OSError):
        return None


# --- δοκιμαστικό MP4 ------------------------------------------------------------------------
def make_sample(path: Path, *, seconds: int = SAMPLE_SECONDS, size=SAMPLE_SIZE,
                fps: int = SAMPLE_FPS, report=print) -> Path:
    """MP4 H.264 (yuv420p) + AAC με κίνηση σε όλη την εικόνα και σύντομα «μπιπ» κάθε 1 s."""
    import av
    import numpy as np
    if path.is_file():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    report(f"Δημιουργία δοκιμαστικού MP4 {size[0]}×{size[1]} {fps} fps, {seconds} s "
           "(μία φορά, ~1 λεπτό)...")
    part = path.with_suffix(".part")
    width, height = size
    rate = 48_000
    with av.open(str(part), "w", format="mp4") as out:
        video = out.add_stream("libx264", rate=fps)
        cctx = video.codec_context
        cctx.width, cctx.height, cctx.pix_fmt = width, height, "yuv420p"
        cctx.options = {"preset": "veryfast", "crf": "23", "g": str(fps * 2)}
        audio = out.add_stream("aac", rate=rate, layout="stereo")
        xs = np.linspace(0, 1, width, dtype=np.float32)[None, :]
        ys = np.linspace(0, 1, height, dtype=np.float32)[:, None]
        samples_per_frame = rate // fps
        for index in range(seconds * fps):
            t = index / fps
            red = (0.5 + 0.5 * np.sin(6.28 * (xs * 2 + t * 0.3))) * 255
            green = (0.5 + 0.5 * np.sin(6.28 * (ys * 2 - t * 0.2))) * 255
            blue = (0.5 + 0.5 * np.sin(6.28 * (xs + ys + t * 0.5))) * 255
            frame = np.empty((height, width, 3), dtype=np.uint8)
            frame[..., 0] = red.astype(np.uint8)
            frame[..., 1] = np.broadcast_to(green, (height, width)).astype(np.uint8)
            frame[..., 2] = blue.astype(np.uint8)
            box = int((t * 400) % (width - 200))           # κινούμενο τετράγωνο
            frame[height // 2 - 100:height // 2 + 100, box:box + 200] = 255
            vf = av.VideoFrame.from_ndarray(frame, format="rgb24")
            vf.pts = index
            for packet in video.encode(vf):
                out.mux(packet)
            start = index * samples_per_frame
            n = np.arange(start, start + samples_per_frame)
            beep = ((n % rate) < rate // 10).astype(np.float32)
            tone = (0.2 * np.sin(2 * np.pi * 880 * n / rate) * beep).astype(np.float32)
            af = av.AudioFrame.from_ndarray(np.stack([tone, tone]), format="fltp",
                                            layout="stereo")
            af.sample_rate, af.pts = rate, start
            for packet in audio.encode(af):
                out.mux(packet)
        for stream in (video, audio):
            for packet in stream.encode():
                out.mux(packet)
    part.replace(path)
    return path


def media_info(path: Path) -> dict:
    import av
    with av.open(str(path)) as container:
        info: dict = {"bytes": path.stat().st_size,
                      "seconds": round(float(container.duration or 0) / 1_000_000, 1)}
        if container.streams.video:
            v = container.streams.video[0]
            info.update(video=v.codec_context.name, width=v.codec_context.width,
                        height=v.codec_context.height, pix_fmt=v.codec_context.pix_fmt,
                        fps=float(v.average_rate or SAMPLE_FPS))
        if container.streams.audio:
            info["audio"] = container.streams.audio[0].codec_context.name
    return info


# --- διεργασία μέτρησης ---------------------------------------------------------------------
class Probe:
    """Κοινό χρονόμετρο και μετρητές για τους δύο τρόπους."""

    def __init__(self, play_seconds: float, fps: float):
        self.play_seconds, self.fps = play_seconds, fps
        self.t_play = None
        self.t_first = None
        self.frames = 0
        self.t_seek = None
        self.seek_ms = None
        self.seek_error_ms = None
        self.cpu0 = self.wall0 = None
        self.result: dict = {}

    def frame(self, position_ms: float | None) -> None:
        now = time.perf_counter()
        if self.t_play is None:
            return
        if self.t_first is None:
            self.t_first = now
            self.cpu0, self.wall0 = time.process_time(), now
        if self.t_seek is None:
            self.frames += 1
        elif self.seek_ms is None and position_ms is not None \
                and position_ms >= SEEK_TO_MS - 1000:       # όχι παλιό καρέ πριν από τη μετάβαση
            self.seek_ms = (now - self.t_seek) * 1000
            self.seek_error_ms = position_ms - SEEK_TO_MS

    def finish(self) -> dict:
        now = time.perf_counter()
        cores = os.cpu_count() or 1
        wall = now - (self.wall0 or now)
        cpu = time.process_time() - (self.cpu0 or time.process_time())
        frames_window = (self.t_seek or now) - (self.t_first or now)
        return {
            "start_ms": None if self.t_first is None else (self.t_first - self.t_play) * 1000,
            "frames": self.frames,
            "frames_pct": frames_percent(self.frames, frames_window, self.fps),
            "seek_ms": self.seek_ms, "seek_error_ms": self.seek_error_ms,
            "cpu_pct": None if self.t_first is None else cpu_percent(cpu, wall, cores),
            "cpu_core_pct": None if self.t_first is None else cpu_percent(cpu, wall, 1),
            "ram_mb": peak_ram_mb(),
        }


def run_qt(path: Path, play_seconds: float, fps: float) -> dict:
    from PySide6.QtCore import QTimer, QUrl
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PySide6.QtMultimediaWidgets import QVideoWidget
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    probe = Probe(play_seconds, fps)
    widget = QVideoWidget()
    widget.setWindowTitle("Μέτρηση player — A. QtMultimedia")
    widget.showMaximized()
    player = QMediaPlayer()
    audio = QAudioOutput()
    audio.setVolume(0.3)
    player.setAudioOutput(audio)
    player.setVideoOutput(widget)
    errors: list[str] = []
    player.errorOccurred.connect(lambda _e, text: errors.append(text or "σφάλμα QMediaPlayer"))

    def on_frame(frame) -> None:
        start = frame.startTime()
        probe.frame(None if start < 0 else start / 1000)

    widget.videoSink().videoFrameChanged.connect(on_frame)
    player.setSource(QUrl.fromLocalFile(str(path)))

    def start() -> None:
        probe.t_play = time.perf_counter()
        player.play()

    def seek() -> None:
        probe.t_seek = time.perf_counter()
        player.setPosition(SEEK_TO_MS)

    def done() -> None:
        probe.result = probe.finish()
        player.stop()
        app.quit()

    QTimer.singleShot(1000, start)                         # το παράθυρο έχει ανοίξει
    QTimer.singleShot(int(1000 + play_seconds * 1000), seek)
    QTimer.singleShot(int(1000 + play_seconds * 1000 + 4000), done)
    QTimer.singleShot(int(1000 + play_seconds * 1000 + 15000), app.quit)   # ασφάλεια
    app.exec()
    if errors and probe.t_first is None:
        return {"error": errors[0]}
    result = probe.result or probe.finish()
    result["backend"] = os.environ.get("QT_MEDIA_BACKEND", "ffmpeg")
    return result


class _PyAVPlayer:
    """Δύο νήματα αποκωδικοποίησης (ήχος, εικόνα) και ρολόι από τα δείγματα που έπαιξαν."""

    def __init__(self, path: Path, size: tuple[int, int]):
        import av
        self.av = av
        self.path, self.size = path, size
        self.rate = 48_000
        self.lock = threading.Lock()
        self.audio_q: queue.Queue = queue.Queue(maxsize=64)
        self.video_q: queue.Queue = queue.Queue(maxsize=8)
        self.generation = 0
        self.base_ms = 0.0
        self.played = 0                    # δείγματα που πήγαν στην κάρτα ήχου από τη βάση
        self.pending = None
        self.stream = None
        self.audio_ok = True
        self.wall0 = None
        self.stop = threading.Event()

    # ρολόι: ήχος αν υπάρχει κάρτα, αλλιώς ρολόι τοίχου
    def clock_ms(self) -> float:
        with self.lock:
            if self.audio_ok and self.stream is not None:
                latency = getattr(self.stream, "latency", 0.0) or 0.0
                return self.base_ms + max(0.0, self.played / self.rate - latency) * 1000
            if self.wall0 is None:
                return self.base_ms
            return self.base_ms + (time.perf_counter() - self.wall0) * 1000

    def start(self, at_ms: float = 0.0) -> None:
        with self.lock:
            self.generation += 1
            gen = self.generation
            self.base_ms, self.played, self.pending = at_ms, 0, None
            self.wall0 = time.perf_counter()
        for q in (self.audio_q, self.video_q):
            while not q.empty():
                try:
                    q.get_nowait()
                except queue.Empty:
                    break
        threading.Thread(target=self._decode_video, args=(gen, at_ms), daemon=True).start()
        threading.Thread(target=self._decode_audio, args=(gen, at_ms), daemon=True).start()
        if self.stream is None and self.audio_ok:
            try:
                import sounddevice as sd
                self.stream = sd.OutputStream(samplerate=self.rate, channels=2, dtype="int16",
                                              callback=self._callback, latency="low")
                self.stream.start()
            except Exception:  # noqa: BLE001 — χωρίς κάρτα ήχου: ρολόι τοίχου
                self.audio_ok = False

    def _callback(self, outdata, frames, _time, _status) -> None:
        import numpy as np
        filled = 0
        with self.lock:
            gen = self.generation
        while filled < frames:
            if self.pending is None:
                try:
                    item_gen, data = self.audio_q.get_nowait()
                except queue.Empty:
                    break
                if item_gen != gen:
                    continue
                self.pending = data
            take = min(frames - filled, len(self.pending))
            outdata[filled:filled + take] = self.pending[:take]
            self.pending = self.pending[take:] if take < len(self.pending) else None
            filled += take
        if filled < frames:
            outdata[filled:] = np.zeros((frames - filled, 2), dtype=np.int16)
        with self.lock:
            if gen == self.generation and filled:
                self.played += filled

    def _decode_audio(self, gen: int, at_ms: float) -> None:
        av = self.av
        try:
            with av.open(str(self.path)) as container:
                if not container.streams.audio:
                    return
                stream = container.streams.audio[0]
                resampler = av.AudioResampler(format="s16", layout="stereo", rate=self.rate)
                container.seek(int(at_ms * 1000), any_frame=False, backward=True)
                for frame in container.decode(stream):
                    if self.stop.is_set() or gen != self.generation:
                        return
                    if frame.time is not None and frame.time * 1000 < at_ms - 30:
                        continue
                    for out in resampler.resample(frame):
                        data = out.to_ndarray().reshape(-1, 2)
                        while not self.stop.is_set() and gen == self.generation:
                            try:
                                self.audio_q.put((gen, data), timeout=0.1)
                                break
                            except queue.Full:
                                pass
        except Exception:  # noqa: BLE001
            self.audio_ok = False

    def _decode_video(self, gen: int, at_ms: float) -> None:
        av = self.av
        width, height = self.size
        with av.open(str(self.path)) as container:
            stream = container.streams.video[0]
            stream.codec_context.thread_type = "AUTO"
            container.seek(int(at_ms * 1000), any_frame=False, backward=True)
            for frame in container.decode(stream):
                if self.stop.is_set() or gen != self.generation:
                    return
                ms = (frame.time or 0) * 1000
                if ms < at_ms - 1:                       # ακριβής μετάβαση: πετάμε τα πριν
                    continue
                plane = frame.reformat(width=width, height=height, format="rgb24").planes[0]
                rgb = (bytes(plane), plane.line_size, width, height)
                while not self.stop.is_set() and gen == self.generation:
                    try:
                        self.video_q.put((gen, ms, rgb), timeout=0.1)
                        break
                    except queue.Full:
                        pass

    def close(self) -> None:
        self.stop.set()
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:  # noqa: BLE001
                pass


def run_pyav(path: Path, play_seconds: float, fps: float) -> dict:
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QApplication, QWidget

    app = QApplication.instance() or QApplication([])
    probe = Probe(play_seconds, fps)
    info = media_info(path)

    class View(QWidget):
        def __init__(self):
            super().__init__()
            self.image = None
            self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

        def paintEvent(self, _event):  # noqa: N802
            painter = QPainter(self)
            painter.fillRect(self.rect(), Qt.GlobalColor.black)
            if self.image is not None:
                x = (self.width() - self.image.width()) // 2
                y = (self.height() - self.image.height()) // 2
                painter.drawImage(x, y, self.image)
            painter.end()

    view = View()
    view.setWindowTitle("Μέτρηση player — B. PyAV")
    view.showMaximized()
    app.processEvents()
    box = (max(1, view.width()), max(1, view.height()))
    scale = min(box[0] / info["width"], box[1] / info["height"], 1.0)
    size = (max(2, int(info["width"] * scale) // 2 * 2), max(2, int(info["height"] * scale) // 2 * 2))
    player = _PyAVPlayer(path, size)
    state = {"next": None}

    def tick() -> None:
        if probe.t_play is None:
            return
        clock = player.clock_ms()
        shown = None
        while True:
            if state["next"] is None:
                try:
                    state["next"] = player.video_q.get_nowait()
                except queue.Empty:
                    break
            gen, ms, rgb = state["next"]
            if gen != player.generation:
                state["next"] = None
                continue
            if ms > clock + 5 and probe.t_first is not None:
                break                                      # δεν ήρθε ακόμη η ώρα του
            shown = (ms, rgb)
            state["next"] = None
            if probe.t_first is None:
                break
        if shown is not None:
            ms, (data, stride, w, h) = shown
            view.data = data                               # το QImage δείχνει σε αυτά
            view.image = QImage(data, w, h, stride, QImage.Format.Format_RGB888)
            view.update()
            probe.frame(ms)

    timer = QTimer()
    timer.setTimerType(Qt.TimerType.PreciseTimer)
    timer.timeout.connect(tick)
    timer.start(4)

    def start() -> None:
        probe.t_play = time.perf_counter()
        player.start(0)

    def seek() -> None:
        probe.t_seek = time.perf_counter()
        state["next"] = None
        player.start(SEEK_TO_MS)

    def done() -> None:
        probe.result = probe.finish()
        player.close()
        app.quit()

    QTimer.singleShot(1000, start)
    QTimer.singleShot(int(1000 + play_seconds * 1000), seek)
    QTimer.singleShot(int(1000 + play_seconds * 1000 + 4000), done)
    QTimer.singleShot(int(1000 + play_seconds * 1000 + 15000), app.quit)
    app.exec()
    player.close()
    result = probe.result or probe.finish()
    result["audio_clock"] = player.audio_ok
    return result


def child(mode: str, path: Path, play_seconds: float, fps: float) -> int:
    try:
        runner = run_qt if mode == "qt" else run_pyav
        result = runner(path, play_seconds, fps)
    except ImportError as exc:
        result = {"error": f"λείπει βιβλιοθήκη: {exc}"
                           + (" (pip install PySide6-Addons)" if mode == "qt" else "")}
    except Exception as exc:  # noqa: BLE001
        result = {"error": f"{type(exc).__name__}: {exc}"}
    print("RESULT " + json.dumps(result), flush=True)
    return 0


def run_child(mode: str, path: Path, play_seconds: float, fps: float) -> dict:
    command = [sys.executable, str(Path(__file__).resolve()), "--child", mode,
               "--file", str(path), "--seconds", str(play_seconds), "--fps", str(fps)]
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    try:
        done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=play_seconds + 90, env=env)
    except subprocess.TimeoutExpired:
        return {"error": "η διεργασία δεν τελείωσε εγκαίρως"}
    for line in reversed(done.stdout.splitlines()):
        if line.startswith("RESULT "):
            return json.loads(line[7:])
    tail = (done.stderr or done.stdout).strip().splitlines()[-3:]
    return {"error": f"έξοδος {done.returncode}: " + " | ".join(tail)}


# --- κύρια ροή ------------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Μέτρηση player MP4: QtMultimedia ή PyAV")
    parser.add_argument("--file", type=Path, help="δικό σας MP4 (προεπιλογή: δοκιμαστικό)")
    parser.add_argument("--samples", type=Path, default=ROOT / "test-results" / "samples")
    parser.add_argument("--report-dir", type=Path, default=ROOT / "test-results")
    parser.add_argument("--modes", default=",".join(MODES))
    parser.add_argument("--seconds", type=float, default=12.0,
                        help="δευτερόλεπτα αναπαραγωγής πριν από τη μετάβαση")
    parser.add_argument("--fps", type=float, default=0.0, help=argparse.SUPPRESS)
    parser.add_argument("--child", choices=MODES, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.child:
        return child(args.child, args.file, args.seconds, args.fps or SAMPLE_FPS)

    modes = [m.strip() for m in args.modes.split(",") if m.strip()]
    if not modes or any(m not in MODES for m in modes):
        parser.error("--modes: qt, pyav ή qt,pyav")
    steps: list[tuple[str, bool, str]] = []
    data: dict = {"when": _dt.datetime.now().isoformat(timespec="seconds"), "limits": LIMITS}

    def step(title: str, ok: bool, detail: str) -> None:
        steps.append((title, ok, detail))
        print(f"[{len(steps):2}] {'PASS' if ok else 'FAIL'}  {title}: {detail}", flush=True)

    try:
        from tools.school_graphics_test import system_info
        info = system_info()
    except Exception:  # noqa: BLE001
        info = {"computer": platform.node(), "os": platform.platform(),
                "cores": os.cpu_count() or 1}
    data["system"] = info
    gpus = ", ".join(g.get("name", "") for g in info.get("gpus", [])) or "?"
    step("Υπολογιστής", True, f"{info.get('computer')}: {info.get('cpu', '?')}, "
         f"{info.get('cores')} πυρήνες, {info.get('ram_gb', '?')} GB, {info.get('windows') or info.get('os')}, "
         f"κάρτα γραφικών: {gpus}")

    try:
        path = args.file or make_sample(args.samples / SAMPLE_NAME)
        media = media_info(path)
        ok = media.get("video") == "h264" and media.get("pix_fmt") == "yuv420p"
        step("Αρχείο", ok, f"{path.name}: {media.get('width')}×{media.get('height')} "
             f"{media.get('fps', 0):.0f} fps {media.get('video')}/{media.get('pix_fmt')}, "
             f"ήχος {media.get('audio') or 'κανένας'}, {media.get('seconds')} s, "
             f"{media['bytes'] / 1_000_000:.1f} MB")
    except Exception as exc:  # noqa: BLE001
        step("Αρχείο", False, f"{type(exc).__name__}: {exc}")
        return finish(steps, data, args.report_dir, info)
    data["media"] = media
    if media.get("seconds", 0) < args.seconds + 8 or media.get("seconds", 0) * 1000 < SEEK_TO_MS + 4000:
        step("Διάρκεια", False, f"χρειάζεται αρχείο ≥ {max(args.seconds + 8, SEEK_TO_MS / 1000 + 4):.0f} s")
        return finish(steps, data, args.report_dir, info)

    results: dict = {}
    for mode in modes:
        print(f"\n{LABELS[mode]}: αναπαραγωγή ~{args.seconds + 6:.0f} s...", flush=True)
        result = run_child(mode, path, args.seconds, media.get("fps") or SAMPLE_FPS)
        results[mode] = result
        for title, ok, detail in checks(result):
            step(f"{LABELS[mode]} — {title}", ok, detail)
    data["results"] = results
    if len(results) == 2:
        print()
        step("Σύγκριση A/B", True, compare(results))
    return finish(steps, data, args.report_dir, info)


def finish(steps, data: dict, report_dir: Path, info: dict) -> int:
    passed = sum(1 for _t, ok, _d in steps if ok)
    total = f"ΣΥΝΟΛΟ: {passed}/{len(steps)} PASS"
    print("\n" + total, flush=True)
    data["steps"] = [{"title": t, "ok": ok, "detail": d} for t, ok, d in steps]
    try:
        report_dir.mkdir(parents=True, exist_ok=True)
        name = report_name(str(info.get("computer") or "pc"), _dt.datetime.now())
        (report_dir / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                                 encoding="utf-8")
        lines = [f"[{i:2}] {'PASS' if ok else 'FAIL'}  {t}: {d}"
                 for i, (t, ok, d) in enumerate(steps, 1)]
        (report_dir / f"{name}.txt").write_text("\n".join(lines + ["", total]) + "\n",
                                                encoding="utf-8")
        print(f"Αποτελέσματα: {report_dir / name}.txt / .json")
    except OSError as exc:
        print(f"Δεν γράφτηκε η αναφορά: {exc}")
    return 0 if passed == len(steps) else 1


if __name__ == "__main__":
    sys.exit(main())
