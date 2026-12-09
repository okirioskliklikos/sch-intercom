"""Ήχοι έναρξης/λήξης στη ζωντανή ανακοίνωση (Α2), χωρίς Qt.

``AnnouncementSequence`` ορίζει τη σειρά, ίδια στο GUI και στη γραμμή εντολών του Director:

1. **Έναρξη:** στόχοι → ``MESSAGE_CHIME`` start στους επιλεγμένους (και τοπικά, αν ζητήθηκε)
   → η φωνή περνά (``VoiceGate``) μόλις τελειώσει ο ήχος έναρξης.
2. **Λήξη:** κλείνει η φωνή → ``MESSAGE_CHIME`` end → STREAM_STOP· οι Clients παίζουν τον ήχο
   λήξης όταν αδειάσει η ουρά τους. Νέα έναρξη μόλις τελειώσει ο ήχος λήξης.
3. **Λήξη όσο παίζει ο ήχος έναρξης:** ακύρωση· ο ήχος σβήνει απαλά, χωρίς ήχο λήξης.

Α4: προαιρετικό κείμενο ``{"text", "mode"}`` στέλνεται στους επιλεγμένους **πριν** από τον ήχο
έναρξης (``MESSAGE_TEXT``), και κάθε ανακοίνωση γράφεται στις Καταγραφές
(``director.announcement_log``).
"""
from __future__ import annotations

from collections.abc import Callable
import threading
import time

from shared.audio import encode_chime, encode_text_frames
from shared.chime import ChimeError, FADE_SECONDS

PHASE_IDLE = "idle"
PHASE_START = "chime-start"
PHASE_LIVE = "live"
PHASE_END = "chime-end"


def _console(line: str) -> None:
    print(line, flush=True)


class AnnouncementChimes:
    """Στέλνει τους ήχους στους επιλεγμένους Clients και (προαιρετικά) τους παίζει εδώ.

    ``local()``: η επιλογή «Να ακούγονται και σε αυτόν τον υπολογιστή».
    """

    def __init__(self, store, broadcaster, player=None, *,
                 local: Callable[[], bool] = lambda: True,
                 log: Callable[[str], None] = _console):
        self.store = store
        self.broadcaster = broadcaster
        self.player = player
        self.local = local
        self.log = log

    def _send(self, role: str) -> float:
        info = self.store.info(role)
        self.broadcaster.send_selected(encode_chime(role, info.sha256))
        if self.player is not None and self.local():
            try:
                self.player.play(info.path)
            except (ChimeError, Exception) as exc:  # noqa: BLE001 — ποτέ εμπόδιο στην ανακοίνωση
                self.log(f"[Ήχοι] Δεν παίζει εδώ: {exc}")
        return max(0.0, float(info.duration))

    def start(self) -> float:
        """Διάρκεια του ήχου έναρξης: τότε ανοίγει η φωνή."""
        return self._send("start")

    def end(self) -> float:
        return self._send("end")

    def cancel(self) -> None:
        if self.player is not None:
            self.player.fade_out(FADE_SECONDS)


class AnnouncementSequence:
    """Φάσεις ανακοίνωσης· οι μέθοδοι καλούνται από ένα νήμα (GUI ή κονσόλα).

    ``timer(seconds, function)`` επιστρέφει αντικείμενο με start/cancel (threading.Timer)·
    στα tests δίνεται ψεύτικο.
    """

    def __init__(self, controls, gate, chimes: AnnouncementChimes | None = None, *,
                 clock: Callable[[], float] = time.monotonic,
                 timer: Callable = threading.Timer, log=None):
        self.controls = controls
        #: Α4: director.announcement_log.AnnouncementLog (ή None).
        self.log = log
        self.gate = gate
        self.chimes = chimes
        self.clock = clock
        self.timer = timer
        self._lock = threading.Lock()
        self._phase = PHASE_IDLE
        self._timer = None
        self._end_until = 0.0
        self._voice = True          # False όσο είναι ενεργή η σίγαση μικροφώνου
        #: Σενάρια: director.scenario_runner.ScenarioRunner. Όσο τρέχει σενάριο η ανακοίνωση
        #: γίνεται χωρίς ήχους έναρξης/λήξης και το σενάριο χαμηλώνει/συνεχίζει/κάνει παύση.
        self.runner = None
        self._scenario = False

    @property
    def phase(self) -> str:
        with self._lock:
            if self._phase == PHASE_END and self.clock() >= self._end_until:
                self._phase = PHASE_IDLE
            return self._phase

    @property
    def remaining(self) -> float:
        """Δευτερόλεπτα μέχρι να τελειώσει ο ήχος λήξης (0 αλλού)."""
        with self._lock:
            if self._phase != PHASE_END:
                return 0.0
            return max(0.0, self._end_until - self.clock())

    def start(self, rooms: set[str] | None, text: dict | None = None, *,
              scenario_mode: str | None = None) -> None:
        """``text``: Α4, ``{"text": …, "mode": "with"|"end"}`` ή None (χωρίς κείμενο).

        ``scenario_mode``: όσο τρέχει σενάριο, η επιλογή του διαλόγου (duck/same/pause)·
        χωρίς κείμενο και χωρίς ήχους έναρξης/λήξης (απόφαση χρήστη 8/12/2026)."""
        if self.phase != PHASE_IDLE:
            return
        runner = self.runner
        scenario = runner is not None and runner.active
        if scenario:
            text = None
        frames = []
        if text and text.get("text"):
            frames = encode_text_frames(text["text"], text["mode"])  # ValueError πριν από τα άλλα
        self.controls.start(rooms)          # ValueError: τίποτα δεν άλλαξε
        broadcaster = getattr(self.controls, "broadcaster", None)
        if broadcaster is not None and frames:
            # Πριν από τον ήχο έναρξης, ως ΕΝΑ στοιχείο της ουράς κάθε Client: η ουρά πετά τα
            # παλαιότερα όταν γεμίσει, και 5.000 χαρακτήρες είναι ~22 frames.
            broadcaster.send_selected(b"".join(frames))
        self._log_begin(rooms, broadcaster, text if frames else None)
        seconds = 0.0
        with self._lock:
            self._scenario = scenario
        if runner is not None:
            runner.live_announcement = True     # ο προγραμματισμός περιμένει (απόφαση 3)
        if scenario:
            runner.announcement_started(scenario_mode or "duck")
        elif self.chimes is not None:
            try:
                seconds = self.chimes.start()
            except Exception as exc:  # noqa: BLE001 — χωρίς ήχο η ανακοίνωση γίνεται κανονικά
                _console(f"[Ήχοι] Χωρίς ήχο έναρξης: {exc}")
                seconds = 0.0
        with self._lock:
            self._phase = PHASE_START
        if seconds <= 0:
            self._voice_on(None)
            return
        timer = self.timer(seconds, lambda: self._voice_on(timer))
        with self._lock:
            self._timer = timer
        timer.start()

    def _log_begin(self, rooms, broadcaster, text) -> None:
        if self.log is None:
            return
        try:
            if rooms is None:
                snapshot = broadcaster.clients_snapshot() if broadcaster is not None else []
                targets = {room for _, room in snapshot}
            else:
                targets = set(rooms)
            self.log.begin(targets, all_rooms=rooms is None,
                           text=(text or {}).get("text", ""), mode=(text or {}).get("mode", ""))
        except Exception as exc:  # noqa: BLE001 — η καταγραφή δεν σταματά την ανακοίνωση
            _console(f"[Καταγραφές] {exc}")

    def _log_end(self) -> None:
        if self.log is None:
            return
        try:
            self.log.end()
        except Exception as exc:  # noqa: BLE001
            _console(f"[Καταγραφές] {exc}")

    def _voice_on(self, timer) -> None:
        with self._lock:
            if self._phase != PHASE_START or (timer is not None and timer is not self._timer):
                return
            self._phase, self._timer = PHASE_LIVE, None
            if self._voice:
                self.gate.open()

    def set_voice(self, enabled: bool) -> None:
        """Σίγαση/άρση σίγασης: η φωνή περνά μόνο στη φάση «live»."""
        with self._lock:
            self._voice = enabled
            if self._phase == PHASE_LIVE:
                if enabled:
                    self.gate.open()
                else:
                    self.gate.close()

    def stop(self) -> None:
        """Idempotent· ασφαλής και κατά το κλείσιμο."""
        with self._lock:
            phase = self._phase
            if phase == PHASE_END and self.clock() >= self._end_until:
                phase = PHASE_IDLE
            timer, self._timer = self._timer, None
            if phase in (PHASE_START, PHASE_LIVE):
                self._phase = PHASE_IDLE
        if timer is not None:
            timer.cancel()
        # Πρώτα κλείνει η πύλη: κανένα PCM μετά τη λήξη.
        self.gate.close()
        seconds = 0.0
        with self._lock:
            scenario, self._scenario = self._scenario, False
        if phase == PHASE_LIVE and self.chimes is not None and not scenario:
            try:
                seconds = self.chimes.end()    # πριν από το STREAM_STOP: ακόμη επιλεγμένοι
            except Exception as exc:  # noqa: BLE001
                _console(f"[Ήχοι] Χωρίς ήχο λήξης: {exc}")
        self.controls.stop()
        if self.runner is not None:
            self.runner.live_announcement = False
        if scenario and self.runner is not None:
            self.runner.announcement_ended()
        if phase in (PHASE_START, PHASE_LIVE):
            self._log_end()
        if phase == PHASE_START and self.chimes is not None:
            self.chimes.cancel()
        if seconds > 0:
            with self._lock:
                self._phase, self._end_until = PHASE_END, self.clock() + seconds

    def shutdown(self) -> None:
        with self._lock:
            timer, self._timer = self._timer, None
            phase, self._phase = self._phase, PHASE_IDLE
        if phase in (PHASE_START, PHASE_LIVE):
            self._log_end()
        if timer is not None:
            timer.cancel()
        self.gate.close()
        self.controls.stop()
        if self.chimes is not None and self.chimes.player is not None:
            self.chimes.player.stop()
