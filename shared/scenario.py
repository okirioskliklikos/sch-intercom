"""Σενάρια: μοντέλο, έλεγχος και χρονοδιάγραμμα (docs/scenarios.md §2).

Χωρίς Qt και χωρίς δίκτυο: το ίδιο χρονοδιάγραμμα υπολογίζουν ο Manager (εκτέλεση, βιβλιοθήκη,
επεξεργαστής, Ζωντανή προβολή), ο Client (αναπαραγωγή) και η Προεπισκόπηση.

Σενάριο = dict με ``id, name, rooms, mode, color, schedule, steps``. Βήμα = dict με ``id, type,
start, delay`` και τα πεδία του είδους του. Οι «φάσεις» (αυτό που ο χρήστης βλέπει ως «Βήμα 2/5»)
και τα τμήματα (χωρισμένα από τη «Χειροκίνητη συνέχεια») βγαίνουν από το ``timeline()``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import re
import secrets
from datetime import date

# --- είδη βημάτων ----------------------------------------------------------------------------
CHIME_STEPS = {"chime_start": "start", "chime_end": "end", "alarm": "alarm"}
AUDIO_STEPS = ("chime_start", "chime_end", "alarm", "audio")
VISUAL_STEPS = ("text", "image", "anim", "spectrum")
INSTANT_STEPS = ("clear", "step_end", "manual")
#: Γραμμές που κλείνουν το τρέχον βήμα (φάση).
STEP_BREAKS = ("step_end", "manual")
STEP_TYPES = ("chime_start", "chime_end", "alarm", "audio", "text", "image", "anim",
              "spectrum", "clear", "wait", "step_end", "manual")
#: Είδος αρχείου που χρειάζεται κάθε βήμα με αρχείο.
FILE_KINDS = {"audio": "audio", "image": "image", "anim": "anim"}
STARTS = ("run", "after", "with")
MODES = ("manual", "scheduled")
COLORS = ("orange", "red", "blue", "green")
HALIGNS = ("left", "center", "right")
VALIGNS = ("top", "middle", "bottom")

TYPE_LABELS = {
    "chime_start": "Ήχος έναρξης", "chime_end": "Ήχος λήξης", "alarm": "Συναγερμός",
    "audio": "Αρχείο ήχου", "text": "Κείμενο", "image": "Εικόνα",
    "anim": "Κινούμενη εικόνα", "spectrum": "Εφέ φάσματος",
    "clear": "Καθαρισμός περιοχής", "wait": "Αναμονή", "step_end": "Τέλος βήματος",
    "manual": "Χειροκίνητη συνέχεια",
}
START_LABELS = {"run": "Με την εκτέλεση", "after": "Μετά το προηγούμενο",
                "with": "Μαζί με το προηγούμενο"}
#: Από το Βήμα 2 και μετά το «run» μετρά από την αρχή του βήματος.
START_LABELS_LATER = {**START_LABELS, "run": "Με την αρχή του βήματος"}
DAY_SHORT = ("Δε", "Τρ", "Τε", "Πε", "Πα", "Σα", "Κυ")
DAY_ABBR = ("Δευ", "Τρι", "Τετ", "Πεμ", "Παρ", "Σαβ", "Κυρ")
ROW_NAMES = ("Πάνω", "Κέντρο", "Κάτω")
COL_NAMES = ("Αριστερά", "Κέντρο", "Δεξιά")

MAX_NAME = 80
MAX_TITLE = 120
MAX_TEXT = 1000
MAX_STEPS = 200
MAX_DELAY = 3600.0
MAX_WAIT = 86400
MAX_HIDE = 86400
MAX_TIMES = 48
TEXT_SIZE = (70, 250, 100)
IMAGE_SIZE = (10, 100, 100)
FULL_AREA = [0, 0, 2, 2]
#: Εφέ φάσματος (απόφαση 15/12/2026, PR 124): ο Manager το «ψήνει» σε WebM σε loop
#: (director.spectrum_video) από τα χρώματα και την ένταση· οι Clients το παίζουν όπως κάθε WebM.
SPECTRUM_PALETTES = ("violet", "alarm", "custom")
SPECTRUM_PALETTE_LABELS = {"violet": "Βιολετί", "alarm": "Κόκκινο-πορτοκαλί",
                           "custom": "Δικό σας χρώμα"}
SPECTRUM_INTENSITIES = ("low", "mid", "high")
SPECTRUM_INTENSITY_LABELS = {"low": "Χαμηλή", "mid": "Μεσαία", "high": "Υψηλή"}
#: Αλλάζει όταν αλλάζει η εμφάνιση του βίντεο: τα παλιά ξαναφτιάχνονται αυτόματα.
SPECTRUM_VERSION = 1
_COLOR = re.compile(r"^#[0-9a-f]{6}$")
_HEX16 = re.compile(r"^[0-9a-f]{16}$")
_HEX8 = re.compile(r"^[0-9a-f]{8}$")
_HASH = re.compile(r"^[0-9a-f]{64}$")
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_DAY_MONTH = re.compile(r"^(\d{2})/(\d{2})$")
_FULL_DATE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")


class ScenarioError(ValueError):
    """Άκυρο σενάριο· το μήνυμα είναι για τον χρήστη."""


def new_id(length: int = 16) -> str:
    return secrets.token_hex(length // 2)


def canonical(data) -> bytes:
    return json.dumps(data, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def digest(data) -> str:
    return hashlib.sha256(canonical(data)).hexdigest()


def is_hash(value) -> bool:
    return isinstance(value, str) and bool(_HASH.fullmatch(value))


# --- ημερομηνίες χωρίς έτος (εξαιρέσεις) και με έτος («Ισχύει») ----------------------------
def parse_day_month(text: str) -> tuple[int, int]:
    match = _DAY_MONTH.fullmatch(text or "")
    if not match:
        raise ScenarioError(f"Μη έγκυρη ημερομηνία «{text}» (ΗΗ/ΜΜ).")
    day, month = int(match[1]), int(match[2])
    try:
        date(2024, month, day)          # δίσεκτο: δέχεται 29/02
    except ValueError:
        raise ScenarioError(f"Μη έγκυρη ημερομηνία «{text}».") from None
    return day, month


def parse_full_date(text: str) -> date:
    match = _FULL_DATE.fullmatch(text or "")
    if not match:
        raise ScenarioError(f"Μη έγκυρη ημερομηνία «{text}» (ΗΗ/ΜΜ/ΕΕΕΕ).")
    try:
        return date(int(match[3]), int(match[2]), int(match[1]))
    except ValueError:
        raise ScenarioError(f"Μη έγκυρη ημερομηνία «{text}».") from None


def in_day_month_range(day: date, start: str, end: str) -> bool:
    """Εξαίρεση ΗΗ/ΜΜ – ΗΗ/ΜΜ κάθε χρονιάς· ``start > end`` περνά την αλλαγή χρονιάς."""
    sd, sm = parse_day_month(start)
    ed, em = parse_day_month(end or start)
    value, low, high = (day.month, day.day), (sm, sd), (em, ed)
    if low <= high:
        return low <= value <= high
    return value >= low or value <= high


# --- έλεγχος ---------------------------------------------------------------------------------
def _number(value, low: float, high: float, what: str, *, integer: bool = False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        raise ScenarioError(f"Μη έγκυρη τιμή: {what}.")
    if integer and int(value) != value:
        raise ScenarioError(f"Μη έγκυρη τιμή: {what}.")
    if not low <= value <= high:
        raise ScenarioError(f"{what}: επιτρέπεται από {low:g} έως {high:g}.")
    return int(value) if integer else round(float(value), 1)


def _text(value, limit: int, what: str, *, empty: bool = False) -> str:
    if not isinstance(value, str):
        raise ScenarioError(f"Μη έγκυρο κείμενο: {what}.")
    value = value.strip()
    if not value and not empty:
        raise ScenarioError(f"Συμπληρώστε: {what}.")
    if len(value) > limit:
        raise ScenarioError(f"{what}: έως {limit} χαρακτήρες.")
    if any(ord(ch) < 32 and ch not in "\n\t" for ch in value):
        raise ScenarioError(f"Μη έγκυροι χαρακτήρες: {what}.")
    return value


def check_area(value, *, allow_none: bool = False):
    if value is None and allow_none:
        return None
    if not isinstance(value, (list, tuple)) or len(value) != 4 or any(
            isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 2 for v in value):
        raise ScenarioError("Μη έγκυρη περιοχή οθόνης.")
    r0, c0, r1, c1 = value
    return [min(r0, r1), min(c0, c1), max(r0, r1), max(c0, c1)]


def check_step(step, files: dict | None = None) -> dict:
    """Ελεγμένο αντίγραφο βήματος. ``files``: γνωστά αρχεία (sha256 → εγγραφή) ή None."""
    if not isinstance(step, dict):
        raise ScenarioError("Μη έγκυρο βήμα.")
    kind = step.get("type")
    if kind not in STEP_TYPES:
        raise ScenarioError(f"Άγνωστο είδος βήματος: {kind}")
    sid = step.get("id")
    out = {"id": sid if isinstance(sid, str) and _HEX8.fullmatch(sid) else new_id(8),
           "type": kind,
           "start": step.get("start", "after"),
           "delay": _number(step.get("delay", 0), 0, MAX_DELAY, "Καθυστέρηση")}
    if out["start"] not in STARTS:
        raise ScenarioError("Μη έγκυρη «Έναρξη» βήματος.")
    if kind in FILE_KINDS:
        sha = step.get("file")
        if not is_hash(sha):
            raise ScenarioError(f"{TYPE_LABELS[kind]}: λείπει το αρχείο.")
        if files is not None:
            entry = files.get(sha)
            if entry is None:
                raise ScenarioError(f"{TYPE_LABELS[kind]}: λείπει το αρχείο.")
            if entry.get("kind") != FILE_KINDS[kind]:
                raise ScenarioError(f"{TYPE_LABELS[kind]}: λάθος είδος αρχείου.")
        out["file"] = sha
        out["title"] = _text(step.get("title", ""), MAX_TITLE, "Τίτλος", empty=True)
    if kind == "text":
        out["text"] = _text(step.get("text", ""), MAX_TEXT, "Κείμενο")
    if kind in VISUAL_STEPS:
        out["area"] = check_area(step.get("area", FULL_AREA))
        out["halign"] = step.get("halign", "center")
        out["valign"] = step.get("valign", "middle")
        if out["halign"] not in HALIGNS or out["valign"] not in VALIGNS:
            raise ScenarioError("Μη έγκυρη στοίχιση.")
        low, high, default = TEXT_SIZE if kind == "text" else IMAGE_SIZE
        out["size"] = _number(step.get("size", default), low, high, "Μέγεθος", integer=True)
        hide = step.get("hide")
        out["hide"] = None if hide is None else _number(hide, 1, MAX_HIDE, "Σβήνει μετά από")
    if kind == "spectrum":
        out.update(check_spectrum(step))
        sha = step.get("file")
        if sha is not None:
            # Το βίντεο που έφτιαξε ο Manager (μπαίνει/βγαίνει αυτόματα, ScenarioStore).
            if not is_hash(sha) or (files is not None and (
                    files.get(sha) is None or files[sha].get("kind") != "anim")):
                raise ScenarioError("Εφέ φάσματος: μη έγκυρο βίντεο.")
            out["file"] = sha
    if kind == "clear":
        out["area"] = check_area(step.get("area"), allow_none=True)
    if kind == "wait":
        out["seconds"] = _number(step.get("seconds", 60), 1, MAX_WAIT, "Αναμονή", integer=True)
    return out


def check_spectrum(step: dict) -> dict:
    """Χρώματα/ένταση του Εφέ φάσματος· παλιά βήματα χωρίς αυτά = Βιολετί, Μεσαία."""
    palette = step.get("palette", "violet")
    intensity = step.get("intensity", "mid")
    if palette not in SPECTRUM_PALETTES or intensity not in SPECTRUM_INTENSITIES:
        raise ScenarioError("Εφέ φάσματος: μη έγκυρα χρώματα ή ένταση.")
    out = {"palette": palette, "intensity": intensity}
    if palette == "custom":
        color = step.get("color")
        color = color.strip().lower() if isinstance(color, str) else ""
        if not _COLOR.fullmatch(color):
            raise ScenarioError("Εφέ φάσματος: διαλέξτε χρώμα.")
        out["color"] = color
    return out


def spectrum_key(step: dict) -> str:
    """Ταυτότητα του βίντεο ενός Εφέ φάσματος: ίδια ρύθμιση → ίδιο αρχείο (π.χ. «s1-alarm-high»,
    «s1-custom-0e7490-mid»)."""
    options = check_spectrum(step)
    color = f"-{options['color'][1:]}" if options["palette"] == "custom" else ""
    return f"s{SPECTRUM_VERSION}-{options['palette']}{color}-{options['intensity']}"


def spectrum_label(step: dict) -> str:
    """«Κόκκινο-πορτοκαλί · Υψηλή» / «#0E7490 · Μεσαία»."""
    options = check_spectrum(step)
    name = (options["color"].upper() if options["palette"] == "custom"
            else SPECTRUM_PALETTE_LABELS[options["palette"]])
    return f"{name} · {SPECTRUM_INTENSITY_LABELS[options['intensity']]}"


def check_schedule(schedule, exception_ids: set[str] | None = None) -> dict:
    if not isinstance(schedule, dict):
        raise ScenarioError("Μη έγκυρος προγραμματισμός.")
    days = schedule.get("days", [0, 1, 2, 3, 4])
    if not isinstance(days, list) or any(isinstance(d, bool) or d not in range(7) for d in days):
        raise ScenarioError("Μη έγκυρες ημέρες.")
    times = schedule.get("times", [])
    if not isinstance(times, list) or any(not isinstance(t, str) or not _TIME.fullmatch(t)
                                          for t in times):
        raise ScenarioError("Μη έγκυρη ώρα (ΩΩ:ΛΛ).")
    if len(times) > MAX_TIMES:
        raise ScenarioError(f"Έως {MAX_TIMES} ώρες.")
    out = {"days": sorted(set(days)), "times": sorted(set(times))}
    for key in ("from", "to"):
        value = schedule.get(key)
        if value is not None:
            parse_full_date(value)
        out[key] = value
    if out["from"] and out["to"] and parse_full_date(out["from"]) > parse_full_date(out["to"]):
        raise ScenarioError("Η ημερομηνία «Ισχύει» έχει αρχή μετά το τέλος.")
    exceptions = schedule.get("exceptions", [])
    if not isinstance(exceptions, list) or any(not isinstance(e, str) for e in exceptions):
        raise ScenarioError("Μη έγκυρες εξαιρέσεις.")
    if exception_ids is not None:
        exceptions = [e for e in exceptions if e in exception_ids]
    out["exceptions"] = sorted(set(exceptions))
    paused = schedule.get("paused")
    if paused not in (None, "forever"):
        try:
            date.fromisoformat(paused)
        except (TypeError, ValueError):
            raise ScenarioError("Μη έγκυρη παύση.") from None
    out["paused"] = paused
    return out


def check_scenario(scenario, files: dict | None = None,
                   exception_ids: set[str] | None = None) -> dict:
    """Ελεγμένο, κανονικοποιημένο αντίγραφο σεναρίου."""
    if not isinstance(scenario, dict):
        raise ScenarioError("Μη έγκυρο σενάριο.")
    sid = scenario.get("id")
    out = {"id": sid if isinstance(sid, str) and _HEX16.fullmatch(sid) else new_id(),
           "name": _text(scenario.get("name", ""), MAX_NAME, "Όνομα")}
    rooms = scenario.get("rooms")
    if rooms is not None:
        if not isinstance(rooms, list) or not rooms or any(
                not isinstance(r, str) or not r.strip() or len(r) > 64 for r in rooms):
            raise ScenarioError("Επιλέξτε τουλάχιστον μία αίθουσα.")
        rooms = sorted(set(r.strip() for r in rooms))
    out["rooms"] = rooms
    mode = scenario.get("mode", "manual")
    if mode not in MODES:
        raise ScenarioError("Μη έγκυρη «Εκτέλεση».")
    out["mode"] = mode
    color = scenario.get("color")
    if color is not None and color not in COLORS:
        raise ScenarioError("Μη έγκυρο χρώμα γρήγορου κουμπιού.")
    out["color"] = color if mode == "manual" else None
    out["schedule"] = (check_schedule(scenario.get("schedule") or {}, exception_ids)
                       if mode == "scheduled" else None)
    steps = scenario.get("steps", [])
    if not isinstance(steps, list):
        raise ScenarioError("Μη έγκυρα βήματα.")
    if len(steps) > MAX_STEPS:
        raise ScenarioError(f"Έως {MAX_STEPS} βήματα.")
    out["steps"] = [check_step(step, files) for step in steps]
    seen = set()
    for step in out["steps"]:
        while step["id"] in seen:
            step["id"] = new_id(8)
        seen.add(step["id"])
    return out


def check_exception(entry) -> dict:
    if not isinstance(entry, dict):
        raise ScenarioError("Μη έγκυρη εξαίρεση.")
    eid = entry.get("id")
    out = {"id": eid if isinstance(eid, str) and _HEX8.fullmatch(eid) else new_id(8)}
    out["from"] = entry.get("from") or ""
    parse_day_month(out["from"])
    to = entry.get("to") or None
    if to is not None:
        parse_day_month(to)
    out["to"] = to
    out["text"] = _text(entry.get("text", ""), MAX_TITLE, "Περιγραφή", empty=True)
    return out


# --- κείμενα για τη διεπαφή ------------------------------------------------------------------
def cell_name(row: int, col: int) -> str:
    if row == 1 and col == 1:
        return "Κέντρο"
    return f"{ROW_NAMES[row]}-{COL_NAMES[col]}"


def overlaps(a, b) -> bool:
    """Δύο ορθογώνια περιοχές ``[r0, c0, r1, c1]`` έχουν κοινό κελί."""
    return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


def area_label(area) -> str:
    if area is None:
        return "Όλες"
    r0, c0, r1, c1 = area
    if (r0, c0) == (r1, c1):
        return cell_name(r0, c0)
    return f"{cell_name(r0, c0)} → {cell_name(r1, c1)}"


def time_text(seconds: float) -> str:
    """75 → «1:15», 3725 → «1:02:05»."""
    total = int(round(max(0.0, seconds)))
    hours, rest = divmod(total, 3600)
    if hours:
        return f"{hours}:{rest // 60:02d}:{rest % 60:02d}"
    return f"{rest // 60}:{rest % 60:02d}"


def steps_text(count: int) -> str:
    return "1 βήμα" if count == 1 else f"{count} βήματα"


def wait_label(seconds: int) -> str:
    minutes, rest = divmod(int(seconds), 60)
    parts = []
    if minutes:
        parts.append("1 λεπτού" if minutes == 1 else f"{minutes} λεπτών")
    if rest or not minutes:
        parts.append("1 δευτερολέπτου" if rest == 1 else f"{rest} δευτερολέπτων")
    return "Αναμονή " + " και ".join(parts)


def step_title(step: dict) -> str:
    """Ο τίτλος της γραμμής βήματος, όπως στα mockups."""
    kind = step["type"]
    if kind == "audio":
        return step.get("title") or TYPE_LABELS[kind]
    if kind in ("image", "anim"):
        title = step.get("title")
        return f"{TYPE_LABELS[kind]}: {title}" if title else TYPE_LABELS[kind]
    if kind == "text":
        return f"Κείμενο: «{' '.join(step.get('text', '').split())}»"
    if kind == "wait":
        return wait_label(step.get("seconds", 0))
    return TYPE_LABELS[kind]


def rooms_text(rooms, short=None) -> str:
    """«Όλες οι αίθουσες» ή «Γ1, Γ2» (``short``: συνάρτηση σύντομου ονόματος αίθουσας)."""
    if rooms is None:
        return "Όλες οι αίθουσες"
    return ", ".join(short(r) if short else r for r in rooms)


def schedule_text(scenario: dict, today: date | None = None) -> str:
    """Στήλη «Προγραμματισμός»: «Χειροκίνητο», «Δευ–Παρ · 3 φορές», «Σε παύση έως 15/12»."""
    if scenario["mode"] == "manual":
        return "Χειροκίνητο"
    schedule = scenario["schedule"]
    paused = schedule.get("paused")
    if paused == "forever":
        return "Σε παύση"
    if paused:
        until = date.fromisoformat(paused)
        if today is None or until >= today:
            return f"Σε παύση έως {until.day:02d}/{until.month:02d}"
    days = schedule["days"]
    if days == [0, 1, 2, 3, 4]:
        day_text = "Δευ–Παρ"
    elif days == list(range(7)):
        day_text = "Κάθε μέρα"
    elif len(days) > 1 and days == list(range(days[0], days[-1] + 1)):
        day_text = f"{DAY_ABBR[days[0]]}–{DAY_ABBR[days[-1]]}"
    else:
        day_text = ", ".join(DAY_ABBR[d] for d in days) or "Καμία ημέρα"
    times = schedule["times"]
    if not times:
        return f"{day_text} · χωρίς ώρα"
    if len(times) == 1:
        return f"{day_text} · {times[0]}"
    return f"{day_text} · {len(times)} φορές"


# --- χρονοδιάγραμμα --------------------------------------------------------------------------
@dataclass
class Row:
    """Μία γραμμή βήματος στο χρονοδιάγραμμα (χρόνοι σε δευτερόλεπτα από την αρχή του τμήματος)."""
    index: int
    step: dict
    segment: int
    start: float
    end: float              # οπτικό που μένει: end == start (open=True)
    phase: int              # 1.. (αυτό που ο χρήστης βλέπει ως «Βήμα N»)
    phase_first: bool       # η γραμμή ανοίγει τη φάση (δείχνει αριθμό στη στήλη #)
    open: bool = False
    duration: float = 0.0
    phase_begin: float = 0.0  # πότε αρχίζει το βήμα της γραμμής (τέλος του προηγούμενου)


@dataclass
class Segment:
    index: int
    rows: list[Row] = field(default_factory=list)
    end: float = 0.0


@dataclass
class Timeline:
    segments: list[Segment]
    phases: int

    @property
    def rows(self) -> list[Row]:
        return [row for segment in self.segments for row in segment.rows]

    @property
    def duration(self) -> float:
        return sum(segment.end for segment in self.segments)

    def phase_at(self, segment: int, position: float) -> int:
        """Η φάση που «παίζει» στη θέση ``position`` του τμήματος (1..)."""
        current = 0
        for seg in self.segments[:segment + 1]:
            for row in seg.rows:
                if seg.index < segment or min(row.start, row.phase_begin) <= position + 1e-6:
                    current = max(current, row.phase)
        return max(1, current) if self.phases else 0

    def phase_title(self, phase: int) -> str:
        rows = [row for row in self.rows if row.phase == phase]
        for row in rows:
            if row.step["type"] not in INSTANT_STEPS:
                return step_title(row.step)
        return step_title(rows[0].step) if rows else ""

    def phase_start(self, phase: int) -> tuple[int, float] | None:
        """(τμήμα, θέση) όπου αρχίζει η φάση."""
        rows = [row for row in self.rows if row.phase == phase]
        if not rows:
            return None
        return rows[0].segment, min(min(row.start, row.phase_begin)
                                    for row in rows if row.segment == rows[0].segment)


def step_duration(step: dict, files: dict, sounds: dict | None = None) -> float | None:
    """Διάρκεια βήματος σε δευτερόλεπτα· None = οπτικό που μένει.

    ``files``: sha256 → εγγραφή με ``seconds`` (ήχος). ``sounds``: ρόλος → δευτερόλεπτα
    (ήχοι έναρξης/λήξης/συναγερμού του Manager)· στον κατάλογο του Client τα βήματα έχουν ήδη
    ``dur``.
    """
    if "dur" in step:
        return step["dur"]
    kind = step["type"]
    if kind in CHIME_STEPS:
        return float((sounds or {}).get(CHIME_STEPS[kind], 0.0))
    if kind == "audio":
        return float(files.get(step.get("file"), {}).get("seconds") or 0.0)
    if kind in VISUAL_STEPS:
        return step.get("hide")
    if kind == "wait":
        return float(step["seconds"])
    return 0.0


def timeline(steps: list[dict], durations: list[float | None]) -> Timeline:
    """Χρονοδιάγραμμα (docs/scenarios.md §2.2).

    Τα βήματα (φάσεις) τα ορίζει ο χρήστης: κάθε «Τέλος βήματος» (και κάθε «Χειροκίνητη
    συνέχεια») κλείνει το τρέχον βήμα. Το επόμενο βήμα αρχίζει όταν τελειώσει ό,τι έπαιζε στο
    προηγούμενο (οπτικό που μένει δεν κρατά).
    """
    segments = [Segment(0)]
    phases = 0
    current = 0                      # αριθμός του ανοιχτού βήματος (0 = κανένα ακόμη)
    closed = True                    # το προηγούμενο βήμα έκλεισε: η επόμενη γραμμή ανοίγει νέο
    prev: Row | None = None          # προηγούμενη γραμμή στο ίδιο βήμα
    phase_begin = 0.0                # αρχή του τρέχοντος βήματος (θέση στο τμήμα)
    phase_end = 0.0                  # τέλος όλων των γραμμών του τρέχοντος βήματος
    group_end = 0.0                  # τέλος της προηγούμενης γραμμής και όσων ήταν «Μαζί»
    for index, (step, duration) in enumerate(zip(steps, durations)):
        segment = segments[-1]
        kind = step["type"]
        breaker = kind in STEP_BREAKS
        if breaker:
            start, phase, first = phase_end, current, False
        else:
            if closed:
                phases += 1
                current, closed, first = phases, False, True
                phase_begin = group_end = phase_end
                prev = None
            else:
                first = False
            mode = step.get("start", "after")
            delay = float(step.get("delay", 0) or 0)
            if mode == "run" or (mode == "with" and prev is None):
                start = phase_begin + delay
            elif mode == "with":
                start = prev.start + delay
            else:
                start = group_end + delay
            phase = current
        is_open = duration is None
        length = 0.0 if (is_open or kind in INSTANT_STEPS) else max(0.0, float(duration))
        row = Row(index, step, segment.index, start, start + length, phase, first,
                  open=is_open, duration=length,
                  phase_begin=start if breaker else phase_begin)
        segment.rows.append(row)
        segment.end = max(segment.end, row.end)
        if breaker:
            closed = True
            if kind == "manual":
                segments.append(Segment(segment.index + 1))
                phase_end = 0.0
            continue
        if mode != "with" or prev is None:
            group_end = row.end
        else:
            group_end = max(group_end, row.end)
        phase_end = max(phase_end, row.end)
        prev = row
    # Χειροκίνητη συνέχεια χωρίς τίποτα μετά (ή μόνο με «Τέλος βήματος»): κανένα κενό τμήμα
    # και καμία «Συνέχεια» για το τίποτα (review PR 136)· οι γραμμές μένουν στο προηγούμενο.
    while len(segments) > 1 and all(row.step["type"] in STEP_BREAKS
                                    for row in segments[-1].rows):
        last = segments.pop()
        previous = segments[-1]
        for row in last.rows:
            row.segment = previous.index
            row.start = row.end = row.phase_begin = previous.end
            previous.rows.append(row)
    return Timeline(segments, phases)


def is_empty(steps: list[dict]) -> bool:
    """Χωρίς καμία ενέργεια (μόνο «Τέλος βήματος» / «Χειροκίνητη συνέχεια»): κενό σενάριο
    («Βήμα 0/0», review PR 136)· δεν εκτελείται."""
    return all(step["type"] in STEP_BREAKS for step in steps)


def scenario_timeline(scenario: dict, files: dict, sounds: dict | None = None) -> Timeline:
    steps = scenario["steps"]
    return timeline(steps, [step_duration(step, files, sounds) for step in steps])


def span_text(row: Row, *, scheduled: bool = False) -> str:
    """Στήλη διαστήματος (αποφάσεις e20–e22): «0:03 → 0:45», «✋ → 0:03», «2:20 →», κενό."""
    step = row.step
    if step["type"] in INSTANT_STEPS or (step.get("start") == "with" and not row.phase_first):
        return ""
    if step.get("start") == "with":
        return ""
    first_of_segment = row.start < 1e-6
    begin = ("🕒" if scheduled and row.segment == 0 else "✋") if first_of_segment \
        else time_text(row.start)
    if row.open:
        return f"{begin} →"
    if step["type"] in VISUAL_STEPS and row.duration == 0:
        return time_text(row.start)
    return f"{begin} → {time_text(row.end)}"
