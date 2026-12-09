"""Μίκτης ήχων σεναρίου (docs/scenarios.md §5.3): πολλά MP3 μαζί, 48 kHz mono.

- Κάθε ήχος («φωνή») αποκωδικοποιείται σταδιακά από νήμα τροφοδοσίας (όχι όλο μαζί: ένα MP3
  30 λεπτών θα ήθελε εκατοντάδες MB), με αρχή από οποιαδήποτε θέση (σύνδεση στη μέση).
- Ήχοι που παίζουν μαζί **αθροίζονται** (απόφαση χρήστη 9/12/2026), με fade 150 ms στις άκρες.
- Κοινή ένταση με ομαλή αλλαγή (χαμήλωμα όσο μιλά η Διεύθυνση) και παύση με σβήσιμο.
- ``tap.write(bytes, rate)``: ό,τι παίζει, για το Εφέ φάσματος.

Η έξοδος ανοίγει μόνο όσο υπάρχει φωνή (όπως ο ChimePlayer)· στα tests δίνεται ψεύτικη.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
import threading
import time

import numpy as np

RATE = 48_000
EDGE_FADE = 0.15
BUFFER_SECONDS = 1.0
CHUNK_FRAMES = 4096


def _sounddevice_output(device):
    def open_stream(callback):
        import sounddevice as sd
        return sd.RawOutputStream(samplerate=RATE, channels=1, dtype="int16",
                                  device=device, callback=callback, latency="high")
    return open_stream


class SpectrumTap:
    """Ό,τι παίζει ο μίκτης → 18 επίπεδα 0–1 για το «Εφέ φάσματος» (λογαριθμικές ζώνες)."""

    BANDS = 18
    WINDOW = 2048
    STALE = 0.25

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self._lock = threading.Lock()
        self._samples = np.zeros(self.WINDOW, dtype=np.float32)
        self._rate = RATE
        self._at = -1e9
        edges = np.geomspace(80, 8000, self.BANDS + 1)
        freqs = np.fft.rfftfreq(self.WINDOW, 1 / RATE)
        self._bins = [(int(np.searchsorted(freqs, lo)), max(int(np.searchsorted(freqs, lo)) + 1,
                                                            int(np.searchsorted(freqs, hi))))
                      for lo, hi in zip(edges[:-1], edges[1:])]
        self._window = np.hanning(self.WINDOW).astype(np.float32)

    def write(self, data: bytes, rate: int = RATE) -> None:
        block = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
        with self._lock:
            if len(block) >= self.WINDOW:
                self._samples = block[-self.WINDOW:].copy()
            else:
                self._samples = np.concatenate((self._samples[len(block):], block))
            self._rate = rate
            self._at = self.clock()

    def levels(self) -> list[float]:
        with self._lock:
            if self.clock() - self._at > self.STALE:
                return [0.0] * self.BANDS
            samples = self._samples.copy()
        spectrum = np.abs(np.fft.rfft(samples * self._window)) / (self.WINDOW / 4)
        out = []
        for lo, hi in self._bins:
            value = float(spectrum[lo:hi].max()) if hi > lo else 0.0
            db = 20 * np.log10(max(value, 1e-6))
            out.append(max(0.0, min(1.0, (db + 60) / 60)))
        return out


class _Voice:
    def __init__(self, key, data: bytes, offset: float, gain: float, fade_in: bool):
        import miniaudio
        self.key = key
        self.stream = miniaudio.stream_memory(
            data, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1,
            sample_rate=RATE, frames_to_read=CHUNK_FRAMES)
        # Αρχή στη μέση: τα πρώτα δείγματα αποκωδικοποιούνται και πετιούνται στο νήμα
        # τροφοδοσίας (το miniaudio δεν έχει seek σε μνήμη). Ο χρόνος που περνά ως τότε
        # προστίθεται, ώστε η φωνή να μένει συγχρονισμένη με το χρονοδιάγραμμα.
        self.skip = max(0, int(offset * RATE))
        self.created = time.monotonic()
        self.buffer = np.zeros(0, dtype=np.float32)
        self.finished_decoding = False
        self.gain = gain
        self.fade_in = int(EDGE_FADE * RATE) if fade_in else 0
        self.fade_in_done = 0
        self.fade_out: tuple[int, int] | None = None      # (υπόλοιπα, σύνολο)
        self.done = False

    def _skip(self) -> None:
        target = self.skip
        skipped = 0
        pending = np.zeros(0, dtype=np.float32)
        while skipped < target and not self.finished_decoding:
            try:
                chunk = np.frombuffer(next(self.stream), dtype=np.int16)
            except StopIteration:
                self.finished_decoding = True
                break
            except Exception:  # noqa: BLE001
                self.finished_decoding = True
                break
            skipped += len(chunk)
            if skipped >= target:
                pending = chunk[len(chunk) - (skipped - target):].astype(np.float32)
            # ο χρόνος που πέρασε από το play() μετράει κι αυτός
            target = self.skip + int((time.monotonic() - self.created) * RATE)
        self.buffer = pending
        self.skip = 0

    def feed(self) -> None:
        if self.skip:
            self._skip()
        while not self.finished_decoding and len(self.buffer) < BUFFER_SECONDS * RATE:
            try:
                chunk = next(self.stream)
            except StopIteration:
                self.finished_decoding = True
                break
            except Exception:  # noqa: BLE001 — χαλασμένο MP3: τέλος της φωνής
                self.finished_decoding = True
                break
            self.buffer = np.concatenate((self.buffer, np.frombuffer(
                chunk, dtype=np.int16).astype(np.float32)))

    def take(self, frames: int) -> np.ndarray:
        if self.skip:
            return np.zeros(0, dtype=np.float32)    # ακόμη στο «seek» (νήμα τροφοδοσίας)
        out = self.buffer[:frames]
        self.buffer = self.buffer[frames:]
        if self.fade_in and self.fade_in_done < self.fade_in and len(out):
            ramp = (np.arange(len(out)) + self.fade_in_done) / self.fade_in
            out = out * np.minimum(1.0, ramp)
            self.fade_in_done += len(out)
        if self.fade_out is not None and len(out):
            left, total = self.fade_out
            ramp = (left - np.arange(len(out))) / total
            out = out * np.clip(ramp, 0.0, 1.0)
            left -= len(out)
            self.fade_out = (left, total)
            if left <= 0:
                self.done = True
        if self.finished_decoding and not len(self.buffer):
            self.done = True
        return out


class Mixer:
    def __init__(self, *, device=None, output: Callable | None = None, tap=None,
                 feeder: bool = True):
        self._output = output or _sounddevice_output(device)
        self.tap = tap
        self._lock = threading.RLock()
        self._voices: dict = {}
        self._stream = None
        self._master = 1.0
        self._target = 1.0
        self._ramp_step = 0.0
        self._paused = False
        self._pause_fade: tuple[int, int] | None = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None
        self.error: str | None = None
        #: Σίγαση μόνο της εξόδου (το «Εφέ φάσματος» συνεχίζει από το tap)· Ζωντανή προβολή.
        self.muted = False
        if feeder:
            self._thread = threading.Thread(target=self._feed_loop, daemon=True,
                                             name="scenario-mixer")
            self._thread.start()

    # -- φωνές -------------------------------------------------------------------------
    def play(self, key, path: Path, offset: float = 0.0, *, fade_in: bool | None = None) -> None:
        """Ξεκινά (ή ξαναρχίζει) τη φωνή ``key`` από τη θέση ``offset`` δευτερολέπτων.

        Το αρχείο διαβάζεται από την Python (το miniaudio δεν ανοίγει ελληνικές διαδρομές στα
        Windows). Fade-in μόνο όταν η φωνή αρχίζει στη μέση (σύνδεση/συνέχεια μετά από παύση)·
        στην αρχή του αρχείου παίζει ακριβώς όπως είναι.
        """
        data = Path(path).read_bytes()
        voice = _Voice(key, data, offset, 1.0, offset > 0.01 if fade_in is None else fade_in)
        if not voice.skip:
            voice.feed()
        with self._lock:
            old = self._voices.pop(key, None)
            if old is not None:
                old.fade_out = (int(EDGE_FADE * RATE), int(EDGE_FADE * RATE))
                self._voices[(key, "old", id(old))] = old
            self._voices[key] = voice
            self._ensure_stream()
        self._wake.set()

    def stop(self, key, fade: float = EDGE_FADE) -> None:
        with self._lock:
            voice = self._voices.get(key)
            if voice is not None:
                total = max(1, int(fade * RATE))
                voice.fade_out = (total, total)

    def stop_all(self, fade: float = EDGE_FADE) -> None:
        with self._lock:
            for key in list(self._voices):
                self.stop(key, fade)

    def clear(self) -> None:
        """Σταματά αμέσως όλους τους ήχους και κλείνει την έξοδο."""
        with self._lock:
            self._voices.clear()
            self._paused = False
            self._pause_fade = None
        self._close_stream()

    @property
    def busy(self) -> bool:
        with self._lock:
            return bool(self._voices)

    def playing(self) -> list:
        with self._lock:
            return [key for key in self._voices if not isinstance(key, tuple)
                    or len(key) != 3 or key[1] != "old"]

    # -- ένταση και παύση -----------------------------------------------------------------
    def set_gain(self, gain: float, ramp: float = 0.3) -> None:
        with self._lock:
            self._target = max(0.0, min(1.0, gain))
            frames = max(1, int(ramp * RATE))
            self._ramp_step = (self._target - self._master) / frames

    @property
    def gain(self) -> float:
        return self._target

    def pause(self, fade: float = EDGE_FADE) -> None:
        with self._lock:
            if not self._paused:
                total = max(1, int(fade * RATE))
                self._pause_fade = (total, total)
                self._paused = True

    def resume(self) -> None:
        with self._lock:
            self._paused = False
            self._pause_fade = None

    # -- έξοδος -----------------------------------------------------------------------
    def _ensure_stream(self) -> None:
        if self._stream is not None:
            return
        try:
            self._stream = self._output(self._callback)
            self._stream.start()
            self.error = None
        except Exception as exc:  # noqa: BLE001 — χωρίς κάρτα ήχου: μήνυμα, όχι κρασάρισμα
            self._stream = None
            self.error = f"Δεν βρέθηκε έξοδος ήχου: {exc}"

    def _close_stream(self) -> None:
        with self._lock:
            stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:  # noqa: BLE001
                pass

    def mix(self, frames: int) -> bytes:
        """Τα επόμενα ``frames`` δείγματα (καλείται από το callback της κάρτας ή από tests)."""
        out = np.zeros(frames, dtype=np.float32)
        with self._lock:
            if self._paused and self._pause_fade is None:
                return bytes(2 * frames)
            for key, voice in list(self._voices.items()):
                chunk = voice.take(frames)
                if len(chunk):
                    out[:len(chunk)] += chunk * voice.gain
                if voice.done:
                    del self._voices[key]
            if self._ramp_step:
                ramp = self._master + self._ramp_step * np.arange(1, frames + 1)
                if self._ramp_step > 0:
                    ramp = np.minimum(ramp, self._target)
                else:
                    ramp = np.maximum(ramp, self._target)
                out *= ramp
                self._master = float(ramp[-1])
                if self._master == self._target:
                    self._ramp_step = 0.0
            else:
                out *= self._master
            if self._pause_fade is not None:
                left, total = self._pause_fade
                ramp = (left - np.arange(frames)) / total
                out *= np.clip(ramp, 0.0, 1.0)
                left -= frames
                self._pause_fade = None if left <= 0 else (left, total)
        self._wake.set()
        return np.clip(out, -32768, 32767).astype(np.int16).tobytes()

    def _callback(self, outdata, frames, _time, _status):
        data = self.mix(frames)
        outdata[:len(data)] = bytes(len(data)) if self.muted else data
        if self.tap is not None:
            try:
                self.tap.write(data, RATE)
            except Exception:  # noqa: BLE001 — το animation δεν σταματά ποτέ τον ήχο
                pass

    def _feed_loop(self) -> None:
        idle_since = None
        while not self._stop.is_set():
            self._wake.wait(0.05)
            self._wake.clear()
            with self._lock:
                voices = list(self._voices.values())
            for voice in voices:
                voice.feed()
            if voices:
                idle_since = None
            elif self._stream is not None:
                # Κλείνει η έξοδος λίγο μετά τον τελευταίο ήχο (αφήνει να παίξει η ουρά).
                idle_since = idle_since or time.monotonic()
                if time.monotonic() - idle_since > 1.0:
                    with self._lock:
                        empty = not self._voices
                    if empty:
                        self._close_stream()
                        idle_since = None

    def close(self) -> None:
        self._stop.set()
        self._wake.set()
        self.clear()
        if self._thread is not None:
            self._thread.join(timeout=1)
