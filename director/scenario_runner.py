"""Εκτέλεση σεναρίων στον Manager (docs/scenarios.md §5.2).

Ένα σενάριο τη φορά, μόνο όσο εξυπηρετεί ο Κύριος (ο runner συνδέεται με τη σύνδεση ήχου μαζί
με τη θύρα 50560). Ο Manager δεν στέλνει ήχο: στέλνει ``run`` με τμήμα και θέση στους Clients
των αιθουσών-αποδεκτών και ακολουθεί το ίδιο χρονοδιάγραμμα για τη διεπαφή (Βήμα N/M,
«Συνέχεια», Ζωντανή προβολή). Client που συνδέεται στη μέση παίρνει την τρέχουσα θέση.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import secrets
import threading
import time

from shared import scenario as sc
from shared.audio import HEADER_BYTES, MESSAGE_SCENARIO, decode_scenario, encode_scenario

TICK = 0.1
#: Χαμήλωμα σεναρίου όσο μιλά η Διεύθυνση (≈ −12 dB· docs/scenarios.md §12).
DUCK_GAIN = 25
ANNOUNCE_DUCK = "duck"
ANNOUNCE_SAME = "same"
ANNOUNCE_PAUSE = "pause"


class RunnerError(Exception):
    """Το σενάριο δεν ξεκινά· το μήνυμα είναι για τον χρήστη."""


#: Χειροκίνητο σενάριο (κουμπί, γρήγορο κουμπί) χωρίς κανέναν αποδέκτη δεν ξεκινά· το
#: προγραμματισμένο ξεκινά, γιατί κάποιος υπολογιστής μπορεί να συνδεθεί στη μέση (απόφαση
#: χρήστη 10/12/2026, εύρημα review).
NO_RECIPIENTS = "Δεν υπάρχει συνδεδεμένος υπολογιστής στις αίθουσες του σεναρίου."


@dataclass(frozen=True)
class RunStatus:
    run: str
    scenario_id: str
    name: str
    mode: str                 # manual / scheduled
    phase: int
    phases: int
    title: str
    segment: int
    position: float           # θέση στο τμήμα (s)
    elapsed: float            # από την αρχή της εκτέλεσης (s)
    waiting: bool             # περιμένει «Συνέχεια»
    paused: bool              # παύση για ανακοίνωση
    ducked: bool
    rooms: tuple | None
    started_at: float         # time.time()

    @property
    def label(self) -> str:
        return f"Βήμα {self.phase}/{self.phases}"

    @property
    def caption(self) -> str:
        return f"{self.label} · {self.title}" if self.title else self.label


class _Run:
    def __init__(self, scenario: dict, entry: dict, files: dict, source: str, clock):
        self.id = secrets.token_hex(8)
        self.scenario = scenario
        self.entry = entry
        self.files = files
        self.source = source
        steps = entry["steps"]
        self.timeline = sc.timeline(steps, [step.get("dur") for step in steps])
        self.segment = 0
        self.base = clock()
        self.started_at = time.time()
        self.started_mono = clock()
        self.paused_at: float | None = None
        self.waiting = False
        self.duck = 100
        self.done_segments = 0.0        # διάρκεια των τμημάτων που τελείωσαν
        #: Αίθουσες όπου έφτασε πράγματι εντολή ``run`` (έναρξη, συνέχεια, σύνδεση στη μέση).
        self.reached: set[str] = set()

    def position(self, now: float) -> float:
        if self.paused_at is not None:
            return self.paused_at
        return max(0.0, now - self.base)


class ScenarioRunner:
    """``store``: director.scenarios.ScenarioStore. Οι μέθοδοι καλούνται από οποιοδήποτε νήμα·
    ``listeners`` καλούνται χωρίς κλειδαριά (το GUI μεταφέρει στο νήμα του Qt)."""

    def __init__(self, store, *, log: Callable[[str], None] = lambda s: print(s, flush=True),
                 history=None, clock: Callable[[], float] = time.monotonic,
                 thread: bool = True):
        self.store = store
        self.log = log
        #: director.announcement_log.AnnouncementLog ή None: Ιστορικό.
        self.history = history
        self.clock = clock
        self._lock = threading.RLock()
        self._broadcaster = None
        self._run: _Run | None = None
        self._announcing: str | None = None
        self.listeners: list[Callable[[], None]] = []
        #: (run id, "done"/"stopped") της τελευταίας εκτέλεσης που τελείωσε (Ζωντανή προβολή).
        self.last_end: tuple[str, str] | None = None
        #: Ζωντανή ανακοίνωση σε εξέλιξη (με ή χωρίς σενάριο)· το ορίζει η AnnouncementSequence.
        self.live_announcement = False
        self._stop = threading.Event()
        self._thread = None
        if thread:
            self._thread = threading.Thread(target=self._loop, daemon=True,
                                            name="scenario-runner")
            self._thread.start()

    # -- σύνδεση με την εξυπηρέτηση --------------------------------------------------------------
    def attach(self, broadcaster) -> None:
        with self._lock:
            self._broadcaster = broadcaster
        if self._join not in broadcaster.join_hooks:
            broadcaster.join_hooks.append(self._join)
        hooks = getattr(broadcaster, "join_queued_hooks", None)
        if hooks is not None and self._join_queued not in hooks:
            hooks.append(self._join_queued)

    def detach(self) -> None:
        """Σταμάτησε η εξυπηρέτηση: το σενάριο που τρέχει διακόπτεται."""
        if self.active:
            self.stop(reason="Σταμάτησε η εξυπηρέτηση")
        with self._lock:
            broadcaster, self._broadcaster = self._broadcaster, None
        if broadcaster is not None and self._join in broadcaster.join_hooks:
            broadcaster.join_hooks.remove(self._join)
        hooks = getattr(broadcaster, "join_queued_hooks", None)
        if hooks is not None and self._join_queued in hooks:
            hooks.remove(self._join_queued)

    @property
    def attached(self) -> bool:
        return self._broadcaster is not None

    # -- κατάσταση ---------------------------------------------------------------------
    @property
    def active(self) -> bool:
        with self._lock:
            return self._run is not None

    def status(self) -> RunStatus | None:
        with self._lock:
            run = self._run
            if run is None:
                return None
            now = self.clock()
            position = run.position(now)
            phase = run.timeline.phase_at(run.segment, position)
            return RunStatus(
                run.id, run.scenario["id"], run.scenario["name"], run.scenario["mode"],
                phase, run.timeline.phases, run.timeline.phase_title(phase), run.segment,
                position, run.done_segments + position, run.waiting,
                run.paused_at is not None, run.duck < 100,
                None if run.scenario["rooms"] is None else tuple(run.scenario["rooms"]),
                run.started_at)

    def timeline(self) -> sc.Timeline | None:
        with self._lock:
            return None if self._run is None else self._run.timeline

    def entry(self) -> tuple[dict, dict] | None:
        """(εγγραφή καταλόγου, αρχεία) του σεναρίου που τρέχει (Ζωντανή προβολή)."""
        with self._lock:
            return None if self._run is None else (self._run.entry, self._run.files)

    def _notify(self) -> None:
        for listener in tuple(self.listeners):
            try:
                listener()
            except Exception:  # noqa: BLE001
                pass

    # -- αποστολή --------------------------------------------------------------------------
    def _targets(self, run: _Run) -> list[str]:
        broadcaster = self._broadcaster
        if broadcaster is None:
            return []
        rooms = run.scenario["rooms"]
        return [cid for cid, room in broadcaster.clients_snapshot()
                if rooms is None or room in rooms]

    def _send(self, run: _Run, frame: bytes, targets: list[str] | None = None, *,
              reach: bool = False) -> int:
        """``reach``: εντολή ``run``· οι αίθουσες όσων την πήραν σημειώνονται ως «έφτασε»."""
        from director.broadcast import deliver
        broadcaster = self._broadcaster
        if broadcaster is None:
            return 0
        sent = deliver(broadcaster, self._targets(run) if targets is None else targets, frame)
        if reach and sent:
            with self._lock:
                run.reached.update(room for _cid, room in sent)
        return len(sent)

    def _run_frame(self, run: _Run, position: float) -> bytes:
        return encode_scenario(op="run", run=run.id, sid=run.scenario["id"],
                               srev=run.entry["srev"], seg=run.segment,
                               at=int(round(position * 1000)), name=run.scenario["name"][:40])

    def _join(self, client_id: str, room: str) -> list[bytes]:
        with self._lock:
            run = self._run
            if run is None or (run.scenario["rooms"] is not None
                               and room not in run.scenario["rooms"]):
                # Ο Client τελειώνει τυχόν εκτέλεση που έμεινε ανοιχτή όσο ήταν αποσυνδεδεμένος.
                return [encode_scenario(op="idle")]
            position = run.position(self.clock())
            frames = [self._run_frame(run, position)]
            if run.paused_at is not None:
                frames.append(encode_scenario(op="pause", run=run.id, seg=run.segment,
                                              at=int(position * 1000)))
            if run.duck < 100:
                frames.append(encode_scenario(op="duck", run=run.id, gain=run.duck))
        return frames

    def _join_queued(self, room: str, frames: list[bytes]) -> None:
        """Η σύνδεση έγινε δεκτή και τα ``frames`` μπήκαν στην ουρά της: μετράει «έφτασε» μόνο
        η εντολή ``run`` **της εκτέλεσης που γράφει το ίδιο το μήνυμα** (όχι η τελευταία για
        το client_id: δύο συνδέσεις με ίδιο id μπορεί να συμπέσουν με αλλαγή εκτέλεσης·
        λύση του PR 118)."""
        for frame in frames:
            if len(frame) <= HEADER_BYTES or frame[3] != MESSAGE_SCENARIO:
                continue
            try:
                command = decode_scenario(frame[HEADER_BYTES:])
            except ValueError:
                continue
            if command["op"] != "run":
                continue
            with self._lock:
                run = self._run
                if run is not None and run.id == command["run"]:
                    run.reached.add(room)

    # -- ενέργειες ------------------------------------------------------------------------
    def start(self, scenario_id: str, *, source: str = "manual") -> RunStatus:
        """Εκτέλεση (κουμπί, γρήγορο κουμπί, προγραμματισμός). RunnerError αν δεν γίνεται."""
        if self._broadcaster is None:
            raise RunnerError("Ο Manager δεν εξυπηρετεί αυτή τη στιγμή.")
        scenario = self.store.get(scenario_id)
        if scenario is None:
            raise RunnerError("Το σενάριο δεν βρέθηκε.")
        resolved = self.store.catalog_entry(scenario_id)
        entry, files = resolved
        if sc.is_empty(scenario["steps"]):
            raise RunnerError("Το σενάριο δεν έχει βήματα.")
        with self._lock:
            if self._run is not None:
                raise RunnerError(f"Τρέχει ήδη το σενάριο «{self._run.scenario['name']}».")
            run = _Run(scenario, entry, files, source, self.clock)
            if source != "schedule" and not self._targets(run):
                raise RunnerError(NO_RECIPIENTS)
            self._run = run
            frame = self._run_frame(run, 0.0)
        count = self._send(run, frame, reach=True)
        self.log(f"[Σενάρια] Εκτέλεση «{scenario['name']}» σε {count} υπολογιστές "
                 f"({sc.rooms_text(scenario['rooms'])}).")
        self._history_begin(run)
        self._notify()
        return self.status()

    def continue_(self) -> bool:
        """«Συνέχεια» στη Χειροκίνητη συνέχεια."""
        with self._lock:
            run = self._run
            if run is None or not run.waiting:
                return False
            run.done_segments += run.timeline.segments[run.segment].end
            run.segment += 1
            run.waiting = False
            run.base = self.clock()
            frame = self._run_frame(run, 0.0)
        self._send(run, frame, reach=True)
        self.log(f"[Σενάρια] Συνέχεια «{run.scenario['name']}» (τμήμα {run.segment + 1}).")
        self._notify()
        return True

    def stop(self, *, reason: str = "") -> bool:
        """Διακοπή (η επιβεβαίωση γίνεται στη διεπαφή). Οι Clients δείχνουν «Το σενάριο
        διακόπηκε από τη Διεύθυνση» και παίζουν τον ήχο λήξης."""
        with self._lock:
            run, self._run = self._run, None
            self._announcing = None
        if run is None:
            return False
        self.last_end = (run.id, "stopped")
        self._send(run, encode_scenario(op="stop", run=run.id, why="stopped"))
        self.log(f"[Σενάρια] Διακοπή «{run.scenario['name']}»"
                 + (f": {reason}." if reason else "."))
        self._history_end(run, "stopped")
        self._notify()
        return True

    def _finish(self, run: _Run) -> None:
        with self._lock:
            if self._run is not run:
                return
            self._run = None
            self._announcing = None
        self.last_end = (run.id, "done")
        self._send(run, encode_scenario(op="stop", run=run.id, why="done"))
        self.log(f"[Σενάρια] Ολοκληρώθηκε «{run.scenario['name']}»"
                 + ("." if run.reached else ": δεν έφτασε σε κανέναν υπολογιστή."))
        self._history_end(run, "done")
        self._notify()

    # -- ζωντανή ανακοίνωση όσο τρέχει σενάριο -----------------------------------------------
    def announcement_started(self, mode: str) -> None:
        """``mode``: duck (Χαμηλώνει την ένταση ήχου) / same (Διατηρεί) / pause."""
        with self._lock:
            run = self._run
            if run is None:
                return
            self._announcing = mode
            frame = None
            if mode == ANNOUNCE_DUCK:
                run.duck = DUCK_GAIN
                frame = encode_scenario(op="duck", run=run.id, gain=DUCK_GAIN)
            elif mode == ANNOUNCE_PAUSE and run.paused_at is None:
                run.paused_at = run.position(self.clock())
                frame = encode_scenario(op="pause", run=run.id, seg=run.segment,
                                        at=int(run.paused_at * 1000))
        if frame is not None:
            self._send(run, frame)
        self._notify()

    def announcement_ended(self) -> None:
        with self._lock:
            run = self._run
            mode, self._announcing = self._announcing, None
            if run is None or mode is None:
                return
            frame = None
            resume = False
            if mode == ANNOUNCE_DUCK and run.duck < 100:
                run.duck = 100
                frame = encode_scenario(op="duck", run=run.id, gain=100)
            elif mode == ANNOUNCE_PAUSE and run.paused_at is not None:
                position = run.paused_at
                run.paused_at = None
                run.base = self.clock() - position
                frame = self._run_frame(run, position)
                resume = True
        if frame is not None:
            self._send(run, frame, reach=resume)
        self._notify()

    # -- χρονοδιάγραμμα -------------------------------------------------------------------
    def tick(self) -> None:
        with self._lock:
            run = self._run
            if run is None or run.paused_at is not None or run.waiting:
                return
            position = run.position(self.clock())
            segment = run.timeline.segments[run.segment]
            if position < segment.end:
                return
            last = run.segment + 1 >= len(run.timeline.segments)
            if not last:
                run.waiting = True
        if last:
            self._finish(run)
        else:
            self.log(f"[Σενάρια] «{run.scenario['name']}»: περιμένει «Συνέχεια».")
            self._notify()

    def _loop(self) -> None:
        last_phase = None
        while not self._stop.wait(TICK):
            try:
                self.tick()
                status = self.status()
                key = None if status is None else (status.run, status.phase)
                if key != last_phase:
                    last_phase = key
                    if status is not None:
                        self._notify()
            except Exception as exc:  # noqa: BLE001
                self.log(f"[Σενάρια] Σφάλμα εκτέλεσης: {exc}")

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1)

    # -- Ιστορικό --------------------------------------------------------------------
    def _history_begin(self, run: _Run) -> None:
        if self.history is None:
            return
        try:
            self.history.scenario_begin(run.id, run.scenario["name"], run.scenario["rooms"],
                                        run.source)
        except Exception as exc:  # noqa: BLE001 — η καταγραφή δεν σταματά το σενάριο
            self.log(f"[Ιστορικό] {exc}")

    def _history_end(self, run: _Run, how: str) -> None:
        if self.history is None:
            return
        try:
            with self._lock:
                reached = sorted(run.reached)
            self.history.scenario_end(run.id, how, reached=reached)
        except Exception as exc:  # noqa: BLE001
            self.log(f"[Ιστορικό] {exc}")
