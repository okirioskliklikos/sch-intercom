"""Αυτόματη πραγματική δοκιμή: αποκωδικοποίηση κινούμενων εικόνων με FFmpeg/PyAV.

Βήματα 1–10: ο αυτοέλεγχος ``python -m shared.anim_decode --self-test`` (DLL, decoders και
encoders, διαφάνεια και ημιδιαφάνεια, μεταβλητές διάρκειες GIF, μικρότερο αντίγραφο WebM,
λούπες, ακύρωση με γεμάτη ουρά, κατεστραμμένο αρχείο). Βήματα 11–13: μετρήσεις στον
υπολογιστή που τρέχει, σε 960×528 (όπως το δείγμα της μελέτης #121):

11. Ταχύτητα αποκωδικοποίησης σε πλήρες μέγεθος: PASS αν ≥ 25 καρέ/s.
12. Ταχύτητα με σμίκρυνση σε περιοχή 1/3 του πλάτους (320×176): PASS αν ≥ 25 καρέ/s.
13. Αναπαραγωγή σε πραγματικό χρόνο για 6 s με την κυλιόμενη ουρά (4 καρέ), όπως θα τη
    ζητά η σκηνή στα 30 Hz: PASS μόνο αν το πρώτο καρέ ήταν έτοιμο μέσα σε 2 s, φάνηκε
    τουλάχιστον το 80% των αναμενόμενων καρέ και ≤ 2 δεν ήταν έτοιμα εγκαίρως. Τυπώνει και CPU.

Χωρίς ``--file`` χρησιμοποιείται συνθετικό WebM με διαφάνεια· είναι πιο εύκολο από
πραγματικό βίντεο, άρα οι αριθμοί είναι αισιόδοξοι. Με ``--file bear.webm`` μετρά το
πραγματικό αρχείο (π.χ. το αρκουδάκι της μελέτης). Μόνο προσωρινός φάκελος.

    Windows:  powershell -ExecutionPolicy Bypass -File tools\\anim_decode_live_test.ps1 [-File bear.webm]
    Linux:    tools/anim_decode_live_test.sh [--file bear.webm]
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shared import anim_selftest  # noqa: E402

TOTAL = 13
MIN_FPS = 25.0
SMALL = (320, 176)
SECONDS = 6.0
TICK_HZ = 30
MIN_SHOWN = 0.8
MAX_LATE = 2


def realtime_verdict(ready: bool, shown: int, expected: int, late: int, error) -> bool:
    """Κριτήριο του βήματος 13: ποτέ PASS χωρίς καρέ (π.χ. decoder που δεν ξεκίνησε)."""
    return ready and error is None and expected > 0 and shown >= MIN_SHOWN * expected \
        and late <= MAX_LATE


def _measure(path: Path, size: tuple[int, int] | None) -> tuple[float, int, float]:
    from shared.anim_decode import iter_frames
    started = time.perf_counter()
    count = 0
    media = 0.0
    for frame in iter_frames(path, size):
        count += 1
        media += frame.duration
    return count / max(1e-9, time.perf_counter() - started), count, media


def extra_steps(file: Path | None):
    def steps(report, tmp: Path) -> None:
        state: dict = {}

        def source() -> Path:
            if "path" not in state:
                if file is not None:
                    state["path"] = file
                else:
                    print("(δημιουργία συνθετικού WebM 960×528, 150 καρέ...)", flush=True)
                    state["path"] = anim_selftest.make_webm(tmp / "960.webm", 960, 528, 150, 25)
            return state["path"]

        def full():
            fps, count, media = _measure(source(), None)
            state["media_fps"] = count / media if media > 0 else 0
            return fps >= MIN_FPS, f"{fps:.0f} καρέ/s ({count} καρέ, {media:.1f} s βίντεο)"
        report.step("Ταχύτητα αποκωδικοποίησης σε πλήρες μέγεθος", full)

        def small():
            from shared.anim_decode import probe
            info = probe(source())
            target = (SMALL[0], max(1, round(SMALL[0] * info.height / info.width)))
            fps, count, _ = _measure(source(), target)
            return fps >= MIN_FPS, f"{fps:.0f} καρέ/s σε {target[0]}×{target[1]}"
        report.step("Ταχύτητα με σμίκρυνση σε περιοχή 1/3", small)

        def realtime():
            from shared.anim_decode import AnimPlayer
            cpu0, wall0 = time.process_time(), time.perf_counter()
            with AnimPlayer(source(), depth=4, loops=0) as player:
                deadline = time.perf_counter() + 2
                while not player.ready() and time.perf_counter() < deadline:
                    time.sleep(0.005)
                ready = player.ready()
                start = time.perf_counter()
                shown = set()
                while ready and (now := time.perf_counter() - start) < SECONDS:
                    frame = player.frame_at(now)
                    if frame is not None:
                        shown.add((frame.loop, frame.index))
                    time.sleep(1 / TICK_HZ)
                late = player.underruns
                error = player.error
            cpu = (time.process_time() - cpu0) / (time.perf_counter() - wall0) * 100
            cores = os.cpu_count() or 1
            expected = int(min(TICK_HZ, state.get("media_fps") or TICK_HZ) * SECONDS)
            ok = realtime_verdict(ready, len(shown), expected, late, error)
            return ok, \
                f"{'' if ready else 'ΔΕΝ ΞΕΚΙΝΗΣΕ · '}{len(shown)}/{expected} καρέ σε 6 s, " \
                f"μη έτοιμα {late}, " \
                f"CPU {cpu / cores:.1f}% του συστήματος ({cpu:.0f}% ενός πυρήνα, {cores} πυρήνες)"
        report.step("Αναπαραγωγή σε πραγματικό χρόνο με ουρά 4 καρέ", realtime)
    return steps


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--file", type=Path, help="πραγματικό GIF/WebM για τα βήματα 11–13")
    args = parser.parse_args(argv)
    if args.file is not None and not args.file.is_file():
        print(f"Δεν βρέθηκε το {args.file}")
        return 2
    print("Δοκιμή αποκωδικοποίησης κινούμενων εικόνων (FFmpeg/PyAV)\n", flush=True)
    return anim_selftest.run(TOTAL, extra_steps(args.file))


if __name__ == "__main__":
    raise SystemExit(main())
