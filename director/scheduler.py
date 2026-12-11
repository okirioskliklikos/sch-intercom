"""Προγραμματισμένα σενάρια (docs/scenarios.md §8).

- Έλεγχος ανά 1 s· ένα **συμβάν** = (σενάριο, ημερομηνία, ώρα).
- Ανοχή 15 s: συμβάν που «πέρασε» όσο ο Manager δεν έτρεχε ή ο υπολογιστής ήταν σε αναστολή
  εκτελείται μόνο αν δεν πέρασαν 15 s· αλλιώς παράλειψη και καταγραφή (μόνο όσα έπρεπε να
  γίνουν από τον προηγούμενο έλεγχο και μετά· στην εκκίνηση, μόνο τα τελευταία 15 s).
- Τα συμβάντα που έγιναν (ή παραλείφθηκαν) φυλάγονται στο ``scenarios/fired.json`` 7 ημέρες,
  ώστε να μη διπλοτρέξουν ακόμη και αν το ρολόι γυρίσει πίσω.
- Δεν τρέχει: εκτός ημερών, εκτός «Ισχύει», σε τσεκαρισμένη εξαίρεση, σε παύση.
- Όσο τρέχει άλλο σενάριο: παράλειψη και καταγραφή (απόφαση 2). Όσο γίνεται ζωντανή
  ανακοίνωση: περιμένει έως 60 s να τελειώσει, μετά παράλειψη (απόφαση 3).
- Μόνο ο Κύριος που εξυπηρετεί εκτελεί (ο runner αρνείται αλλιώς): τότε παράλειψη χωρίς
  καταγραφή στις Καταγραφές (μόνο στην κονσόλα).
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import threading

from shared import scenario as sc

FIRED_FILE = "fired.json"
TOLERANCE = 15.0
ANNOUNCEMENT_WAIT = 60.0
KEEP_DAYS = 7
CHECK_SECONDS = 1.0

REASON_LATE = "Ο Manager δεν ήταν ενεργός την ώρα του (πέρασαν πάνω από 15 s)"
REASON_BUSY = "Έτρεχε ήδη άλλο σενάριο"
REASON_ANNOUNCEMENT = "Γινόταν ζωντανή ανακοίνωση για πάνω από 60 s"


def runs_on(scenario: dict, day: date, exceptions: dict[str, dict]) -> bool:
    """Τρέχει το προγραμματισμένο σενάριο αυτή την ημέρα; (ημέρες, Ισχύει, εξαιρέσεις, παύση)"""
    if scenario.get("mode") != "scheduled":
        return False
    schedule = scenario.get("schedule") or {}
    if day.weekday() not in schedule.get("days", []):
        return False
    paused = schedule.get("paused")
    if paused == "forever" or (paused and date.fromisoformat(paused) >= day):
        return False
    if schedule.get("from") and day < sc.parse_full_date(schedule["from"]):
        return False
    if schedule.get("to") and day > sc.parse_full_date(schedule["to"]):
        return False
    for exception_id in schedule.get("exceptions", []):
        entry = exceptions.get(exception_id)
        if entry is not None and sc.in_day_month_range(day, entry["from"], entry.get("to")):
            return False
    return True


def events_between(scenarios: list[dict], exceptions: list[dict], start: datetime,
                   end: datetime) -> list[tuple[datetime, dict, str]]:
    """Συμβάντα με ώρα στο (start, end], ταξινομημένα: (στιγμή, σενάριο, κλειδί)."""
    by_id = {entry["id"]: entry for entry in exceptions}
    out = []
    day = start.date()
    while day <= end.date():
        for scenario in scenarios:
            if not runs_on(scenario, day, by_id):
                continue
            for text in scenario["schedule"].get("times", []):
                hour, minute = (int(part) for part in text.split(":"))
                moment = datetime(day.year, day.month, day.day, hour, minute)
                if start < moment <= end:
                    out.append((moment, scenario, f"{scenario['id']}|{day.isoformat()}|{text}"))
        day += timedelta(days=1)
    out.sort(key=lambda item: (item[0], item[1]["name"]))
    return out


PAUSE_AUTOMATIC = "Παύση αυτόματων σεναρίων"
RESUME_AUTOMATIC = "Συνέχιση αυτόματων σεναρίων"


class AutomaticSchedule:
    """Τοπική γενική παύση για τη διάρκεια λειτουργίας του Manager."""

    def __init__(self):
        self.lock = threading.Lock()
        self.paused = False
        self.resumed_at: datetime | None = None

    def toggle(self, now: Callable[[], datetime] = datetime.now) -> None:
        with self.lock:
            self.paused = not self.paused
            if not self.paused:
                self.resumed_at = now()

    def allows(self, moment: datetime) -> bool:
        # Καλείται κάτω από το ίδιο κλείδωμα με την αυτόματη εκκίνηση.
        return not self.paused and (self.resumed_at is None or moment > self.resumed_at)


class ScenarioScheduler:
    """``runner``: director.scenario_runner.ScenarioRunner (start/active/live_announcement/history).
    ``now``: ρολόι τοίχου (datetime.now), ``monotonic`` για το νήμα."""

    def __init__(self, store, runner, *, folder: Path | None = None,
                 now: Callable[[], datetime] = datetime.now,
                 log: Callable[[str], None] = lambda s: print(s, flush=True),
                 thread: bool = True, automatic: AutomaticSchedule | None = None):
        self.store = store
        self.runner = runner
        self.automatic = automatic if automatic is not None else AutomaticSchedule()
        self.now = now
        self.log = log
        self.path = Path(folder or store.folder) / FIRED_FILE
        self._lock = threading.Lock()
        self._fired: dict[str, str] = self._load()
        self._last: datetime | None = None
        #: Συμβάντα που περιμένουν να τελειώσει ζωντανή ανακοίνωση: (στιγμή, σενάριο, κλειδί).
        self.waiting: list[tuple[datetime, dict, str]] = []
        self._stop = threading.Event()
        self._thread = None
        if thread:
            self._thread = threading.Thread(target=self._loop, daemon=True,
                                            name="scenario-scheduler")
            self._thread.start()

    # -- αρχείο ---------------------------------------------------------------------------
    def _load(self) -> dict[str, str]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return {str(k): str(v) for k, v in data.get("fired", {}).items()}
        except (OSError, ValueError, AttributeError):
            return {}

    def _save(self) -> None:
        cutoff = (self.now().date() - timedelta(days=KEEP_DAYS)).isoformat()
        self._fired = {k: v for k, v in self._fired.items() if k.split("|")[1] >= cutoff}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_name(FIRED_FILE + f".{os.getpid()}.tmp")
            temp.write_text(json.dumps({"fired": self._fired}, ensure_ascii=False, indent=1),
                            encoding="utf-8")
            os.replace(temp, self.path)
        except OSError as exc:
            self.log(f"[Προγραμματισμός] Δεν γράφτηκε το {FIRED_FILE}: {exc}")

    def fired(self, key: str) -> str | None:
        with self._lock:
            return self._fired.get(key)

    def _mark(self, key: str, how: str) -> None:
        with self._lock:
            self._fired[key] = how
            self._save()

    # -- έλεγχος --------------------------------------------------------------------------
    def poll(self) -> None:
        now = self.now()
        last = self._last if self._last is not None else now - timedelta(seconds=TOLERANCE)
        if now < last:                      # το ρολόι γύρισε πίσω: τα fired προστατεύουν
            last = now - timedelta(seconds=TOLERANCE)
        self._last = now
        doc = self.store.doc()
        due = events_between(doc["scenarios"], doc["exceptions"], last, now)
        for moment, scenario, key in due:
            if self.fired(key) is not None:
                continue
            if not self.automatic.allows(moment):
                self._mark(key, "cancelled")
                continue
            if (now - moment).total_seconds() > TOLERANCE:
                self._skip(scenario, key, REASON_LATE)
                continue
            self._try(moment, scenario, key, now)
        for item in list(self.waiting):
            moment, scenario, key = item
            # Πρώτα το όριο των 60 s: αλλιώς ανακοίνωση που τελείωσε μεταξύ δύο ελέγχων (ή μετά
            # από αναστολή του υπολογιστή) ξεκινά το σενάριο αργότερα από το όριο.
            if not self.automatic.allows(moment):
                self.waiting.remove(item)
                self._mark(key, "cancelled")
            elif (now - moment).total_seconds() > ANNOUNCEMENT_WAIT:
                self.waiting.remove(item)
                self._skip(scenario, key, REASON_ANNOUNCEMENT)
            elif not getattr(self.runner, "live_announcement", False):
                self.waiting.remove(item)
                current = self._still_due(doc, moment, scenario, key)
                if current is not None:
                    self._start(current, key, moment)

    def _still_due(self, doc: dict, moment: datetime, scenario: dict, key: str) -> dict | None:
        """Συμβάν από την ουρά αναμονής: ισχύει ακόμη με τα **τρέχοντα** δεδομένα; Όσο
        περίμενε, το σενάριο μπορεί να μπήκε σε παύση, να άλλαξε ώρες/ημέρες/εξαιρέσεις, να
        έγινε χειροκίνητο ή να διαγράφηκε. Τότε δεν εκτελείται (χωρίς καταγραφή στις
        Καταγραφές: δεν είναι παράλειψη, ο χρήστης το ακύρωσε)."""
        current = next((s for s in doc["scenarios"] if s["id"] == scenario["id"]), None)
        by_id = {entry["id"]: entry for entry in doc["exceptions"]}
        text = moment.strftime("%H:%M")
        if current is not None and runs_on(current, moment.date(), by_id) and \
                text in current["schedule"].get("times", []):
            return current
        self._mark(key, "cancelled")
        self.log(f"[Προγραμματισμός] «{scenario['name']}» δεν εκτελείται: άλλαξε ή μπήκε σε "
                 "παύση όσο περίμενε να τελειώσει η ανακοίνωση.")
        return None

    def _try(self, moment: datetime, scenario: dict, key: str, now: datetime) -> None:
        if getattr(self.runner, "live_announcement", False):
            if all(item[2] != key for item in self.waiting):
                self.log(f"[Προγραμματισμός] «{scenario['name']}» περιμένει να τελειώσει η "
                         "ανακοίνωση.")
                self.waiting.append((moment, scenario, key))
            return
        self._start(scenario, key, moment)

    def _start(self, scenario: dict, key: str, moment: datetime) -> None:
        with self.automatic.lock:
            if not self.automatic.allows(moment):
                self._mark(key, "cancelled")
                return
            self._start_allowed(scenario, key)

    def _start_allowed(self, scenario: dict, key: str) -> None:
        from director.scenario_runner import RunnerError
        if self.runner.active:
            self._skip(scenario, key, REASON_BUSY)
            return
        try:
            self.runner.start(scenario["id"], source="schedule")
        except RunnerError as exc:
            # Εφεδρικός ή χωρίς εξυπηρέτηση: δεν είναι «παράλειψη» του σεναρίου.
            self.log(f"[Προγραμματισμός] «{scenario['name']}» δεν εκτελέστηκε: {exc}")
            self._mark(key, "not-serving")
            return
        self.log(f"[Προγραμματισμός] Έναρξη «{scenario['name']}».")
        self._mark(key, "run")

    def _skip(self, scenario: dict, key: str, reason: str) -> None:
        self._mark(key, "skipped")
        self.log(f"[Προγραμματισμός] Παράλειψη «{scenario['name']}»: {reason}.")
        history = getattr(self.runner, "history", None)
        if history is not None:
            try:
                history.scenario_skipped(scenario["name"], scenario.get("rooms"), reason)
            except Exception as exc:  # noqa: BLE001
                self.log(f"[Καταγραφές] {exc}")

    # -- επόμενα (για τη διεπαφή) ---------------------------------------------------------
    def next_event(self, scenario_id: str, *, days: int = 8) -> datetime | None:
        if self.automatic.paused:
            return None
        now = self.now()
        doc = self.store.doc()
        scenarios = [s for s in doc["scenarios"] if s["id"] == scenario_id]
        found = events_between(scenarios, doc["exceptions"], now, now + timedelta(days=days))
        return found[0][0] if found else None

    def _loop(self) -> None:
        while not self._stop.wait(CHECK_SECONDS):
            try:
                self.poll()
            except Exception as exc:  # noqa: BLE001
                self.log(f"[Προγραμματισμός] Σφάλμα: {exc}")

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)


__all__ = ["ScenarioScheduler", "events_between", "runs_on", "TOLERANCE"]
