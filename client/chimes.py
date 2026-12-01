"""Ήχοι έναρξης/λήξης στον Client (Ζωντανή ανακοίνωση Α2).

Ο Director στέλνει ``MESSAGE_CHIME`` {role, sha256}. Ο Client παίζει τον ήχο από το αρχείο που
έχει ήδη (Α1) σε δική του έξοδο:

- **έναρξη:** αμέσως· η φωνή έρχεται όταν τελειώσει (ο Director ανοίγει τότε το μικρόφωνο).
- **λήξη:** μόλις αδειάσει η ουρά της φωνής (``ready()``).
- **ακύρωση** (λήξη όσο παίζει ο ήχος έναρξης): ο ήχος έναρξης σβήνει απαλά, χωρίς ήχο λήξης.

Αν λείπει το αρχείο με αυτό το SHA-256 (π.χ. ο ήχος άλλαξε μόλις), παίζει ο προκαθορισμένος.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
import threading
import time

from shared.chime import ChimeError, ChimePlayer, FADE_SECONDS
from shared.default_sounds import default_entry, default_path

#: Πόσο περιμένει ο ήχος λήξης να αδειάσει η ουρά της φωνής (όριο ασφαλείας).
END_WAIT_SECONDS = 10.0
POLL_SECONDS = 0.01


def _console(line: str) -> None:
    print(line, flush=True)


class ClientChimes:
    def __init__(self, cache, player: ChimePlayer, *, log: Callable[[str], None] = _console,
                 report=None, clock: Callable[[], float] = time.monotonic):
        self.cache = cache
        self.player = player
        self.log = log
        self.report = report            # test_report του Client (γεγονότα «chime»)
        self.clock = clock
        self._lock = threading.Lock()
        self._generation = 0
        self._pending = False
        self.role: str | None = None    # ο ρόλος που παίζει τώρα

    # --- αρχείο ---------------------------------------------------------------
    def resolve(self, role: str, digest: str) -> Path:
        found = self.cache.file_for(digest) if self.cache is not None else None
        if found is not None:
            return found
        default = default_path(role)
        if digest != default_entry(role)["sha256"]:
            self.log(f"[Ήχοι] Δεν έχω ακόμη τον ήχο {role} {digest[:12]}…· "
                     "παίζει ο προκαθορισμένος.")
        return default

    # --- ενέργειες ------------------------------------------------------------
    def start(self, digest: str) -> None:
        with self._lock:
            self._generation += 1          # ακυρώνει ήχο λήξης που περίμενε
            self._pending = False
        self._play("start", digest)

    def cancel(self) -> None:
        """STREAM_STOP χωρίς φωνή: σβήνει απαλά μόνο ο ήχος έναρξης."""
        if self.role != "start":
            return
        playing = self.player.busy
        if playing:
            self.player.fade_out(FADE_SECONDS)
        self._event("chime-cancel", role="start", playing=playing)

    def end(self, digest: str, ready: Callable[[], bool]) -> None:
        with self._lock:
            self._generation += 1
            generation = self._generation
            self._pending = True
        threading.Thread(target=self._end_when_ready, args=(generation, digest, ready),
                         name="client-chime-end", daemon=True).start()

    @property
    def busy(self) -> bool:
        """Παίζει ή περιμένει ήχος (η ένταση ανακοίνωσης μένει μέχρι να τελειώσει)."""
        with self._lock:
            if self._pending:
                return True
        return self.player.busy

    def close(self) -> None:
        with self._lock:
            self._generation += 1
            self._pending = False
        self.player.stop()

    # --- εσωτερικά ------------------------------------------------------------
    def _end_when_ready(self, generation: int, digest: str, ready) -> None:
        deadline = self.clock() + END_WAIT_SECONDS
        while self.clock() < deadline:
            with self._lock:
                if generation != self._generation:
                    return
            try:
                if ready():
                    break
            except Exception:  # noqa: BLE001
                break
            time.sleep(POLL_SECONDS)
        with self._lock:
            if generation != self._generation:
                return
        try:
            self._play("end", digest)
        finally:
            with self._lock:
                if generation == self._generation:
                    self._pending = False

    def _play(self, role: str, digest: str) -> None:
        path = self.resolve(role, digest)
        try:
            seconds = self.player.play(path)
        except ChimeError as exc:
            self.role = None
            self.log(f"[Ήχοι] {exc}")
            self._event("chime-error", role=role)
            return
        self.role = role
        self._event("chime", role=role, sha=digest, file=path.name, seconds=round(seconds, 3))

    def _event(self, kind: str, **fields) -> None:
        if self.report is not None:
            try:
                # «cpu»: χρόνος CPU της διεργασίας (µs)· η δοκιμή Α3 μετρά από αυτόν την
                # επιβάρυνση του animation (από τον ήχο έναρξης ως τον ήχο λήξης).
                self.report.event(kind, t=time.monotonic_ns() // 1000,
                                  cpu=time.process_time_ns() // 1000, **fields)
            except Exception:  # noqa: BLE001
                pass
