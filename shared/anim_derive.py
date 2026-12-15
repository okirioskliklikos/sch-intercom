"""Μικρότερο αντίγραφο κινούμενης εικόνας (GIF/WebM), χωρίς Qt (docs/scenarios.md §3.5).

Απόφαση 15/12/2026: ο Client κρατά το αρχείο της σκηνής (source) και, όπου η μεγαλύτερη
περιοχή του στην οθόνη του είναι αισθητά μικρότερη, **ένα** αντίγραφο:

- ίδια μορφή (WebM → WebM VP9, GIF → GIF), ίδιοι χρόνοι καρέ, ίδιος αριθμός καρέ,
  διαφάνεια όπου υπάρχει·
- ποτέ μεγαλύτερο σε bytes από το source (τότε ``derive`` επιστρέφει ``None``)·
- ακυρώνεται αμέσως με ``cancel()`` (π.χ. ξεκίνησε ανακοίνωση) χωρίς να μείνει μισό αρχείο.

Το GIF κβαντίζεται με το FFmpeg σε δύο περάσματα (``palettegen`` και ``paletteuse``), ώστε να
μη χρειάζονται όλα τα καρέ στη μνήμη. Το WebM κωδικοποιείται με ``libvpx-vp9`` (``yuva420p``
όταν το source έχει διαφάνεια).
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import os
from pathlib import Path
from typing import Callable

from shared.anim_decode import AnimError, Cancelled, fit_size, iter_frames, scan

#: Αντίγραφο μόνο αν έχει τουλάχιστον τόσο λιγότερα pixel (απόφαση 15/12: 25 %).
MIN_SAVING = 0.25
WEBM_OPTIONS = {"auto-alt-ref": "0", "crf": "30", "b": "0", "deadline": "good",
                "cpu-used": "4", "row-mt": "1", "lag-in-frames": "0"}
_MS = Fraction(1, 1000)
_CS = Fraction(1, 100)


#: Η δημιουργία σταμάτησε από ``cancel()`` (σε οποιοδήποτε στάδιο)· δεν έμεινε αρχείο.
DeriveCancelled = Cancelled


@dataclass(frozen=True)
class Derived:
    path: Path
    width: int
    height: int
    size: int           # bytes
    frames: int


def target_size(natural: tuple[int, int], box: tuple[int, int]) -> tuple[int, int] | None:
    """Μέγεθος αντιγράφου για εμφάνιση έως ``box`` (pixel)· ``None`` αν δεν αξίζει (κέρδος
    < 25 % σε pixel). Ζυγές διαστάσεις (απαίτηση yuv420 του VP9)."""
    width, height = fit_size(natural[0], natural[1], box)
    width, height = max(2, width - width % 2), max(2, height - height % 2)
    if width * height > natural[0] * natural[1] * (1 - MIN_SAVING):
        return None
    return width, height


def derive(source: Path, target: Path, size: tuple[int, int], *,
           cancel: Callable[[], bool] = lambda: False) -> Derived | None:
    """Γράφει το αντίγραφο στο ``target``. ``None`` = βγήκε μεγαλύτερο σε bytes (δεν μένει).
    ``AnimError`` αν αποτύχει, ``DeriveCancelled`` αν ακυρωθεί."""
    source, target = Path(source), Path(target)
    info = scan(source, cancel)             # διαφάνεια σε όλα τα καρέ, όχι μόνο στο πρώτο
    partial = target.with_name(target.name + ".part")
    try:
        if info.fmt == "gif":
            _gif(source, partial, size, cancel)
        else:
            _webm(source, partial, size, cancel, alpha=info.has_alpha)
        made = scan(partial, cancel)
        if made.frames != info.frames:
            raise AnimError(f"Το αντίγραφο έχει {made.frames} καρέ αντί για {info.frames}.")
        if info.has_alpha and not made.has_alpha:
            raise AnimError("Το αντίγραφο έχασε τη διαφάνεια.")
        bytes_ = partial.stat().st_size
        if bytes_ >= source.stat().st_size:
            partial.unlink()
            return None
        _check(cancel)                      # τελευταίος έλεγχος πριν κρατηθεί
        os.replace(partial, target)
        return Derived(target, made.width, made.height, bytes_, made.frames or 0)
    except BaseException:
        try:
            partial.unlink()
        except OSError:
            pass
        raise


def _check(cancel: Callable[[], bool]) -> None:
    if cancel():
        raise DeriveCancelled()


def _webm(source: Path, target: Path, size, cancel, *, alpha: bool) -> None:
    import av  # noqa: PLC0415
    try:
        with av.open(str(target), "w", format="webm") as out:
            stream = out.add_stream("libvpx-vp9", rate=1000)
            ctx = stream.codec_context
            ctx.width, ctx.height = size
            ctx.pix_fmt = "yuva420p" if alpha else "yuv420p"
            ctx.time_base = _MS
            ctx.options = dict(WEBM_OPTIONS)
            clock = 0.0
            durations: dict[int, int] = {}      # pts → ms (κρατά και τη διάρκεια του τελευταίου)
            for item in iter_frames(source, size):
                _check(cancel)
                frame = av.VideoFrame.from_ndarray(item.rgba, format="rgba")
                frame.pts = round(clock * 1000)
                frame.time_base = _MS
                clock += item.duration
                durations[frame.pts] = round(clock * 1000) - frame.pts
                for packet in stream.encode(frame):
                    packet.duration = durations.get(packet.pts, packet.duration)
                    out.mux(packet)
            for packet in stream.encode():
                packet.duration = durations.get(packet.pts, packet.duration)
                out.mux(packet)
    except (DeriveCancelled, AnimError):
        raise
    except Exception as exc:  # noqa: BLE001 — π.χ. FFmpeg χωρίς libvpx-vp9
        raise AnimError(f"Δεν φτιάχτηκε μικρότερο WebM: {exc}") from exc


def _gif_frames(source: Path, size):
    import av  # noqa: PLC0415
    pts = 0
    for item in iter_frames(source, size):
        frame = av.VideoFrame.from_ndarray(item.rgba, format="rgba")
        frame.pts = pts
        frame.time_base = _CS
        delay = max(1, round(item.duration * 100))
        yield frame, delay
        pts += delay


def _pull(sink, into: list) -> None:
    import av  # noqa: PLC0415
    while True:
        try:
            into.append(sink.pull())
        except (av.error.BlockingIOError, av.error.EOFError):
            return


def _gif(source: Path, target: Path, size, cancel) -> None:
    import av  # noqa: PLC0415
    try:
        # 1ο πέρασμα: παλέτα 256 χρωμάτων (με θέση για διαφάνεια) από όλα τα καρέ.
        graph = av.filter.Graph()
        src = graph.add_buffer(width=size[0], height=size[1], format="rgba", time_base=_CS)
        gen = graph.add("palettegen", "reserve_transparent=1:stats_mode=full")
        sink = graph.add("buffersink")
        src.link_to(gen)
        gen.link_to(sink)
        graph.configure()
        for frame, _delay in _gif_frames(source, size):
            _check(cancel)
            src.push(frame)
        src.push(None)
        palette = sink.pull()
        # 2ο πέρασμα: κάθε καρέ με την παλέτα, ένα-ένα (χωρίς όλα στη μνήμη).
        graph = av.filter.Graph()
        src = graph.add_buffer(width=size[0], height=size[1], format="rgba", time_base=_CS)
        pal = graph.add_buffer(width=palette.width, height=palette.height,
                               format=palette.format.name, time_base=_CS)
        use = graph.add("paletteuse", "alpha_threshold=128:dither=bayer")
        sink = graph.add("buffersink")
        src.link_to(use, 0, 0)
        pal.link_to(use, 0, 1)
        use.link_to(sink)
        graph.configure()
        palette.pts, palette.time_base = 0, _CS
        pal.push(palette)
        pal.push(None)
        with av.open(str(target), "w", format="gif") as out:
            stream = out.add_stream("gif")
            ctx = stream.codec_context
            ctx.width, ctx.height, ctx.pix_fmt = size[0], size[1], "pal8"
            ctx.time_base = _CS
            stream.time_base = _CS
            delays: dict[int, int] = {}
            ready: list = []

            def write(frames: list) -> None:
                for item in frames:
                    item.time_base = _CS
                    for packet in stream.encode(item):
                        packet.duration = delays.get(packet.pts, 10)
                        out.mux(packet)
                frames.clear()

            for frame, delay in _gif_frames(source, size):
                _check(cancel)
                delays[frame.pts] = delay
                src.push(frame)
                _pull(sink, ready)
                write(ready)
            src.push(None)
            _pull(sink, ready)
            write(ready)
            for packet in stream.encode():
                packet.duration = delays.get(packet.pts, 10)
                out.mux(packet)
    except (DeriveCancelled, AnimError):
        raise
    except Exception as exc:  # noqa: BLE001
        raise AnimError(f"Δεν φτιάχτηκε μικρότερο GIF: {exc}") from exc


__all__ = ["MIN_SAVING", "DeriveCancelled", "Derived", "derive", "target_size"]
