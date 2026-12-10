"""Αναπαραγωγή σεναρίων στον Client (docs/scenarios.md §5.3).

Ο Manager στέλνει ``run``/``pause``/``duck``/``stop`` (MESSAGE_SCENARIO). Ο Client έχει από
πριν τον κατάλογο και τα αρχεία (client.scenario_media) και τρέχει **τοπικά** το ίδιο
χρονοδιάγραμμα (shared.scenario.timeline). Έτσι όλες οι αίθουσες παίζουν μαζί χωρίς ροή ήχου
από το δίκτυο, και ένας Client που συνδέεται στη μέση «πιάνει» το σενάριο από τη θέση που του
λέει ο Manager. Αν χαθεί η σύνδεση, το σενάριο συνεχίζει τοπικά ώσπου να ξανασυνδεθεί.

Το παράθυρο (κομμάτι 4) ακούει μέσω ``ScenarioListener``· οι κλήσεις του γίνονται από το νήμα
του player, όχι από το νήμα του Qt.
"""
from __future__ import annotations

from collections.abc import Callable
import threading
import time

from shared import scenario as sc

TICK = 0.02
STOP_FADE = 0.15


class ScenarioListener:
    """Ό,τι χρειάζεται να δείξει το παράθυρο σεναρίου (κενές υλοποιήσεις)."""

    def prepare(self, items: list) -> None:
        """Στην αρχή: [(βήμα, διαδρομή ή None), ...] όλων των οπτικών, για προφόρτωση."""
    def started(self, run: str, name: str, phases: int) -> None: ...
    def phase(self, number: int, total: int, title: str) -> None: ...
    def show(self, key: int, step: dict, path, *, instant: bool = False) -> None: ...
    def hide(self, key: int, *, instant: bool = False) -> None: ...
    def clear(self, area, *, instant: bool = False) -> None: ...
    def waiting(self) -> None: ...
    def paused(self, paused: bool) -> None: ...
    def finished(self, stopped: bool) -> None: ...


class _Run:
    def __init__(self, run_id: str, item: dict, name: str):
        self.id = run_id
        self.item = item
        self.name = name
        steps = item["steps"]
        self.timeline = sc.timeline(steps, [step.get("dur") for step in steps])
        self.segment = 0
        self.base = 0.0                 # time.monotonic() όταν η θέση του τμήματος ήταν 0
        self.paused_at: float | None = None
        self.fired: set[int] = set()
        self.hidden: set[int] = set()
        self.phase = 0
        self.waiting = False
        self.ended = False

    def rows(self, segment: int | None = None) -> list[sc.Row]:
        seg = self.segment if segment is None else segment
        if seg >= len(self.timeline.segments):
            return []
        return self.timeline.segments[seg].rows


def visible_at(timeline: sc.Timeline, segment: int, position: float) -> list[sc.Row]:
    """Τα οπτικά που φαίνονται στη θέση ``position`` του τμήματος ``segment`` (με τη σειρά που
    εμφανίστηκαν): προηγούμενα τμήματα ολόκληρα, μετά το τρέχον έως τη θέση."""
    events = []
    for seg in timeline.segments[:segment + 1]:
        for row in seg.rows:
            if seg.index == segment and row.start > position + 1e-6:
                continue
            kind = row.step["type"]
            if kind in sc.VISUAL_STEPS:
                events.append((seg.index, row.start, 0, row.index, "show", row))
                if row.step.get("hide") and (seg.index < segment or row.end <= position):
                    events.append((seg.index, row.end, 1, row.index, "hide", row))
            elif kind == "clear":
                events.append((seg.index, row.start, 0, row.index, "clear", row))
    visible: list[sc.Row] = []
    for _seg, _t, _o, _i, op, row in sorted(events, key=lambda e: e[:4]):
        if op == "show":
            visible = [v for v in visible if not overlaps(v.step["area"], row.step["area"])]
            visible.append(row)
        elif op == "hide":
            visible = [v for v in visible if v.index != row.index]
        else:
            area = row.step.get("area")
            visible = [v for v in visible if area is not None
                       and not overlaps(v.step["area"], area)]
    return visible


overlaps = sc.overlaps


class ScenarioPlayer:
    """``mixer``: shared.mixer.Mixer. ``cache``: client.scenario_media.ScenarioCache.
    ``volume``: η πολιτική έντασης ανακοινώσεων της τρέχουσας σύνδεσης (AudioPolicyWorker) ή
    None· ορίζεται από τη λήψη ήχου. ``announcement``: AnnouncementState (για να μην επαναφέρει
    την ένταση όσο μιλά η Διεύθυνση)."""

    def __init__(self, cache, mixer, *, listener: ScenarioListener | None = None,
                 announcement=None, report=None, end_sound: Callable[[], object] | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 log: Callable[[str], None] = lambda s: print(s, flush=True),
                 thread: bool = True):
        self.cache = cache
        self.mixer = mixer
        self.listener = listener or ScenarioListener()
        self.announcement = announcement
        self.report = report
        self.end_sound = end_sound
        self.clock = clock
        self.log = log
        self.volume = None
        self._lock = threading.RLock()
        self._run: _Run | None = None
        self._volume_held = False
        self._release_at: float | None = None
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        if thread:
            self._thread = threading.Thread(target=self._loop, daemon=True,
                                            name="scenario-player")
            self._thread.start()

    # -- κατάσταση ---------------------------------------------------------------------
    @property
    def active(self) -> bool:
        with self._lock:
            return self._run is not None and not self._run.ended

    @property
    def busy(self) -> bool:
        """Τρέχει σενάριο ή παίζει ακόμη ήχος του (π.χ. ο ήχος λήξης μετά τη Διακοπή)."""
        return self.active or self.mixer.busy or self._volume_held

    def state(self) -> dict | None:
        with self._lock:
            run = self._run
            if run is None:
                return None
            return {"run": run.id, "name": run.name, "phase": run.phase,
                    "phases": run.timeline.phases, "segment": run.segment,
                    "waiting": run.waiting, "paused": run.paused_at is not None,
                    "ended": run.ended}

    def position(self) -> tuple[int, float] | None:
        """(τμήμα, θέση στο τμήμα σε s) της τρέχουσας εκτέλεσης· None χωρίς εκτέλεση."""
        with self._lock:
            run = self._run
            if run is None:
                return None
            if run.paused_at is not None:
                return run.segment, run.paused_at
            if run.waiting or run.ended:
                segments = run.timeline.segments
                end = segments[run.segment].end if run.segment < len(segments) else 0.0
                return run.segment, end
            return run.segment, max(0.0, self.clock() - run.base)

    def _event(self, op: str, **fields) -> None:
        if self.report is not None:
            try:
                self.report.event("scenario", op=op, **fields)
            except Exception:  # noqa: BLE001
                pass

    # -- εντολές από τον Manager ------------------------------------------------------------
    def command(self, data: dict) -> None:
        op = data["op"]
        try:
            if op == "run":
                self._run_command(data)
            elif op == "pause":
                self._pause(data)
            elif op == "duck":
                self._duck(data)
            elif op == "stop":
                self._stop_command(data)
            elif op == "idle":
                self._end_here("Ο Manager δεν εκτελεί σενάριο για αυτή την αίθουσα", "idle")
        except Exception as exc:  # noqa: BLE001 — ποτέ κρασάρισμα της λήψης ήχου
            self.log(f"[Σενάρια] Σφάλμα εντολής {op}: {exc}")
        self._wake.set()

    def _run_command(self, data: dict) -> None:
        item = self.cache.scenario(data["sid"])
        if item is None:
            self.log(f"[Σενάρια] Δεν υπάρχει εδώ το σενάριο «{data.get('name', data['sid'])}»· "
                     "δεν έχει φτάσει ακόμη ο κατάλογος.")
            self._event("missing", sid=data["sid"])
            return
        if item.get("srev") != data["srev"]:
            self.log(f"[Σενάρια] Παλιότερη έκδοση του «{item['name']}» εδώ· παίζει αυτή.")
            segments = len(sc.timeline(item["steps"], [s.get("dur") for s in item["steps"]])
                           .segments)
            if data["seg"] >= segments:
                # Η νέα έκδοση έχει περισσότερα τμήματα («Χειροκίνητη συνέχεια»): η παλιά εδώ
                # δεν έχει τίποτα άλλο να παίξει. Τέλος τοπικά, αλλιώς ο Client μένει
                # «απασχολημένος» (χωρίς ενημερώσεις/λήψεις) ώσπου να έρθει η λήξη.
                self._end_here(f"Η έκδοση του «{item['name']}» εδώ δεν έχει το τμήμα "
                               f"{data['seg'] + 1}", "old", run_id=data["run"])
                return
        position = data["at"] / 1000.0
        with self._lock:
            run = self._run
            fresh = run is None or run.id != data["run"] or run.ended
            if fresh:
                if run is not None and not run.ended:
                    self.mixer.stop_all(STOP_FADE)
                run = _Run(data["run"], item, item["name"])
                self._run = run
            else:
                self.mixer.stop_all(STOP_FADE)
            run.segment = data["seg"]
            run.base = self.clock() - position
            run.paused_at = None
            run.waiting = False
            # Ό,τι έχει ήδη ξεκινήσει στη θέση ``position`` σημειώνεται ΜΕΣΑ στο lock: αλλιώς το
            # νήμα του tick προλαβαίνει να το ξεκινήσει από την αρχή (offset 0) πριν από το
            # _restore (Windows live test 9/12/2026, βήμα 9: σύνδεση στη μέση).
            run.fired, run.hidden = self._started_by(run, position)
            self._release_at = None
        if fresh:
            self._hold_volume()
            self.log(f"[Σενάρια] Εκτέλεση «{run.name}» (τμήμα {run.segment + 1}, "
                     f"θέση {sc.time_text(position)}).")
            self._event("run", sid=data["sid"], seg=run.segment, at=data["at"])
            self.listener.prepare([(row.step, self._path(row.step))
                                   for row in run.timeline.rows
                                   if row.step["type"] in sc.VISUAL_STEPS])
            self.listener.started(run.id, run.name, run.timeline.phases)
        else:
            self._event("resume", seg=run.segment, at=data["at"])
            self.listener.paused(False)
        self._restore(run, position, fresh)

    def _restore(self, run: _Run, position: float, fresh: bool) -> None:
        """Κατάσταση στη θέση ``position``: ό,τι οπτικό πρέπει να φαίνεται, ήχοι από τη μέση."""
        if position > 0 or run.segment > 0:
            visible = visible_at(run.timeline, run.segment, position)
            self.listener.clear(None, instant=True)
            for row in visible:
                self.listener.show(row.index, row.step, self._path(row.step), instant=True)
        if position > 0:
            for row in run.rows():
                if row.start <= position and row.step["type"] in sc.AUDIO_STEPS and \
                        row.end > position + 0.05:
                    self._play(row, position - row.start)
        self._update_phase(run, position)

    @staticmethod
    def _started_by(run: _Run, position: float) -> tuple[set, set]:
        """(γραμμές που έχουν ήδη ξεκινήσει, οπτικά που έχουν ήδη σβήσει) στη θέση ``position``."""
        fired, hidden = set(), set()
        if position <= 0:
            return fired, hidden
        for row in run.rows():
            if row.start <= position:
                fired.add(row.index)
                if row.step["type"] in sc.VISUAL_STEPS and row.step.get("hide") and \
                        row.end <= position:
                    hidden.add(row.index)
        return fired, hidden

    def _pause(self, data: dict) -> None:
        with self._lock:
            run = self._run
            if run is None or run.id != data["run"] or run.ended:
                return
            run.paused_at = data["at"] / 1000.0
            run.segment = data["seg"]
        self.mixer.stop_all(STOP_FADE)
        self._event("pause", at=data["at"])
        self.listener.paused(True)

    def _duck(self, data: dict) -> None:
        with self._lock:
            if self._run is None or self._run.id != data["run"]:
                return
        self.mixer.set_gain(data["gain"] / 100.0, 0.3)
        self._event("duck", gain=data["gain"])

    def _stop_command(self, data: dict) -> None:
        with self._lock:
            run = self._run
            if run is None or run.id != data["run"]:
                return
            already = run.ended
            run.ended = True
        if data["why"] == "stopped":
            self.mixer.stop_all(STOP_FADE)
            if not already or run.waiting:
                self._play_end_sound()
            self.log(f"[Σενάρια] Το σενάριο «{run.name}» διακόπηκε από τη Διεύθυνση.")
            self._event("stop", why="stopped")
            self.listener.finished(True)
        elif not already:
            self._event("stop", why="done")
            self.listener.finished(False)
        self.mixer.set_gain(1.0, 0.0)
        self._release_soon()

    def _end_here(self, reason: str, why: str, run_id: str | None = None) -> None:
        """Τέλος της τρέχουσας εκτέλεσης χωρίς εντολή λήξης (χωρίς ήχο λήξης)."""
        with self._lock:
            run = self._run
            if run is None or run.ended or (run_id is not None and run.id != run_id):
                return
            run.ended = True
        self.mixer.stop_all(STOP_FADE)
        self.log(f"[Σενάρια] Τέλος «{run.name}» εδώ: {reason}.")
        self._event("stop", why=why)
        self.listener.finished(False)
        self.mixer.set_gain(1.0, 0.0)
        self._release_soon()

    # -- ένταση ανακοινώσεων ---------------------------------------------------------------
    def _hold_volume(self) -> None:
        volume = self.volume
        with self._lock:
            self._volume_held = True
            self._release_at = None
        if volume is not None and not volume.active:
            try:
                volume.begin()
            except Exception as exc:  # noqa: BLE001
                self.log(f"[ήχος] Αδυναμία προσωρινής έντασης: {exc}")

    def _release_soon(self) -> None:
        with self._lock:
            self._release_at = self.clock()

    def _maybe_release(self) -> None:
        with self._lock:
            if not self._volume_held or self._release_at is None:
                return
            if self.mixer.busy or self.clock() - self._release_at < 0.5:
                return
            self._volume_held = False
            self._release_at = None
        volume = self.volume
        speaking = self.announcement is not None and self.announcement.active
        if volume is not None and volume.active and not speaking:
            try:
                volume.end()
            except Exception as exc:  # noqa: BLE001
                self.log(f"[ήχος] Αποτυχία επαναφοράς ήχου: {exc}")

    # -- αναπαραγωγή ------------------------------------------------------------------------
    def _path(self, step: dict):
        sha = step.get("file")
        return None if sha is None else self.cache.file_for(sha)

    def _play(self, row: sc.Row, offset: float = 0.0) -> None:
        path = self._path(row.step)
        if path is None:
            self.log(f"[Σενάρια] Λείπει το αρχείο του βήματος «{sc.step_title(row.step)}»· "
                     "παραλείπεται.")
            self._event("skip", i=row.index)
            return
        try:
            self.mixer.play(row.index, path, offset)
        except OSError as exc:
            self.log(f"[Σενάρια] Δεν παίζει «{sc.step_title(row.step)}»: {exc}")
            return
        self._event("audio", i=row.index, offset=round(offset, 3))

    def _play_end_sound(self) -> None:
        if self.end_sound is None:
            return
        try:
            path = self.end_sound()
            if path is not None:
                self.mixer.play("__end__", path)
        except Exception as exc:  # noqa: BLE001
            self.log(f"[Ήχοι] Χωρίς ήχο λήξης: {exc}")

    def _fire(self, run: _Run, row: sc.Row) -> None:
        kind = row.step["type"]
        if kind in sc.AUDIO_STEPS:
            self._play(row)
        elif kind in sc.VISUAL_STEPS:
            self.listener.show(row.index, row.step, self._path(row.step))
            self._event("show", i=row.index)
        elif kind == "clear":
            self.listener.clear(row.step.get("area"))
            self._event("clear", i=row.index)

    def _update_phase(self, run: _Run, position: float) -> None:
        phase = run.timeline.phase_at(run.segment, position)
        if phase != run.phase:
            run.phase = phase
            self.listener.phase(phase, run.timeline.phases, run.timeline.phase_title(phase))
            self._event("phase", n=phase)

    def tick(self) -> None:
        """Ένα βήμα του χρονοδιαγράμματος (από το νήμα ή από τα tests)."""
        with self._lock:
            run = self._run
            if run is None or run.ended or run.paused_at is not None or run.waiting:
                pending = []
            else:
                position = self.clock() - run.base
                pending = [row for row in run.rows() if row.index not in run.fired
                           and row.start <= position]
                hides = [row for row in run.rows() if row.index in run.fired
                         and row.index not in run.hidden and row.step["type"] in sc.VISUAL_STEPS
                         and row.step.get("hide") and row.end <= position]
                for row in pending:
                    run.fired.add(row.index)
                for row in hides:
                    run.hidden.add(row.index)
        if run is None or run.ended or run.paused_at is not None or run.waiting:
            self._maybe_release()
            return
        for row in pending:
            self._fire(run, row)
        for row in hides:
            self.listener.hide(row.index)
        self._update_phase(run, position)
        segment = run.timeline.segments[run.segment] if run.segment < len(
            run.timeline.segments) else None
        if segment is not None and position >= segment.end and \
                len(run.fired) >= len(segment.rows) and not self._segment_audio(run):
            if run.segment + 1 < len(run.timeline.segments):
                with self._lock:
                    run.waiting = True
                self._event("waiting", seg=run.segment)
                self.listener.waiting()
            else:
                with self._lock:
                    run.ended = True
                self._event("end")
                self.listener.finished(False)
                self._release_soon()

    def _segment_audio(self, run: _Run) -> bool:
        playing = set(self.mixer.playing())
        return any(row.index in playing for row in run.rows())

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._wake.wait(TICK)
            self._wake.clear()
            try:
                self.tick()
            except Exception as exc:  # noqa: BLE001
                self.log(f"[Σενάρια] Σφάλμα αναπαραγωγής: {exc}")

    def close(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=1)
        self.mixer.close()
