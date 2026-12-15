"""Αυτοέλεγχος FFmpeg/PyAV για τις κινούμενες εικόνες σεναρίων (PASS/FAIL ανά βήμα).

    python -m shared.anim_decode --self-test

Τρέχει και μέσα στο πακέτο εγκατάστασης (μελλοντικός έλεγχος build): φτιάχνει μικρά
δείγματα GIF/WebM στη μνήμη και σε προσωρινό φάκελο, χωρίς αρχεία πολυμέσων στο repo.
Τα ``make_webm`` / ``make_gif`` χρησιμοποιούνται και από τα tests.
"""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path
import tempfile
import threading
import time

TOTAL = 10


def _np():
    import numpy as np  # noqa: PLC0415
    return np


def sample_rgba(width: int, height: int, i: int):
    """Καρέ δοκιμής: πράσινο, αριστερό μισό ημιδιαφανές (128), πάνω λωρίδα διάφανη,
    και ένα συμπαγές τετράγωνο που κινείται (για να διαφέρουν τα καρέ)."""
    np = _np()
    a = np.zeros((height, width, 4), np.uint8)
    a[..., 1] = 200
    a[:, : width // 2, 3] = 128
    a[:, width // 2:, 3] = 255
    a[: max(1, height // 8), :, 3] = 0
    side = max(2, min(width, height) // 4)
    x = (i * 4) % max(1, width - side)
    a[height // 2: height // 2 + side, x: x + side, 0] = 220
    a[height // 2: height // 2 + side, x: x + side, 3] = 255
    return a


def make_webm(path: Path, width: int = 96, height: int = 64, frames: int = 10,
              fps: int = 25, *, alpha: bool = True, codec: str = "libvpx-vp9") -> Path:
    """WebM VP9 (ή VP8) με διαφάνεια, κωδικοποιημένο με το FFmpeg του πακέτου."""
    import av  # noqa: PLC0415
    with av.open(str(path), "w", format="webm") as out:
        stream = out.add_stream(codec, rate=fps)
        ctx = stream.codec_context
        ctx.width, ctx.height = width, height
        ctx.pix_fmt = "yuva420p" if alpha else "yuv420p"
        ctx.options = {"auto-alt-ref": "0", "crf": "20", "b": "0", "deadline": "realtime",
                       "cpu-used": "8"}
        for i in range(frames):
            frame = av.VideoFrame.from_ndarray(sample_rgba(width, height, i), format="rgba")
            frame.pts = i
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
    return Path(path)


def make_gif(path: Path, durations_cs: list[int], width: int = 64, height: int = 48) -> Path:
    """GIF με διαφάνεια και **μεταβλητές** διάρκειες (εκατοστά του δευτερολέπτου)."""
    import av  # noqa: PLC0415
    np = _np()
    with av.open(str(path), "w", format="gif") as out:
        stream = out.add_stream("gif")
        ctx = stream.codec_context
        ctx.width, ctx.height, ctx.pix_fmt = width, height, "pal8"
        ctx.time_base = Fraction(1, 100)
        stream.time_base = Fraction(1, 100)
        palette = np.zeros((256, 4), np.uint8)      # BGRA· θέση 0 = διάφανο
        palette[1] = (0, 0, 255, 255)
        delays: dict[int, int] = {}
        pts = 0
        for i, delay in enumerate(durations_cs):
            index = np.zeros((height, width), np.uint8)
            index[:, : min(width, 10 + i * 8)] = 1
            frame = av.VideoFrame.from_ndarray((index, palette), format="pal8")
            frame.pts = pts
            frame.time_base = Fraction(1, 100)
            delays[pts] = delay
            pts += delay
            for packet in stream.encode(frame):
                packet.duration = delays.get(packet.pts, 10)
                out.mux(packet)
        for packet in stream.encode():
            packet.duration = delays.get(packet.pts, 10)
            out.mux(packet)
    return Path(path)


def reencode_webm(source: Path, target: Path, size: tuple[int, int]) -> Path:
    """Μικρότερο αντίγραφο WebM με διαφάνεια (έλεγχος ότι υπάρχει ο κωδικοποιητής)."""
    import av  # noqa: PLC0415
    from shared.anim_decode import iter_frames
    with av.open(str(target), "w", format="webm") as out:
        stream = out.add_stream("libvpx-vp9", rate=1000)
        ctx = stream.codec_context
        ctx.width, ctx.height, ctx.pix_fmt = size[0], size[1], "yuva420p"
        ctx.time_base = Fraction(1, 1000)
        ctx.options = {"auto-alt-ref": "0", "crf": "24", "b": "0", "deadline": "realtime",
                       "cpu-used": "8"}
        clock = 0.0
        durations: dict[int, int] = {}      # pts → ms· χωρίς αυτό χάνεται το τελευταίο καρέ
        for item in iter_frames(source, size):
            frame = av.VideoFrame.from_ndarray(item.rgba, format="rgba")
            frame.pts = round(clock * 1000)
            frame.time_base = Fraction(1, 1000)
            clock += item.duration
            durations[frame.pts] = round(clock * 1000) - frame.pts
            for packet in stream.encode(frame):
                packet.duration = durations.get(packet.pts, packet.duration)
                out.mux(packet)
        for packet in stream.encode():
            packet.duration = durations.get(packet.pts, packet.duration)
            out.mux(packet)
    return Path(target)


class _Report:
    def __init__(self, total: int):
        self.total = total
        self.results: list[bool] = []

    def step(self, name: str, action) -> None:
        try:
            outcome = action()
            ok, detail = outcome if isinstance(outcome, tuple) else (bool(outcome), "")
        except Exception as exc:  # noqa: BLE001 — ο έλεγχος αναφέρει, δεν κρύβει
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        self.results.append(ok)
        line = f"{'PASS' if ok else 'FAIL'} {len(self.results):02d}/{self.total}: {name}"
        print(line + (f" — {detail}" if detail else ""), flush=True)

    def summary(self) -> int:
        passed = sum(self.results)
        failed = len(self.results) - passed
        print(f"\nΣΥΝΟΛΟ: {passed}/{self.total} PASS"
              + (f", {failed} FAIL" if failed else "")
              + (f", {self.total - len(self.results)} δεν εκτελέστηκαν"
                 if len(self.results) < self.total else ""), flush=True)
        return 0 if passed == self.total else 1


def run(total: int = TOTAL, extra=None) -> int:
    """``extra(report, tmp)``: επιπλέον βήματα (π.χ. μετρήσεις της πραγματικής δοκιμής)."""
    report = _Report(total)
    with tempfile.TemporaryDirectory(prefix="sch-anim-") as tmp:
        tmp = Path(tmp)
        state: dict = {}

        def load():
            import av  # noqa: PLC0415
            from shared import anim_decode  # noqa: F401, PLC0415
            versions = av.library_versions.get("libavcodec")
            return True, f"PyAV {av.__version__}, libavcodec {'.'.join(map(str, versions or ()))}"
        report.step("Φόρτωση FFmpeg/PyAV (DLL)", load)

        def codecs():
            import av  # noqa: PLC0415
            missing = []
            for name, mode in (("libvpx-vp9", "r"), ("libvpx", "r"), ("gif", "r"),
                               ("libvpx-vp9", "w"), ("gif", "w")):
                try:
                    av.Codec(name, mode)
                except Exception:  # noqa: BLE001
                    missing.append(f"{name}/{'decoder' if mode == 'r' else 'encoder'}")
            return not missing, ("λείπουν: " + ", ".join(missing)) if missing else \
                "libvpx-vp9, libvpx, gif (decoder) · libvpx-vp9, gif (encoder)"
        report.step("Αποκωδικοποιητές και κωδικοποιητές", codecs)

        def webm():
            path = make_webm(tmp / "alpha.webm", 160, 96, 20)
            state["webm"] = path
            return True, f"{path.stat().st_size} bytes"
        report.step("Δημιουργία WebM VP9 με διαφάνεια", webm)

        def probe_webm():
            from shared.anim_decode import probe
            info = probe(state["webm"])
            ok = (info.fmt, info.codec, info.width, info.height, info.has_alpha) == \
                ("webm", "vp9", 160, 96, True)
            return ok, f"{info.fmt}/{info.codec} {info.width}×{info.height}, " \
                f"διάρκεια {info.duration}, alpha={info.has_alpha}"
        report.step("probe WebM (μόνο πρώτο καρέ)", probe_webm)

        def alpha():
            from shared.anim_decode import iter_frames
            first = next(iter(iter_frames(state["webm"])))
            a = first.rgba[..., 3]
            transparent = int(a[1, 80])
            semi = int(a[40, 20])
            solid = int(a[40, 140])
            ok = transparent <= 5 and 110 <= semi <= 146 and solid >= 250
            return ok, f"διάφανο {transparent}, ημιδιαφανές {semi}, συμπαγές {solid}"
        report.step("Πραγματική διαφάνεια και ημιδιαφάνεια στο πρώτο καρέ", alpha)

        def gif():
            from shared.anim_decode import iter_frames
            path = make_gif(tmp / "var.gif", [5, 20, 50, 10])
            got = [round(f.duration, 3) for f in iter_frames(path)]
            alpha0 = int(next(iter(iter_frames(path))).rgba[0, -1, 3])
            ok = got == [0.05, 0.2, 0.5, 0.1] and alpha0 == 0
            return ok, f"διάρκειες {got}, διάφανο pixel alpha={alpha0}"
        report.step("GIF με μεταβλητές διάρκειες και διαφάνεια", gif)

        def smaller():
            from shared.anim_decode import iter_frames, probe
            source = make_webm(tmp / "big.webm", 640, 384, 20)
            target = reencode_webm(source, tmp / "small.webm", (160, 96))
            info = probe(target)
            semi = int(next(iter(iter_frames(target))).rgba[40, 20, 3])
            src, dst = source.stat().st_size, target.stat().st_size
            ok = (info.width, info.height) == (160, 96) and info.has_alpha and dst < src \
                and 100 <= semi <= 156
            return ok, f"640×384 → 160×96, {src} → {dst} bytes, ημιδιαφανές {semi}"
        report.step("Μικρότερο αντίγραφο WebM με διαφάνεια", smaller)

        def player():
            from shared.anim_decode import AnimPlayer
            with AnimPlayer(state["webm"], (80, 48), depth=4, loops=2) as p:
                frames = []
                while (f := p.get(timeout=5)) is not None:
                    frames.append(f)
                ended = p.close()
            ok = len(frames) == 40 and [f.loop for f in frames].count(1) == 20 \
                and p.error is None and ended
            return ok, f"{len(frames)} καρέ σε 2 λούπες, νήμα τερμάτισε={ended}"
        report.step("Κυλιόμενη ουρά: 2 λούπες μέχρι το τέλος", player)

        def cancel():
            from shared.anim_decode import AnimPlayer, THREAD_NAME
            p = AnimPlayer(state["webm"], depth=3, loops=0)
            deadline = time.monotonic() + 5
            while p._queue.qsize() < 3 and time.monotonic() < deadline:
                time.sleep(0.01)
            full = p._queue.qsize() == 3
            t0 = time.monotonic()
            ended = p.close(timeout=2)
            ms = (time.monotonic() - t0) * 1000
            left = [t for t in threading.enumerate() if t.name == THREAD_NAME]
            return full and ended and not left, \
                f"γεμάτη ουρά={full}, τερματισμός σε {ms:.0f} ms, νήματα που έμειναν {len(left)}"
        report.step("Ακύρωση με γεμάτη ουρά και τερματισμός νήματος", cancel)

        def corrupt():
            from shared.anim_decode import AnimError, AnimPlayer, probe
            bad = tmp / "bad.webm"
            bad.write_bytes(b"\x1a\x45\xdf\xa3" + b"\x00garbage" * 64)
            try:
                probe(bad)
                return False, "δεν απορρίφθηκε"
            except AnimError as exc:
                message = str(exc)
            p = AnimPlayer(bad)
            got = p.get(timeout=5)
            ended = p.close()
            return got is None and isinstance(p.error, AnimError) and ended, message
        report.step("Κατεστραμμένο αρχείο: καθαρό σφάλμα", corrupt)
        if extra is not None:
            extra(report, tmp)
    return report.summary()


if __name__ == "__main__":
    raise SystemExit(run())
