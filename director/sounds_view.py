"""Λογική (χωρίς Qt) για Ρυθμίσεις → «Ήχοι» (Ζωντανή ανακοίνωση Α1, εγκεκριμένο mockup
zontani-anakoinosi/s-default, s-custom, s-error).

Μία κάρτα «Ήχοι ανακοινώσεων» με τρεις γραμμές (έναρξη, λήξη, συναγερμός): αρχείο, διάρκεια,
σε πόσες ενεργές αίθουσες έχει φτάσει, και «Ακρόαση» / «Αλλαγή…» / «Προεπιλογή».
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import threading

from director.sounds import SoundDistributor, SoundError, SoundInfo, SoundStore
from shared.default_sounds import duration_text

TITLE = "Ήχοι ανακοινώσεων"
TEXT_PLAY = "Ακρόαση"
TEXT_STOP = "Διακοπή"
TEXT_CHANGE = "Αλλαγή…"
TEXT_DEFAULT = "Προεπιλογή"
TEXT_DEFAULT_PREFIX = "Προκαθορισμένος · "
TEXT_KEPT = "Κρατήθηκε ο προηγούμενος."
TEXT_ALL_ROOMS = "σε όλες τις ενεργές αίθουσες"
TEXT_NO_ROOMS = "καμία ενεργή αίθουσα"
TEXT_NOT_SERVING = "Τους στέλνει μόνο ο Κύριος όταν εξυπηρετεί"
TEXT_MISSING_ROOMS = "Δεν τους έχουν λάβει ακόμη: "
TEXT_CHOOSE = "Επιλογή ήχου MP3"
FILTER = "Ήχος MP3 (*.mp3)"
ICONS = {"start": "bell", "end": "bell", "alarm": "alert"}


@dataclass(frozen=True)
class SoundRow:
    role: str
    title: str
    file_text: str          # «Προκαθορισμένος · Ντιν-ντον» ή το όνομα του αρχείου
    default: bool
    duration: str           # «0:03»
    dist_text: str
    dist_tone: str          # muted | warn
    dist_tooltip: str = ""
    error: str | None = None
    path: Path | None = None


class SoundsModel:
    """Για το SoundsPanel. ``online``: (UUID, αίθουσα) των συνδεδεμένων Clients."""

    def __init__(self, store: SoundStore, distributor: SoundDistributor | None = None, *,
                 online: Callable[[], list[tuple[str, str]]] = lambda: []):
        self.store = store
        self.distributor = distributor
        self.online = online
        #: Τελευταίο σφάλμα «Αλλαγή…» ανά ρόλο (κόκκινη γραμμή μέχρι την επόμενη ενέργεια).
        self.errors: dict[str, str] = {}

    def rows(self) -> list[SoundRow]:
        coverage = None
        if self.distributor is not None and self.distributor.attached:
            coverage = self.distributor.coverage(self.online())
        rows = []
        for item in self.store.all():
            text, tone, tip = TEXT_NOT_SERVING, "muted", ""
            if coverage is not None:
                cover = coverage[item.role]
                if cover.total == 0:
                    text = TEXT_NO_ROOMS
                elif cover.ok == cover.total:
                    text = TEXT_ALL_ROOMS
                else:
                    text, tone = f"σε {cover.ok}/{cover.total} ενεργές αίθουσες", "warn"
                    tip = TEXT_MISSING_ROOMS + ", ".join(cover.missing)
            rows.append(SoundRow(
                item.role, item.title,
                TEXT_DEFAULT_PREFIX + item.name if item.default else item.name,
                item.default, duration_text(item.duration), text, tone, tip,
                self.errors.get(item.role) or item.error, item.path))
        return rows

    def change(self, role: str, path: Path) -> SoundInfo | None:
        """None αν απορρίφθηκε (το σφάλμα μένει στο ``errors``)."""
        try:
            info = self.store.set_custom(role, path)
        except SoundError as exc:
            self.errors[role] = f"{exc} {TEXT_KEPT}"
            return None
        except OSError as exc:
            self.errors[role] = f"«{Path(path).name}»: {exc.strerror or exc}. {TEXT_KEPT}"
            return None
        self.errors.pop(role, None)
        return info

    def reset(self, role: str) -> SoundInfo:
        self.errors.pop(role, None)
        return self.store.set_default(role)


class LocalPlayer:
    """«Ακρόαση» στον Director: αποκωδικοποίηση με miniaudio και έξοδος με sounddevice."""

    RATE = 48_000

    def __init__(self):
        self._lock = threading.Lock()
        self._stream = None
        self._samples = None
        self._position = 0
        self.path: Path | None = None

    def play(self, path: Path) -> None:
        import array
        import miniaudio
        import sounddevice as sd
        self.stop()
        try:
            # Από τη μνήμη: στα Windows το miniaudio δεν ανοίγει ελληνικά ονόματα αρχείων.
            decoded = miniaudio.decode(Path(path).read_bytes(),
                                       output_format=miniaudio.SampleFormat.SIGNED16,
                                       nchannels=1, sample_rate=self.RATE)
        except (miniaudio.DecodeError, OSError) as exc:
            raise SoundError(f"«{Path(path).name}» δεν παίζει: {exc}") from exc
        samples = array.array("h", decoded.samples)

        def callback(outdata, frames, _time, _status):
            with self._lock:
                chunk = samples[self._position:self._position + frames]
                self._position += len(chunk)
            data = chunk.tobytes()
            outdata[:len(data)] = data
            if len(data) < len(outdata):
                outdata[len(data):] = b"\0" * (len(outdata) - len(data))
                raise sd.CallbackStop

        try:
            stream = sd.RawOutputStream(samplerate=self.RATE, channels=1, dtype="int16",
                                        callback=callback)
            with self._lock:
                self._samples, self._position, self.path = samples, 0, Path(path)
                self._stream = stream
            stream.start()
        except Exception as exc:  # noqa: BLE001 — χωρίς κάρτα ήχου: μήνυμα, όχι κρασάρισμα
            self.stop()
            raise SoundError(f"Δεν βρέθηκε έξοδος ήχου: {exc}") from exc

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

    def stop(self) -> None:
        with self._lock:
            stream, self._stream = self._stream, None
            self._samples, self.path = None, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:  # noqa: BLE001
                pass
