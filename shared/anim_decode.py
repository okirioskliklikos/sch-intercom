"""Κοινή αποκωδικοποίηση κινούμενων εικόνων σεναρίων με FFmpeg (PyAV).

Απόφαση 15/12/2026 (PR #121, docs/scenarios.md §3.2–3.3): «Κινούμενη εικόνα» = **GIF** και
**WebM** (VP9/VP8, και με διαφάνεια). Η σχεδίαση γίνεται με QPainter· εδώ δεν υπάρχει Qt,
ώστε ο ίδιος μηχανισμός να χρησιμεύει σε Manager, Client, tests και εργαλεία.

- ``probe(path)``: μορφή, διαστάσεις, διάρκεια, διαφάνεια, αποκωδικοποιώντας **μόνο** το
  πρώτο καρέ (ποτέ ολόκληρο το αρχείο).
- ``scan(path)``: όπως ``probe``, αλλά αποκωδικοποιεί όλο το αρχείο μία φορά χωρίς να
  κρατά καρέ, για να μετρήσει τα καρέ και να βρει χαλασμένα δεδομένα (εισαγωγή στον Manager).
- ``iter_frames(path, size)``: ένα πέρασμα του αρχείου, καρέ RGBA (numpy) με τη διάρκεια
  του καθενός (μεταβλητές διάρκειες GIF/WebM), προαιρετικά σμικρυμένα.
- ``AnimPlayer``: κυλιόμενη ουρά λίγων καρέ (προεπιλογή 4) σε νήμα εκτός UI. Περιμένει
  όταν η ουρά γεμίσει, ξαναρχίζει από την αρχή σε κάθε λούπα, ακυρώνεται αμέσως με
  ``close()`` (και με γεμάτη ουρά) και επιβεβαιώνει ότι το νήμα τερμάτισε.

Το VP9/VP8 με διαφάνεια αποκωδικοποιείται **ρητά** με τον ``libvpx-vp9``/``libvpx``: ο
ενσωματωμένος decoder ``vp9`` του FFmpeg πετά το κανάλι alpha.

Μελλοντική ομαλή μετάβαση μεταξύ διαδοχικών αρχείων (δεν υλοποιείται ακόμη): κάθε
``AnimPlayer`` είναι ανεξάρτητος (δικό του νήμα, χωρίς κοινή κατάσταση), άρα δύο μπορούν να
παίζουν ταυτόχρονα, ο ένας να σβήνει και ο άλλος να εμφανίζεται. Ο επόμενος ξεκινά νωρίτερα
(``start()``) και η σκηνή ελέγχει ``ready()`` πριν από την αλλαγή, ώστε το πρώτο του καρέ να
είναι έτοιμο τη στιγμή της μετάβασης. Το ρολόι ανήκει στον καταναλωτή (``frame_at``), όχι
στο νήμα, άρα οι δύο ροές μπορούν να έχουν διαφορετική αρχή χρόνου.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import queue
import threading
from typing import Callable, Iterator

FORMATS = ("gif", "webm")
#: Codec → decoder που κρατά τη διαφάνεια (ο ``vp9`` του FFmpeg την πετά).
DECODERS = {"vp9": "libvpx-vp9", "vp8": "libvpx", "gif": "gif"}
#: Μόνο για GIF: ελάχιστη διάρκεια καρέ, και 0/0,01 s = 0,1 s, όπως στους browsers. Τα WebM
#: κρατούν πάντα τους πραγματικούς χρόνους τους (π.χ. 60 fps = 16,7 ms ανά καρέ).
MIN_FRAME_SECONDS = 0.02
GIF_DEFAULT_SECONDS = 0.1
DEFAULT_DEPTH = 4
THREAD_NAME = "anim-decode"


class AnimError(ValueError):
    """Το αρχείο δεν ανοίγει ή δεν υποστηρίζεται· το μήνυμα είναι για τον χρήστη."""


@dataclass(frozen=True)
class AnimInfo:
    fmt: str                    # gif / webm
    codec: str                  # gif / vp9 / vp8
    width: int
    height: int
    duration: float | None      # δευτερόλεπτα, από τα μεταδεδομένα (χωρίς αποκωδικοποίηση)
    frames: int | None          # μόνο αν το δηλώνει το αρχείο· αλλιώς None
    has_alpha: bool             # το πρώτο καρέ έχει pixel με alpha < 255


@dataclass
class Frame:
    rgba: object                # numpy uint8 (ύψος, πλάτος, 4), μη προπολλαπλασιασμένο
    width: int
    height: int
    duration: float             # δευτερόλεπτα
    index: int                  # θέση στο αρχείο (από 0)
    loop: int = 0               # ποια επανάληψη (από 0)
    start: float = 0.0          # αρχή στο χρονολόγιο του AnimPlayer (όλες οι λούπες)


def _av():
    try:
        import av  # noqa: PLC0415 — βαριά βιβλιοθήκη, μόνο όταν χρειάζεται
    except Exception as exc:  # noqa: BLE001 — λείπει ή δεν φορτώνονται τα DLL
        raise AnimError(f"Δεν φορτώνεται το FFmpeg (PyAV): {exc}") from exc
    return av


def fit_size(width: int, height: int, box: tuple[int, int] | None) -> tuple[int, int]:
    """Μέγεθος μέσα στο ``box`` με ίδια αναλογία· μόνο σμίκρυνση, ποτέ μεγέθυνση."""
    if not box or box[0] <= 0 or box[1] <= 0:
        return width, height
    scale = min(1.0, box[0] / width, box[1] / height)
    return max(1, round(width * scale)), max(1, round(height * scale))


class _Source:
    """Ανοιχτό αρχείο: container, stream και decoder που κρατά τη διαφάνεια."""

    def __init__(self, path: Path):
        av = _av()
        self.path = Path(path)
        try:
            self.container = av.open(str(self.path))
        except FileNotFoundError:
            raise AnimError(f"Δεν βρέθηκε το «{self.path.name}».") from None
        except Exception as exc:  # noqa: BLE001 — κατεστραμμένο/άγνωστο αρχείο
            raise AnimError(f"Το «{self.path.name}» δεν είναι έγκυρο GIF ή WebM.") from exc
        try:
            self._setup(av)
        except Exception:
            self.container.close()
            raise

    def _setup(self, av) -> None:
        names = set(self.container.format.name.split(","))
        if "gif" in names:
            self.fmt = "gif"
        elif "webm" in names or "matroska" in names:
            self.fmt = "webm"
        else:
            raise AnimError(f"Το «{self.path.name}» δεν είναι GIF ή WebM.")
        if not self.container.streams.video:
            raise AnimError(f"Το «{self.path.name}» δεν έχει εικόνα.")
        self.stream = self.container.streams.video[0]
        self.codec = self.stream.codec_context.name
        decoder = DECODERS.get(self.codec)
        if decoder is None or (self.fmt == "gif") != (self.codec == "gif"):
            raise AnimError(f"Το «{self.path.name}» χρησιμοποιεί {self.codec}· "
                            "το WebM πρέπει να είναι VP9 ή VP8.")
        try:
            self.decoder = av.CodecContext.create(decoder, "r")
        except Exception as exc:  # noqa: BLE001 — build FFmpeg χωρίς libvpx
            raise AnimError(f"Το FFmpeg δεν έχει τον αποκωδικοποιητή {decoder}.") from exc
        extradata = self.stream.codec_context.extradata
        if extradata:
            self.decoder.extradata = extradata
        self.time_base = float(self.stream.time_base or 0) or 0.001
        rate = self.stream.average_rate or self.stream.guessed_rate
        self.period = float(1 / rate) if rate else GIF_DEFAULT_SECONDS
        self.width = self.stream.codec_context.width
        self.height = self.stream.codec_context.height

    def close(self) -> None:
        try:
            self.container.close()
        except Exception:  # noqa: BLE001
            pass

    def duration(self) -> float | None:
        if self.stream.duration:
            return float(self.stream.duration * self.stream.time_base)
        if self.container.duration:
            return self.container.duration / 1_000_000
        return None

    def raw_frames(self) -> Iterator[tuple[object, float | None]]:
        """(VideoFrame, χρόνος έναρξης σε s ή None) με τη σειρά του αρχείου."""
        try:
            for packet in self.container.demux(self.stream):
                for frame in self.decoder.decode(packet):
                    yield frame, (None if frame.pts is None else frame.pts * self.time_base)
        except AnimError:
            raise
        except Exception as exc:  # noqa: BLE001 — χαλασμένα δεδομένα στη μέση του αρχείου
            raise AnimError(f"Το «{self.path.name}» είναι κατεστραμμένο: {exc}") from exc

    def own_duration(self, frame) -> float | None:
        value = getattr(frame, "duration", None)
        if value:
            return value * self.time_base
        return None

    def clean(self, seconds: float | None) -> float:
        if self.fmt != "gif":
            return seconds if seconds is not None and seconds > 0 else self.period
        if seconds is None or seconds <= 0.011:
            return GIF_DEFAULT_SECONDS
        return max(MIN_FRAME_SECONDS, seconds)


def _to_rgba(frame, size: tuple[int, int] | None):
    """numpy (ύψος, πλάτος, 4), **συνεχόμενο** στη μνήμη (χωρίς padding γραμμών του FFmpeg),
    ώστε να γίνεται απευθείας QImage."""
    import numpy as np  # noqa: PLC0415
    if size and (size[0] != frame.width or size[1] != frame.height):
        frame = frame.reformat(width=size[0], height=size[1], format="rgba",
                               interpolation="AREA")
        return np.ascontiguousarray(frame.to_ndarray())
    return np.ascontiguousarray(frame.to_ndarray(format="rgba"))


def probe(path: Path) -> AnimInfo:
    """Στοιχεία αρχείου· αποκωδικοποιεί μόνο το πρώτο καρέ (για τη διαφάνεια)."""
    source = _Source(Path(path))
    try:
        first = None
        for frame, _start in source.raw_frames():
            first = frame
            break
        if first is None:
            raise AnimError(f"Το «{source.path.name}» δεν έχει καρέ.")
        has_alpha = False
        if first.format.name in ("yuva420p", "bgra", "rgba", "argb", "abgr", "pal8"):
            has_alpha = bool((first.to_ndarray(format="rgba")[..., 3] < 255).any())
        return AnimInfo(source.fmt, source.codec, first.width or source.width,
                        first.height or source.height, source.duration(),
                        source.stream.frames or None, has_alpha)
    finally:
        source.close()


class Cancelled(Exception):
    """Η εργασία (``scan``, μικρότερο αντίγραφο) ακυρώθηκε από ``cancel()``."""


def _frame_has_alpha(frame) -> bool:
    """Το καρέ έχει pixel με alpha < 255 (στο yuva420p διαβάζεται κατευθείαν το επίπεδο A)."""
    name = frame.format.name
    if name == "yuva420p":
        import numpy as np  # noqa: PLC0415
        plane = frame.planes[3]
        rows = np.frombuffer(plane, np.uint8).reshape(frame.height, plane.line_size)
        return bool(rows[:, :frame.width].min() < 255)
    if name in ("bgra", "rgba", "argb", "abgr", "pal8"):
        return bool((frame.to_ndarray(format="rgba")[..., 3] < 255).any())
    return False


def scan(path: Path, cancel: Callable[[], bool] | None = None) -> AnimInfo:
    """Έλεγχος εισαγωγής: αποκωδικοποιεί **όλο** το αρχείο (χωρίς να κρατά καρέ) και
    επιστρέφει τα στοιχεία του με τον πραγματικό αριθμό καρέ. Η διαφάνεια ελέγχεται σε
    **όλα** τα καρέ (όχι μόνο στο πρώτο, όπως το ``probe``). Χαλασμένο αρχείο ή αρχείο χωρίς
    καρέ → ``AnimError``· ``cancel()`` αληθές → ``Cancelled`` (ελέγχεται σε κάθε καρέ)."""
    source = _Source(Path(path))
    try:
        first, count, total, has_alpha = None, 0, 0.0, False
        for frame, _start in source.raw_frames():
            if cancel is not None and cancel():
                raise Cancelled()
            if first is None:
                first = frame
            if not has_alpha:
                has_alpha = _frame_has_alpha(frame)
            count += 1
            total += source.clean(source.own_duration(frame))
        if first is None:
            raise AnimError(f"Το «{source.path.name}» δεν έχει καρέ.")
        duration = source.duration() or total
        return AnimInfo(source.fmt, source.codec, first.width or source.width,
                        first.height or source.height, duration, count, has_alpha)
    finally:
        source.close()


def iter_frames(path: Path, size: tuple[int, int] | None = None, *,
                skip: float = 0.0) -> Iterator[Frame]:
    """Ένα πέρασμα του αρχείου: καρέ RGBA με διάρκεια· ``size`` = ακριβές μέγεθος εξόδου.

    Η διάρκεια κάθε καρέ βγαίνει από τη διαφορά χρόνων έναρξης με το επόμενο (ένα καρέ
    αναμονή)· του τελευταίου από τα δεδομένα του καρέ ή τον μέσο ρυθμό.

    ``skip``: καρέ που τελειώνουν έως αυτόν τον χρόνο (s από την αρχή του αρχείου)
    αποκωδικοποιούνται (χρειάζονται για τα επόμενα) αλλά **δεν** μετατρέπονται σε εικόνα· δίνονται
    με ``rgba=None``, μόνο για τη διάρκειά τους.
    """
    source = _Source(Path(path))
    clock = 0.0

    def make(prev, seconds: float, index: int) -> Frame:
        nonlocal clock
        rgba = None if clock + seconds <= skip else _to_rgba(prev, size)
        clock += seconds
        return Frame(rgba, *(size or (prev.width, prev.height)), seconds, index)

    try:
        pending = None          # (VideoFrame, start)
        index = 0
        for frame, start in source.raw_frames():
            if pending is not None:
                prev, prev_start = pending
                gap = None if start is None or prev_start is None else start - prev_start
                if gap is None or gap <= 0:
                    gap = source.own_duration(prev)
                yield make(prev, source.clean(gap), index)
                index += 1
            pending = (frame, start)
        if pending is not None:
            prev, _ = pending
            yield make(prev, source.clean(source.own_duration(prev)), index)
        elif index == 0:
            raise AnimError(f"Το «{source.path.name}» δεν έχει καρέ.")
    finally:
        source.close()


_END = object()


class AnimPlayer:
    """Κυλιόμενη αποκωδικοποίηση σε νήμα: το πολύ ``depth`` έτοιμα καρέ στη μνήμη.

    ``loops`` = πόσες φορές παίζει το αρχείο (0 = συνεχώς). Ο καταναλωτής ζητά το καρέ που
    αντιστοιχεί στον χρόνο του (``frame_at``)· καρέ που άργησαν παραλείπονται ώστε η κίνηση
    να μένει συγχρονισμένη. Αν το νήμα δεν προλαβαίνει, μένει το τελευταίο καρέ
    (``underruns`` μετρά πόσες φορές).
    """

    def __init__(self, path: Path, size: tuple[int, int] | None = None, *,
                 depth: int = DEFAULT_DEPTH, loops: int = 0, start: bool = True,
                 position: float = 0.0):
        self.path = Path(path)
        #: Θέση έναρξης (s στο χρονολόγιο όλων των λουπών): τα καρέ πριν από αυτήν δεν
        #: μπαίνουν στην ουρά, και οι ολόκληρες λούπες προσπερνιούνται με υπολογισμό. Τα
        #: ``Frame.start`` μένουν στο ίδιο χρονολόγιο, άρα ``frame_at(position)`` δίνει αμέσως το
        #: σωστό καρέ (π.χ. νέος player σε μεγαλύτερη ανάλυση στη μέση της αναπαραγωγής).
        self.position = max(0.0, float(position))
        self.size = size
        self.depth = max(1, depth)
        self.loops = max(0, loops)
        self.error: AnimError | None = None
        self.underruns = 0
        self.decoded = 0
        self._queue: queue.Queue = queue.Queue(maxsize=self.depth)
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name=THREAD_NAME)
        self._current: Frame | None = None
        self._next: Frame | None = None
        self._ended = False
        self._started = False
        self._lock = threading.Lock()
        self._queued = 0                    # πραγματικά καρέ στην ουρά (χωρίς το σήμα τέλους)
        if start:
            self.start()

    # ------------------------------------------------------------ νήμα
    def start(self) -> None:
        if not self._started:
            self._started = True
            self._thread.start()

    def _put(self, item) -> bool:
        while not self._stop.is_set():
            try:
                with self._lock:
                    self._queue.put(item, timeout=0.05)
                    if item is not _END:
                        self._queued += 1
                return True
            except queue.Full:
                continue
        return False

    def _got(self, item):
        """Καταγραφή όσων βγήκαν από την ουρά· το σήμα τέλους κλείνει τον player."""
        if item is _END:
            self._ended = True
            return None
        with self._lock:
            self._queued = max(0, self._queued - 1)
        return item

    def _run(self) -> None:
        clock = 0.0
        loop = 0
        try:
            while not self._stop.is_set() and (self.loops == 0 or loop < self.loops):
                produced = 0
                begin = clock
                for frame in iter_frames(self.path, self.size,
                                         skip=max(0.0, self.position - clock)):
                    if self._stop.is_set():
                        return
                    frame.loop = loop
                    frame.start = clock
                    clock += frame.duration
                    produced += 1
                    if frame.rgba is None:          # πριν από τη θέση έναρξης
                        continue
                    self.decoded += 1
                    if not self._put(frame):
                        return
                if produced == 0:
                    break
                loop += 1
                length = clock - begin
                if self.position > clock and length > 0:
                    # Ολόκληρες λούπες πριν από τη θέση: μόνο υπολογισμός, χωρίς αποκωδικοποίηση.
                    whole = int((self.position - clock) // length)
                    if self.loops:
                        whole = min(whole, max(0, self.loops - loop - 1))
                    clock += whole * length
                    loop += whole
        except AnimError as exc:
            self.error = exc
        except Exception as exc:  # noqa: BLE001 — ποτέ σιωπηλός θάνατος του νήματος
            self.error = AnimError(f"Σφάλμα αποκωδικοποίησης «{self.path.name}»: {exc}")
        finally:
            self._put(_END)

    # ------------------------------------------------------------ καταναλωτής
    def get(self, timeout: float | None = None) -> Frame | None:
        """Επόμενο καρέ με τη σειρά· None στο τέλος, σε σφάλμα ή αν λήξει το ``timeout``."""
        if self._ended or self._stop.is_set():
            return None
        try:
            item = self._queue.get(timeout=timeout)
        except queue.Empty:
            return None
        if self._stop.is_set():                 # ξύπνησε από το close()
            self._ended = True
            return None
        return self._got(item)

    def ready(self) -> bool:
        """Υπάρχει ήδη έτοιμο **καρέ** (όχι μόνο το σήμα τέλους ή σφάλματος)."""
        if self._stop.is_set():
            return False
        return self._current is not None or self._next is not None or self._queued > 0

    @property
    def finished(self) -> bool:
        return self._ended

    def frame_at(self, elapsed: float) -> Frame | None:
        """Καρέ για τον χρόνο ``elapsed`` (s από την αρχή)· δεν μπλοκάρει ποτέ."""
        if self._current is None:
            self._current = self._take()
            if self._current is None:
                return None
        while elapsed >= self._current.start + self._current.duration:
            if self._next is None:
                self._next = self._take()
            if self._next is None:
                if not self._ended:
                    self.underruns += 1
                break
            self._current, self._next = self._next, None
        return self._current

    def _take(self) -> Frame | None:
        if self._ended or self._stop.is_set():
            return None
        try:
            item = self._queue.get_nowait()
        except queue.Empty:
            return None
        return self._got(item)

    # ------------------------------------------------------------ τερματισμός
    def close(self, timeout: float = 2.0) -> bool:
        """Ακύρωση· True αν το νήμα τερμάτισε μέσα στο ``timeout``."""
        self._stop.set()
        self._drain()                       # ξεμπλοκάρει το νήμα αν περιμένει σε γεμάτη ουρά
        if self._started:
            self._thread.join(timeout)
        self._drain()                       # ό,τι πρόλαβε να μπει: να μη μένουν καρέ στη μνήμη
        self._current = self._next = None
        try:                                # ξυπνά καταναλωτή μπλοκαρισμένο σε get() χωρίς timeout
            self._queue.put_nowait(_END)
        except queue.Full:
            pass
        return not self._thread.is_alive()

    def _drain(self) -> None:
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                with self._lock:
                    self._queued = 0
                return

    @property
    def alive(self) -> bool:
        return self._thread.is_alive()

    def __enter__(self) -> "AnimPlayer":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def _main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Αποκωδικοποίηση κινούμενων εικόνων (FFmpeg)")
    parser.add_argument("--self-test", action="store_true",
                        help="έλεγχος FFmpeg/PyAV: PASS/FAIL ανά βήμα και σύνολο")
    parser.add_argument("--probe", metavar="ΑΡΧΕΙΟ")
    args = parser.parse_args(argv)
    if args.self_test:
        from shared.anim_selftest import run
        return run()
    if args.probe:
        try:
            print(probe(Path(args.probe)))
        except AnimError as exc:
            print(f"Σφάλμα: {exc}")
            return 1
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(_main())
