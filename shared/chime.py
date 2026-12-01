"""Αναπαραγωγή ήχων έναρξης/λήξης από αρχείο MP3 (Ζωντανή ανακοίνωση Α1/Α2).

Ο ήχος παίζει σε **δική του** έξοδο στα 48 kHz, όχι μέσα στη ροή φωνής των 16 kHz, ώστε το
καμπανάκι να μη θαμπώνει. Χρησιμοποιείται από την «Ακρόαση» και τις ανακοινώσεις του Director
και από τον Client (Α2).
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
import array
import threading

RATE = 48_000
#: Απαλό σβήσιμο όταν η ανακοίνωση ακυρώνεται όσο παίζει ο ήχος έναρξης (απόφαση χρήστη Α2).
FADE_SECONDS = 0.3
_CACHE_ENTRIES = 8


class ChimeError(Exception):
    """Ο ήχος δεν παίζει (άκυρο αρχείο ή χωρίς έξοδο ήχου). Μήνυμα για τον χρήστη."""


def decode(path: Path) -> array.array:
    """Όλα τα δείγματα int16 mono στα 48 kHz.

    Από τη μνήμη: στα Windows το miniaudio δεν ανοίγει διαδρομές με ελληνικά ονόματα.
    """
    import miniaudio
    try:
        decoded = miniaudio.decode(Path(path).read_bytes(),
                                   output_format=miniaudio.SampleFormat.SIGNED16,
                                   nchannels=1, sample_rate=RATE)
    except (miniaudio.DecodeError, OSError) as exc:
        raise ChimeError(f"«{Path(path).name}» δεν παίζει: {exc}") from exc
    return array.array("h", decoded.samples)


def _sounddevice_output(device):
    def open_stream(callback):
        import sounddevice as sd
        return sd.RawOutputStream(samplerate=RATE, channels=1, dtype="int16",
                                  device=device, callback=callback)
    return open_stream


class _Stop(Exception):
    pass


class ChimePlayer:
    """Ένας ήχος τη φορά· νέο ``play`` σταματά τον προηγούμενο.

    ``output(callback)`` ανοίγει έξοδο ήχου (stream με start/stop/close/active)· στα tests
    δίνεται ψεύτικη. Το callback έχει την υπογραφή του sounddevice.
    """

    def __init__(self, *, device=None, output: Callable | None = None, tap=None):
        self._output = output or _sounddevice_output(device)
        #: Α3: ``tap.write(bytes, rate)`` με ό,τι παίζει, για το animation του Client.
        self.tap = tap
        self._lock = threading.Lock()
        self._stream = None
        self._samples: array.array | None = None
        self._position = 0
        self._fade: tuple[int, int] | None = None     # (δείγματα που απομένουν, σύνολο)
        self._cache: dict[tuple, array.array] = {}
        self.path: Path | None = None

    # --- αρχεία -------------------------------------------------------------
    def samples(self, path: Path) -> array.array:
        """Αποκωδικοποιημένο αρχείο (μικρή μνήμη ανά διαδρομή/μέγεθος/χρόνο)."""
        path = Path(path)
        try:
            stat = path.stat()
        except OSError as exc:
            raise ChimeError(f"«{path.name}» δεν παίζει: {exc.strerror or exc}") from exc
        key = (str(path), stat.st_size, stat.st_mtime_ns)
        cached = self._cache.get(key)
        if cached is None:
            cached = decode(path)
            if len(self._cache) >= _CACHE_ENTRIES:
                self._cache.pop(next(iter(self._cache)))
            self._cache[key] = cached
        return cached

    def duration(self, path: Path) -> float:
        return len(self.samples(path)) / RATE

    # --- αναπαραγωγή --------------------------------------------------------
    def play(self, path: Path) -> float:
        """Ξεκινά τον ήχο και επιστρέφει τη διάρκειά του σε δευτερόλεπτα."""
        self.stop()
        samples = self.samples(path)

        def callback(outdata, frames, _time, _status):
            with self._lock:
                if self._samples is not samples:
                    chunk = array.array("h")
                else:
                    chunk = samples[self._position:self._position + frames]
                    self._position += len(chunk)
                    if self._fade is not None:
                        chunk = self._apply_fade(chunk)
            data = chunk.tobytes()
            outdata[:len(data)] = data
            if self.tap is not None and data:
                try:
                    self.tap.write(data, RATE)
                except Exception:  # noqa: BLE001 — το animation δεν σταματά ποτέ τον ήχο
                    pass
            if len(data) < len(outdata):
                outdata[len(data):] = b"\0" * (len(outdata) - len(data))
                _raise_stop()

        try:
            stream = self._output(callback)
            with self._lock:
                self._samples, self._position, self._fade = samples, 0, None
                self._stream, self.path = stream, Path(path)
            stream.start()
        except Exception as exc:  # noqa: BLE001 — χωρίς κάρτα ήχου: μήνυμα, όχι κρασάρισμα
            self.stop()
            raise ChimeError(f"Δεν βρέθηκε έξοδος ήχου: {exc}") from exc
        return len(samples) / RATE

    def _apply_fade(self, chunk: array.array) -> array.array:
        left, total = self._fade
        out = array.array("h", bytes(2 * len(chunk)))
        for i, value in enumerate(chunk):
            if left <= 0:
                break
            out[i] = int(value * left / total)
            left -= 1
        self._fade = (left, total)
        if left <= 0:
            # Τέλος σβησίματος: το υπόλοιπο αρχείο δεν παίζει.
            self._position = len(self._samples)
        return out

    def fade_out(self, seconds: float = FADE_SECONDS) -> None:
        """Απαλό σβήσιμο του ήχου που παίζει (χωρίς «κλικ»)."""
        with self._lock:
            if self._stream is None or self._samples is None:
                return
            total = max(1, int(seconds * RATE))
            remaining = len(self._samples) - self._position
            if self._fade is None or self._fade[0] > total:
                self._fade = (min(total, max(0, remaining)), total)

    @property
    def progress(self) -> float | None:
        """0..1 όσο παίζει· None όταν σταμάτησε."""
        with self._lock:
            stream, samples, position = self._stream, self._samples, self._position
        if stream is None or samples is None:
            return None
        if not stream.active:      # το τέλος έπαιξε και από την κάρτα ήχου (CallbackStop)
            self.stop()
            return None
        return min(1.0, position / max(1, len(samples)))

    @property
    def busy(self) -> bool:
        return self.progress is not None

    def stop(self) -> None:
        with self._lock:
            stream, self._stream = self._stream, None
            self._samples, self.path, self._fade = None, None, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:  # noqa: BLE001
                pass


def _raise_stop():
    try:
        import sounddevice as sd
    except ImportError:          # ψεύτικη έξοδος στα tests χωρίς PortAudio
        raise _Stop from None
    raise sd.CallbackStop
