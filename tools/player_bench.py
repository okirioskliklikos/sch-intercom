"""Μέτρηση player για τα σενάρια MP3/MP4 (PR 147, docs/scenario-editor.md): QtMultimedia ή PyAV.

Παίζει το ίδιο MP4 με διάφορους τρόπους, ο καθένας σε δική του διεργασία ώστε οι μετρήσεις
να μην επηρεάζουν η μία την άλλη:

A.  **Qt/FFmpeg**: ``QMediaPlayer`` + ``QVideoWidget`` + ``QAudioOutput`` (PySide6-Addons),
    προεπιλεγμένο backend· στα Windows ζητά D3D11 για αποκωδικοποίηση με την κάρτα.
A2. **Qt/FFmpeg+DXVA2** (μόνο Windows): ``QT_FFMPEG_DECODING_HW_DEVICE_TYPES=dxva2``, για
    παλιές κάρτες/drivers χωρίς D3D11 video.
A3. **Qt/Media Foundation** (μόνο Windows): ``QT_MEDIA_BACKEND=windows``.
B.  **PyAV**: αποκωδικοποίηση με το ``av``, ήχος σε ``sounddevice``, καρέ μικραίνουν στο
    μέγεθος του παραθύρου και δείχνονται σε δικό μας ``QWidget``· ο ήχος ορίζει τον ρυθμό.

Μετά το αρχικό αρχείο φτιάχνει **αντίγραφο στο μέγεθος της περιοχής προβολής** (απόφαση
21/12/2026: κάθε Client το κάνει όταν η περιοχή είναι τουλάχιστον 20% μικρότερη από το
βίντεο) με **κάθε** encoder χωριστά: h264_mf (Windows, απλό και με την κάρτα), VP8 και VP9
(libvpx, BSD) και libx264 (GPL, μόνο για σύγκριση). Το αντίγραφο έχει μόνο εικόνα· ο ήχος
παίζει από το αρχικό. Για καθένα: χρόνος, CPU, μέγεθος, και αναπαραγωγή με PyAV.
Προεπιλογή για τον player: μόνο PyAV (απόφαση 21/12/2026)· οι τρόποι Qt με ``--modes all``.
Αν δεν δουλέψει κανένας encoder, χρησιμοποιεί το έτοιμο 720p του ``--samples``.

Για κάθε τρόπο και αρχείο, με το παράθυρο μεγιστοποιημένο:

- έναρξη: χρόνος από το «παίξε» ως το πρώτο καρέ στην οθόνη (≤ 500 ms)
- καρέ: όσα εμφανίστηκαν στο πρώτο κομμάτι, ως ποσοστό των αναμενόμενων (95–105%)
- ομαλότητα: καρέ που ήρθαν πάνω από 1,5 καρέ μετά το προηγούμενο (≤ 2%) και μέγιστο κενό
  (≤ 150 ms), χωρίς το πρώτο 1 s
- μετάβαση στα 30 s: χρόνος ως το πρώτο καρέ μετά (≤ 1000 ms) και απόκλιση (≤ 100 ms)
- CPU της διεργασίας (μέσος όρος, % όλου του υπολογιστή, ≤ 25%) και μέγιστη RAM (≤ 600 MB)

Στο τέλος: σύγκριση, σύνολο PASS/FAIL και ``player-<υπολογιστής>-<ημερομηνία>.txt``/``.json``
στο ``--report-dir``. Χωρίς ``--file`` φτιάχνει (μία φορά, στο ``--samples``) δοκιμαστικό
MP4 1920×1080 30 fps H.264 + AAC, 45 s.

    python tools/player_bench.py [--file X.mp4] [--samples DIR] [--report-dir DIR]
                                 [--modes pyav|all|qt,...] [--encoders vp8,vp9,...]
                                 [--seconds 12] [--no-derive]

Οι αριθμοί CPU έχουν νόημα μόνο σε πραγματικό υπολογιστή· σε VM ή σε Linux χωρίς γραφικό
περιβάλλον η δοκιμή ελέγχει μόνο ότι όλα δουλεύουν.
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
SMALL_NAME = "player-720p30-h264-aac.mp4"
SMALL_SIZE = (1280, 720)
MODES = ("qt", "qt-dxva2", "qt-mf", "pyav")
#: Μόνο στα Windows: Media Foundation και DXVA2 δεν υπάρχουν αλλού.
WINDOWS_ONLY = ("qt-dxva2", "qt-mf")
LABELS = {"qt": "A. Qt/FFmpeg", "qt-dxva2": "A2. Qt/FFmpeg+DXVA2",
          "qt-mf": "A3. Qt/Media Foundation", "pyav": "B. PyAV"}
#: Περιβάλλον της διεργασίας ανά τρόπο (ονόματα μεταβλητών από το QtMultimedia 6.x).
MODE_ENV = {"qt": {}, "qt-dxva2": {"QT_FFMPEG_DECODING_HW_DEVICE_TYPES": "dxva2"},
            "qt-mf": {"QT_MEDIA_BACKEND": "windows"}, "pyav": {}}
#: Όρια PASS/FAIL (πρόταση· αλλάζουν μετά τις πρώτες μετρήσεις στο σχολικό PC).
LIMITS = {"start_ms": 500, "frames_pct": 95.0, "seek_ms": 1000, "seek_error_ms": 100,
          "cpu_pct": 25.0, "ram_mb": 600, "late_pct": 2.0, "max_gap_ms": 150}
#: Αντίγραφο όταν η περιοχή είναι τουλάχιστον 20% μικρότερη από το βίντεο (απόφαση 21/12/2026).
DERIVE_RATIO = 0.8
#: Encoders του αντιγράφου: (κλειδί, codec, container, pix_fmt, επιλογές). Μετριούνται όλοι
#: χωριστά. Το αντίγραφο έχει μόνο εικόνα (ο ήχος παίζει από το αρχικό), άρα η μορφή του είναι
#: εσωτερική. Ο libx264 είναι GPL: μόνο για σύγκριση, δεν μπαίνει στην εφαρμογή.
ENCODERS = (
    ("h264_mf", "h264_mf", "mp4", "nv12", {}),
    ("h264_mf-hw", "h264_mf", "mp4", "nv12", {"hw_encoding": "1"}),
    ("vp8", "libvpx", "webm", "yuv420p",
     {"deadline": "realtime", "cpu-used": "8", "lag-in-frames": "0"}),
    ("vp9", "libvpx-vp9", "webm", "yuv420p",
     {"deadline": "realtime", "cpu-used": "8", "row-mt": "1", "lag-in-frames": "0"}),
    ("libx264", "libx264", "mp4", "yuv420p", {"preset": "veryfast"}),
)
ENCODER_KEYS = tuple(e[0] for e in ENCODERS)
#: Άδειες, για την αναφορά.
ENCODER_LICENSE = {"h264_mf": "Windows", "h264_mf-hw": "Windows", "vp8": "BSD",
                   "vp9": "BSD", "libx264": "GPL, μόνο σύγκριση"}


# --- υπολογισμοί (χωρίς Qt, ελέγχονται στα tests) --------------------------------------------
def cpu_percent(cpu_seconds: float, wall_seconds: float, cores: int) -> float:
    """CPU της διεργασίας ως % όλου του υπολογιστή (100% = όλοι οι πυρήνες γεμάτοι)."""
    if wall_seconds <= 0 or cores <= 0:
        return 0.0
    return cpu_seconds / wall_seconds / cores * 100


def frames_percent(shown: int, seconds: float, fps: float) -> float:
    expected = seconds * fps
    return 0.0 if expected <= 0 else shown / expected * 100


def smoothness(times: list[float], fps: float) -> tuple[float, float]:
    """(% διαστημάτων ανάμεσα σε καρέ πάνω από 1,5 καρέ, μέγιστο κενό σε ms)."""
    if len(times) < 2 or fps <= 0:
        return 0.0, 0.0
    gaps = [b - a for a, b in zip(times, times[1:])]
    late = sum(1 for gap in gaps if gap > 1.5 / fps)
    return late / len(gaps) * 100, max(gaps) * 1000


def target_size(video: tuple[int, int], area: tuple[int, int],
                ratio: float = DERIVE_RATIO) -> tuple[int, int] | None:
    """Μέγεθος αντιγράφου (ίδια αναλογία, άρτιες διαστάσεις) ή None όταν η περιοχή δεν είναι
    τουλάχιστον 20% μικρότερη από το βίντεο."""
    scale = min(area[0] / video[0], area[1] / video[1])
    if scale > ratio:
        return None
    return max(2, int(video[0] * scale) // 2 * 2), max(2, int(video[1] * scale) // 2 * 2)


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
    late, gap = result.get("late_pct"), result.get("max_gap_ms")
    out.append(("Ομαλότητα", late is not None and gap is not None
                and late <= limits["late_pct"] and gap <= limits["max_gap_ms"],
                "δεν μετρήθηκε" if late is None or gap is None else
                f"{late:.1f}% των καρέ αργούν > 1,5 καρέ, μέγιστο κενό {gap:.0f} ms "
                f"(όρια {limits['late_pct']:.0f}% / {limits['max_gap_ms']} ms)"))
    cpu = result.get("cpu_pct")
    out.append(("CPU", cpu is not None and cpu <= limits["cpu_pct"],
                f"{cpu:.1f}% του υπολογιστή ({result.get('cpu_core_pct', 0):.0f}% ενός πυρήνα), "
                f"όριο {limits['cpu_pct']:.0f}%" if cpu is not None else "δεν μετρήθηκε"))
    ram = result.get("ram_mb")
    out.append(("Μέγιστη RAM", ram is not None and ram <= limits["ram_mb"],
                f"{ram:.0f} MB (όριο {limits['ram_mb']})" if ram is not None else "δεν μετρήθηκε"))
    return out


def compare(results: dict) -> str:
    """Μία γραμμή σύγκρισης ανά μέτρηση: ποιος τρόπος βγήκε καλύτερος (μόνο πληροφορία)."""
    valid = {mode: r for mode, r in results.items()
             if r and not r.get("error") and r.get("cpu_pct") is not None}
    if len(valid) < 2:
        return "Δεν υπάρχουν τουλάχιστον δύο μετρήσεις για σύγκριση"
    parts = []
    for key, label, unit in (("cpu_pct", "CPU", "%"), ("late_pct", "αργά καρέ", "%"),
                             ("max_gap_ms", "μέγιστο κενό", " ms"), ("ram_mb", "RAM", " MB"),
                             ("start_ms", "έναρξη", " ms"), ("seek_ms", "μετάβαση", " ms")):
        values = {m: r[key] for m, r in valid.items() if r.get(key) is not None}
        if len(values) < 2:
            continue
        text = " / ".join(f"{LABELS[m].split('.')[0]} {v:.1f}{unit}" for m, v in values.items())
        best = min(values, key=values.get)
        parts.append(f"{label}: {text} → {LABELS[best].split('.')[0]}")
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
        self.times: list[float] = []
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
            self.times.append(now)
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
        # χωρίς το πρώτο 1 s: εκεί γεμίζουν ακόμη οι ουρές
        steady = [t for t in self.times if t >= (self.t_first or now) + 1.0]
        late, gap = smoothness(steady, self.fps)
        return {
            "late_pct": late if len(steady) > 10 else None,
            "max_gap_ms": gap if len(steady) > 10 else None,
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
    result["hw_types"] = os.environ.get("QT_FFMPEG_DECODING_HW_DEVICE_TYPES", "")
    return result


class _PyAVPlayer:
    """Δύο νήματα αποκωδικοποίησης (ήχος, εικόνα) και ρολόι από τα δείγματα που έπαιξαν."""

    def __init__(self, path: Path, size: tuple[int, int], audio_path: Path | None = None):
        import av
        self.av = av
        self.path, self.size = path, size
        self.audio_path = audio_path or path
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
            with av.open(str(self.audio_path)) as container:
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


def run_pyav(path: Path, play_seconds: float, fps: float,
             audio_path: Path | None = None) -> dict:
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
    player = _PyAVPlayer(path, size, audio_path)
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


def area_size() -> tuple[int, int]:
    """Περιοχή προβολής σε φυσικά pixels: το μεγιστοποιημένο παράθυρο, όπως στις μετρήσεις."""
    from PySide6.QtWidgets import QApplication, QWidget
    app = QApplication.instance() or QApplication([])
    widget = QWidget()
    widget.showMaximized()
    end = time.monotonic() + 2
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.02)
    ratio = widget.devicePixelRatioF()
    size = (round(widget.width() * ratio), round(widget.height() * ratio))
    widget.close()
    return size


def derive_one(path: Path, out: Path, size: tuple[int, int], encoder: tuple) -> dict:
    """Αντίγραφο μόνο της εικόνας στο ``size`` με έναν encoder: χρόνος, CPU, bytes."""
    import fractions
    import av
    key, codec, fmt, pix, options = encoder
    if codec not in av.codecs_available:
        return {"error": "δεν υπάρχει σε αυτό το PyAV"}
    part = out.with_name(out.name + ".part")
    cpu0, wall0 = time.process_time(), time.perf_counter()
    try:
        with av.open(str(path)) as source, av.open(str(part), "w", format=fmt) as target:
            vin = source.streams.video[0]
            vin.codec_context.thread_type = "AUTO"
            fps = vin.average_rate or fractions.Fraction(SAMPLE_FPS)
            vout = target.add_stream(codec, rate=fps)
            cctx = vout.codec_context
            cctx.width, cctx.height, cctx.pix_fmt = size[0], size[1], pix
            cctx.time_base = 1 / fractions.Fraction(fps)
            # ~0,1 bit ανά pixel και καρέ: αρκετό για εικόνα σχολικής οθόνης
            cctx.bit_rate = int(size[0] * size[1] * float(fps) * 0.1)
            if options:
                cctx.options = dict(options)
            for frame in source.decode(vin):
                small = frame.reformat(width=size[0], height=size[1], format=pix)
                small.pts = round((frame.time or 0) * float(fps))
                small.time_base = cctx.time_base
                for packet in vout.encode(small):
                    target.mux(packet)
            for packet in vout.encode():
                target.mux(packet)
    except Exception as exc:  # noqa: BLE001
        part.unlink(missing_ok=True)
        return {"error": f"{type(exc).__name__}: {str(exc)[:120]}"}
    wall = time.perf_counter() - wall0
    part.replace(out)
    return {"seconds": wall, "bytes": out.stat().st_size, "size": list(size),
            "cpu_pct": cpu_percent(time.process_time() - cpu0, wall, os.cpu_count() or 1)}


def derive_size(path: Path) -> tuple[tuple[int, int], list[int], bool]:
    info = media_info(path)
    area = area_size()
    size = target_size((info["width"], info["height"]), area)
    forced = size is None
    if forced:                           # μεγάλη οθόνη: για τη μέτρηση, όπως σε οθόνη 1366×768
        size = target_size((info["width"], info["height"]), (1366, 728), ratio=1.0)
    return size, list(area), forced


def derive_child(path: Path, out: Path, key: str) -> int:
    try:
        size, area, forced = derive_size(path)
        encoder = next(e for e in ENCODERS if e[0] == key)
        result = derive_one(path, out, size, encoder)
        result.update(area=area, forced=forced)
    except Exception as exc:  # noqa: BLE001
        result = {"error": f"{type(exc).__name__}: {exc}"}
    print("RESULT " + json.dumps(result), flush=True)
    return 0


def child(mode: str, path: Path, play_seconds: float, fps: float,
          audio_path: Path | None = None) -> int:
    try:
        if mode.startswith("qt"):
            result = run_qt(path, play_seconds, fps)
        else:
            result = run_pyav(path, play_seconds, fps, audio_path)
    except ImportError as exc:
        result = {"error": f"λείπει βιβλιοθήκη: {exc}"
                           + (" (pip install PySide6-Addons)" if mode.startswith("qt") else "")}
    except Exception as exc:  # noqa: BLE001
        result = {"error": f"{type(exc).__name__}: {exc}"}
    print("RESULT " + json.dumps(result), flush=True)
    return 0


def run_child(mode: str, path: Path, play_seconds: float, fps: float, *,
              derive_to: Path | None = None, encoder: str = "",
              audio_path: Path | None = None) -> dict:
    command = [sys.executable, str(Path(__file__).resolve()), "--file", str(path)]
    if derive_to is not None:
        command += ["--derive-child", str(derive_to), "--encoder", encoder]
        timeout = 1800
    else:
        command += ["--child", mode, "--seconds", str(play_seconds), "--fps", str(fps)]
        if audio_path is not None:
            command += ["--audio-file", str(audio_path)]
        timeout = play_seconds + 90
    env = dict(os.environ, PYTHONIOENCODING="utf-8", **MODE_ENV.get(mode, {}))
    try:
        done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, env=env)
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
    parser.add_argument("--modes", default="pyav",
                        help="τρόποι για το αρχικό αρχείο, π.χ. qt,qt-dxva2,qt-mf,pyav ή all "
                             "(προεπιλογή: pyav, απόφαση 21/12/2026)")
    parser.add_argument("--encoders", default=",".join(ENCODER_KEYS),
                        help="encoders αντιγράφου: " + ",".join(ENCODER_KEYS))
    parser.add_argument("--seconds", type=float, default=12.0,
                        help="δευτερόλεπτα αναπαραγωγής πριν από τη μετάβαση")
    parser.add_argument("--no-derive", action="store_true",
                        help="χωρίς το αντίγραφο στο μέγεθος της περιοχής")
    parser.add_argument("--fps", type=float, default=0.0, help=argparse.SUPPRESS)
    parser.add_argument("--child", choices=MODES, help=argparse.SUPPRESS)
    parser.add_argument("--derive-child", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--encoder", default="", help=argparse.SUPPRESS)
    parser.add_argument("--audio-file", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.derive_child:
        return derive_child(args.file, args.derive_child, args.encoder)
    if args.child:
        return child(args.child, args.file, args.seconds, args.fps or SAMPLE_FPS,
                     args.audio_file)

    available = [m for m in MODES if WINDOWS or m not in WINDOWS_ONLY]
    modes = available if args.modes.strip() == "all" else \
        [m.strip() for m in args.modes.split(",") if m.strip()]
    if not modes or any(m not in MODES for m in modes):
        parser.error("--modes: all ή " + ", ".join(MODES))
    encoders = [e.strip() for e in args.encoders.split(",") if e.strip()]
    if any(e not in ENCODER_KEYS for e in encoders):
        parser.error("--encoders: " + ", ".join(ENCODER_KEYS))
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
        step("Αρχείο", ok, describe(path, media))
    except Exception as exc:  # noqa: BLE001
        step("Αρχείο", False, f"{type(exc).__name__}: {exc}")
        return finish(steps, data, args.report_dir, info)
    data["media"] = media
    if media.get("seconds", 0) < args.seconds + 8 or media.get("seconds", 0) * 1000 < SEEK_TO_MS + 4000:
        step("Διάρκεια", False, f"χρειάζεται αρχείο ≥ {max(args.seconds + 8, SEEK_TO_MS / 1000 + 4):.0f} s")
        return finish(steps, data, args.report_dir, info)

    files = [("αρχικό", path, media, modes)]
    if not args.no_derive:
        data["derive"] = {}
        made_any = False
        for key in encoders:
            print(f"\nΑντίγραφο με {key} ({ENCODER_LICENSE[key]})...", flush=True)
            ext = next(e[2] for e in ENCODERS if e[0] == key)
            small = args.report_dir / "samples" / f"copy-{key}-{path.stem}.{ext}"
            small.parent.mkdir(parents=True, exist_ok=True)
            made = run_child("derive", path, 0, 0, derive_to=small, encoder=key)
            data["derive"][key] = made
            if made.get("error"):
                # δεν είναι αποτυχία της δοκιμής: δείχνει μόνο ποιοι encoders υπάρχουν εδώ
                step(f"Αντίγραφο {key}", True, "δεν δουλεύει εδώ: " + made["error"])
                continue
            made_any = True
            note = " (μεγάλη οθόνη: μέγεθος για 1366×768)" if made["forced"] else ""
            step(f"Αντίγραφο {key}", True,
                 f"{made['size'][0]}×{made['size'][1]} για περιοχή {made['area'][0]}×"
                 f"{made['area'][1]}{note}: {made['seconds']:.0f} s για {media['seconds']:.0f} s "
                 f"βίντεο ({made['seconds'] / media['seconds']:.2f}×), CPU {made['cpu_pct']:.0f}%, "
                 f"{made['bytes'] / 1_000_000:.1f} MB ({ENCODER_LICENSE[key]})")
            files.append((f"αντίγραφο {key}", small, media_info(small), ["pyav"]))
        if not made_any:
            step("Αντίγραφο", False, "κανένας encoder δεν δούλεψε")
            fallback = args.samples / SMALL_NAME
            if fallback.is_file():
                files.append(("720p έτοιμο", fallback, media_info(fallback), ["pyav"]))

    data["results"] = {}
    copies = {}
    for label, file, info_file, file_modes in files:
        results: dict = {}
        print(f"\n=== {label}: {describe(file, info_file)} ===", flush=True)
        audio = None if file == path else path      # αντίγραφο χωρίς ήχο: ήχος από το αρχικό
        for mode in file_modes:
            print(f"\n{LABELS[mode]}: αναπαραγωγή ~{args.seconds + 6:.0f} s...", flush=True)
            result = run_child(mode, file, args.seconds, info_file.get("fps") or SAMPLE_FPS,
                               audio_path=audio)
            results[mode] = result
            for title, ok, detail in checks(result):
                step(f"{label} · {LABELS[mode]} — {title}", ok, detail)
        data["results"][label] = results
        if len(results) >= 2:
            step(f"{label} · Σύγκριση", True, compare(results))
        if "pyav" in results:
            copies[label] = results["pyav"]
    if len(copies) >= 2:
        step("Σύγκριση αρχείων (PyAV)", True, compare_files(copies))
    return finish(steps, data, args.report_dir, info)


def compare_files(results: dict) -> str:
    parts = []
    for label, r in results.items():
        if r.get("error") or r.get("cpu_pct") is None:
            parts.append(f"{label}: σφάλμα")
            continue
        parts.append(f"{label}: CPU {r['cpu_pct']:.1f}%, αργά {r.get('late_pct') or 0:.1f}%, "
                     f"κενό {r.get('max_gap_ms') or 0:.0f} ms")
    return "; ".join(parts)


def describe(path: Path, media: dict) -> str:
    return (f"{path.name}: {media.get('width')}×{media.get('height')} "
            f"{media.get('fps', 0):.0f} fps {media.get('video')}/{media.get('pix_fmt')}, "
            f"ήχος {media.get('audio') or 'από το αρχικό'}, {media.get('seconds')} s, "
            f"{media['bytes'] / 1_000_000:.1f} MB")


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
