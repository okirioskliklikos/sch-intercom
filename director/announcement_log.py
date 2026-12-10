"""Καταγραφές του Director: ζωντανές ανακοινώσεις (Α4), χωρίς Qt.

Αρχείο ``<δεδομένα Manager>/logs/announcements.jsonl``, μία γραμμή JSON ανά ανακοίνωση::

    {"v": 1, "id": "…", "kind": "live", "start": 1764665884.1, "end": 1764666016.4,
     "rooms": ["Α1", "Β2"], "all": false, "text": "…", "mode": "with"}

- Γράφεται στην έναρξη (χωρίς ``end``) και ξαναγράφεται στη λήξη, ώστε να μένει ίχνος και αν
  ο Director κλείσει απότομα. Τέτοια εγγραφή κλείνει στην επόμενη φόρτωση με
  ``"interrupted": true`` (διάρκεια άγνωστη, «—»), ώστε να μη φαίνεται για πάντα «σε εξέλιξη».
- Κρατιούνται :data:`KEEP_DAYS` ημέρες (12 μήνες, απόφαση χρήστη 2/12/2026)· τα παλαιότερα
  σβήνονται στη φόρτωση.
- Ο χρήστης σβήνει όποια θέλει, μία-μία (``delete``)· δεν σβήνονται από το Ιστορικό των Clients.
- Μπαίνει στο backup (ενότητα ``logs``).
- ``mode`` κρατιέται αλλά δεν δείχνεται (απόφαση χρήστη 2/12/2026).
- Επεκτάσιμο: άλλα είδη (``kind``) αργότερα· άγνωστα πεδία διατηρούνται.
- ``kind: "pc"`` (απόφαση χρήστη 3/12/2026): γεγονότα υπολογιστών στην ίδια λίστα, χωρίς
  κατηγορίες· αυτόματες εγκρίσεις, αιτήσεις αλλαγής, ανακλήσεις::

    {"v": 1, "id": "…", "kind": "pc", "start": …, "end": …, "event": "approved",
     "via": "code", "client_id": "…", "ref": "…", "room": "Α1", "name": "PC",
     "hostname": "DESKTOP-1", "ip": "192.168.1.5", "origin_room": "", "origin_name": ""}

  ``event``: ``approved`` (``via`` code/clone/reset), ``change`` (``to_room``/``to_name``,
  ``state`` pending/approved/denied), ``revoked`` (``new_code``). ``ref`` = το id της κάρτας
  στις «Αιτήσεις» (αλλαγή: το client_id, αυτόματη έγκριση: το id της καταγραφής).
- ``kind: "confirm"`` (επιβεβαίωση ακρόασης, docs/katagrafes.md §7.1)::

    {"v": 1, "id": "…", "kind": "confirm", "start": …, "end": …, "question": "…",
     "rooms": ["Α1", "Β2"], "undelivered": ["Γ1"], "answers": {"Α1": {"t": …, "pc": "Board1"}}}

  ``rooms`` = όσες ρωτήθηκαν (είχαν συνδεδεμένο υπολογιστή), ``undelivered`` = επιλεγμένες
  χωρίς κανέναν υπολογιστή. Γράφεται στην αποστολή και ξαναγράφεται στο τέλος των 2 λεπτών.
"""
from __future__ import annotations

from shared.room_names import room_title, short_room
from collections.abc import Callable
import json
import os
from pathlib import Path
import secrets
import threading
import time

FOLDER = "logs"
FILE = "announcements.jsonl"
VERSION = 1
KIND_LIVE = "live"
KIND_PC = "pc"
KIND_SCENARIO = "scenario"
KIND_CONFIRM = "confirm"
EVENT_APPROVED = "approved"
EVENT_CHANGE = "change"
EVENT_REVOKED = "revoked"
PC_FIELDS = ("event", "via", "client_id", "ref", "room", "name", "hostname", "ip",
             "origin_room", "origin_name", "to_room", "to_name", "state")
KEEP_DAYS = 365
TITLE = "Ανακοινώσεις"
PERIOD = "Τελευταίοι 12 μήνες"
NO_TEXT = "Ζωντανή ανακοίνωση χωρίς κείμενο"
EMPTY = "Καμία καταγραφή τους τελευταίους 12 μήνες"


def logs_dir(data_dir: Path) -> Path:
    return Path(data_dir) / FOLDER


def log_path(data_dir: Path) -> Path:
    return logs_dir(data_dir) / FILE


def _valid(entry) -> bool:
    return isinstance(entry, dict) and isinstance(entry.get("id"), str) \
        and isinstance(entry.get("start"), (int, float)) and not isinstance(entry.get("start"), bool)


class AnnouncementLog:
    def __init__(self, path: Path, *, clock: Callable[[], float] = time.time,
                 days: int = KEEP_DAYS):
        self.path = Path(path)
        self.clock = clock
        self.days = days
        self._lock = threading.Lock()
        self.entries: list[dict] = []
        self.current: dict | None = None
        self.scenarios: dict[str, dict] = {}     # σενάρια σε εξέλιξη (run → εγγραφή)
        #: Αυξάνει σε κάθε αλλαγή· το GUI ξαναζωγραφίζει μόνο όταν αλλάξει.
        self.revision = 0

    # --- αρχείο -------------------------------------------------------------------------
    def load(self) -> "AnnouncementLog":
        """Διαβάζει το αρχείο· σβήνει ό,τι είναι παλαιότερο από 12 μήνες ή χαλασμένο."""
        entries, dropped = [], 0
        cutoff = self.clock() - self.days * 86400
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError):
            lines = []
        seen: dict[str, int] = {}
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                dropped += 1
                continue
            if not _valid(entry) or entry["start"] < cutoff:
                dropped += 1
                continue
            if entry["id"] in seen:            # νεότερη εγγραφή της ίδιας ανακοίνωσης
                entries[seen[entry["id"]]] = entry
                dropped += 1
                continue
            seen[entry["id"]] = len(entries)
            entries.append(entry)
        for entry in entries:
            end = entry.get("end")
            if not isinstance(end, (int, float)) or isinstance(end, bool):
                # Δεν έκλεισε (απότομο κλείσιμο του Director): όχι «σε εξέλιξη» για πάντα.
                entry["end"] = entry["start"]
                entry["interrupted"] = True
                dropped += 1
        with self._lock:
            self.entries = sorted(entries, key=lambda item: item["start"])
            self.revision += 1
        if dropped:
            self._rewrite()
        return self

    def _rewrite(self) -> None:
        with self._lock:
            text = "".join(json.dumps(entry, ensure_ascii=False) + "\n" for entry in self.entries)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_name(self.path.name + ".tmp")
            temp.write_text(text, encoding="utf-8")
            os.replace(temp, self.path)
        except OSError as exc:
            print(f"[Καταγραφές] Δεν αποθηκεύτηκαν: {exc}", flush=True)

    def _append(self, entry: dict) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as stream:
                stream.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError as exc:
            print(f"[Καταγραφές] Δεν αποθηκεύτηκε η ανακοίνωση: {exc}", flush=True)

    # --- ανακοίνωση ---------------------------------------------------------------------
    def begin(self, rooms, *, all_rooms: bool, text: str = "", mode: str = "") -> dict:
        entry = {"v": VERSION, "id": secrets.token_hex(6), "kind": KIND_LIVE,
                 "start": self.clock(), "rooms": sorted(str(room) for room in rooms),
                 "all": bool(all_rooms)}
        if text:
            entry["text"] = text
            entry["mode"] = mode
        with self._lock:
            if self.current is not None:          # δεν έκλεισε η προηγούμενη (σφάλμα)
                self.current["end"] = max(self.current["start"], entry["start"])
            self.current = entry
            self.entries.append(entry)
            self.revision += 1
        self._append(entry)
        return dict(entry)

    def end(self) -> dict | None:
        with self._lock:
            entry, self.current = self.current, None
            if entry is None:
                return None
            entry["end"] = max(entry["start"], self.clock())
            self.revision += 1
        # Η αρχική γραμμή (χωρίς end) αντικαθίσταται· το load κρατά έτσι κι αλλιώς τη νεότερη.
        self._rewrite()
        return dict(entry)

    # --- υπολογιστές (απόφαση χρήστη 3/12/2026) --------------------------------------
    def computer(self, event: str, **fields) -> dict:
        """Γεγονός υπολογιστή (στιγμιαίο: ``end`` = ``start``)."""
        now = self.clock()
        entry = {"v": VERSION, "id": secrets.token_hex(6), "kind": KIND_PC, "start": now,
                 "end": now, "event": event}
        for key in PC_FIELDS[1:]:
            value = fields.get(key)
            if value not in (None, ""):
                entry[key] = str(value)
        if fields.get("new_code"):
            entry["new_code"] = True
        if isinstance(fields.get("created"), (int, float)):
            entry["created"] = float(fields["created"])
        with self._lock:
            self.entries.append(entry)
            self.revision += 1
        self._append(entry)
        return dict(entry)

    # --- σενάρια (docs/scenarios.md §5.2) ------------------------------------------------
    def scenario_begin(self, run: str, name: str, rooms, source: str = "manual") -> dict:
        """``kind: "scenario"``: όνομα, αίθουσες (None = όλες), πώς ξεκίνησε (manual/schedule/
        quick)· στη λήξη ``how`` = done/stopped. Ίδια λογική με τις ανακοινώσεις (γράφεται στην
        αρχή, ξαναγράφεται στο τέλος)."""
        entry = {"v": VERSION, "id": run, "kind": KIND_SCENARIO, "start": self.clock(),
                 "name": str(name), "rooms": sorted(str(r) for r in (rooms or [])),
                 "all": rooms is None, "source": source}
        with self._lock:
            self.scenarios[run] = entry
            self.entries.append(entry)
            self.revision += 1
        self._append(entry)
        return dict(entry)

    def scenario_end(self, run: str, how: str, *, reached=None) -> dict | None:
        """``reached``: αίθουσες όπου έφτασε πράγματι η εντολή (None = άγνωστο, παλιές
        εγγραφές)."""
        with self._lock:
            entry = self.scenarios.pop(run, None)
            if entry is None:
                return None
            entry["end"] = max(entry["start"], self.clock())
            entry["how"] = how
            if reached is not None:
                entry["reached"] = sorted(str(r) for r in reached)
            self.revision += 1
        self._rewrite()
        return dict(entry)

    def scenario_skipped(self, name: str, rooms, reason: str) -> dict:
        """Προγραμματισμένο σενάριο που δεν έτρεξε (π.χ. εκτός ανοχής 15 s)."""
        now = self.clock()
        entry = {"v": VERSION, "id": secrets.token_hex(6), "kind": KIND_SCENARIO,
                 "start": now, "end": now, "name": str(name),
                 "rooms": sorted(str(r) for r in (rooms or [])), "all": rooms is None,
                 "source": "schedule", "how": "skipped", "reason": str(reason)}
        with self._lock:
            self.entries.append(entry)
            self.revision += 1
        self._append(entry)
        return dict(entry)

    # --- επιβεβαίωση ακρόασης (docs/katagrafes.md §7.1) -----------------------------------
    def confirm_begin(self, ident: str, *, question: str, rooms, undelivered=(),
                      start: float | None = None) -> dict:
        entry = {"v": VERSION, "id": ident, "kind": KIND_CONFIRM,
                 "start": self.clock() if start is None else float(start),
                 "question": str(question), "rooms": sorted(str(r) for r in rooms),
                 "undelivered": sorted(str(r) for r in undelivered), "answers": {}}
        with self._lock:
            self.entries.append(entry)
            self.revision += 1
        self._append(entry)
        return dict(entry)

    def confirm_end(self, ident: str, *, answers: dict, end: float | None = None) -> bool:
        with self._lock:
            entry = next((item for item in self.entries
                          if item.get("id") == ident and item.get("kind") == KIND_CONFIRM), None)
            if entry is None:
                return False
            entry["answers"] = {str(room): {"t": float(value.get("t", 0)),
                                            "pc": str(value.get("pc", ""))}
                                for room, value in answers.items()}
            entry["end"] = max(entry["start"], self.clock() if end is None else float(end))
            self.revision += 1
        self._rewrite()
        return True

    def change_decided(self, client_id: str, created: float, state: str) -> bool:
        """Η αίτηση αλλαγής απαντήθηκε: ενημερώνεται η γραμμή της (ίδια ``created``)."""
        with self._lock:
            found = [entry for entry in self.entries
                     if entry.get("kind") == KIND_PC and entry.get("event") == EVENT_CHANGE
                     and entry.get("client_id") == client_id
                     and abs(float(entry.get("created", -1)) - created) < 1e-3]
            for entry in found:
                entry["state"] = state
            if found:
                self.revision += 1
        if found:
            self._rewrite()
        return bool(found)

    def delete(self, ident: str) -> bool:
        with self._lock:
            before = len(self.entries)
            running = list(self.scenarios.values())
            self.entries = [entry for entry in self.entries
                            if entry.get("id") != ident or entry is self.current
                            or any(entry is r for r in running)]
            changed = len(self.entries) != before
            if changed:
                self.revision += 1
        if changed:
            self._rewrite()
        return changed

    def all(self) -> list[dict]:
        with self._lock:
            return [dict(entry) for entry in self.entries]


# --- εμφάνιση (χωρίς Qt) --------------------------------------------------------------------
WEEKDAYS = ("Δευτέρα", "Τρίτη", "Τετάρτη", "Πέμπτη", "Παρασκευή", "Σάββατο", "Κυριακή")
WEEKDAYS_GEN = ("Δευτέρας", "Τρίτης", "Τετάρτης", "Πέμπτης", "Παρασκευής", "Σαββάτου",
                "Κυριακής")


def _day_index(when: float) -> int:
    moment = time.localtime(when)
    return int(time.mktime((moment.tm_year, moment.tm_mon, moment.tm_mday, 12, 0, 0, 0, 0,
                            -1)) // 86400)


def day_heading(when: float, *, now: float | None = None) -> str:
    now = time.time() if now is None else now
    moment = time.localtime(when)
    date = f"{WEEKDAYS[moment.tm_wday]} {moment.tm_mday}/{moment.tm_mon}"
    if time.localtime(now).tm_year != moment.tm_year:
        date += f"/{moment.tm_year}"
    diff = _day_index(now) - _day_index(when)
    if diff == 0:
        return f"Σήμερα, {date}"
    if diff == 1:
        return f"Χθες, {date}"
    return date


def duration_text(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    if seconds >= 3600:
        return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"
    return f"{seconds // 60}:{seconds % 60:02d}"


ALL_ROOMS = "Όλες οι αίθουσες"
ALL_COUNT = "Όλες"


def rooms_text(entry: dict) -> str:
    """Γραμμή αιθουσών κάτω από ανοιχτή γραμμή: «Γ1, Γ2» ή «Όλες οι αίθουσες» (απόφαση 28)."""
    rooms = [str(room) for room in entry.get("rooms") or []]
    if entry.get("all"):
        return ALL_ROOMS
    # Τρέχουσα σχολική χρονιά: «Γ1» αντί για «C2627-Γ1» (ui-style «Σύντομη αίθουσα»).
    # Σειρά της σελίδας «Αίθουσες» (director/room_order.py), όχι αλφαβητική.
    from director.room_order import sort_rooms
    return ", ".join(short_room(room) for room in sort_rooms(rooms)) if rooms else "—"


def rooms_count(entry: dict) -> str:
    """Στήλη πριν από τη διάρκεια: «Όλες» / «1 αίθουσα» / «6 αίθουσες» (απόφαση 28)."""
    if entry.get("all"):
        return ALL_COUNT
    count = len(entry.get("rooms") or [])
    if not count:
        return ""
    return "1 αίθουσα" if count == 1 else f"{count} αίθουσες"


def groups(entries: list[dict], *, now: float | None = None,
           pending: Callable[[str, float], bool] | None = None) -> list[dict]:
    """Ανά ημέρα, νεότερες πρώτα: [{"day", "rows": [{id, kind, time, rooms, text, preview,
    duration, live}]}]. ``pending(client_id, created)``: αν η αίτηση αλλαγής περιμένει
    ακόμα (αλλιώς μια αναπάντητη δείχνεται «χωρίς απάντηση»)."""
    now = time.time() if now is None else now
    result: list[dict] = []
    for entry in sorted(entries, key=lambda item: item["start"], reverse=True):
        heading = day_heading(entry["start"], now=now)
        if not result or result[-1]["day"] != heading:
            result.append({"day": heading, "rows": []})
        if entry.get("kind") == KIND_PC:
            result[-1]["rows"].append(pc_row(entry, pending=pending))
            continue
        if entry.get("kind") == KIND_SCENARIO:
            result[-1]["rows"].append(scenario_row(entry))
            continue
        if entry.get("kind") == KIND_CONFIRM:
            result[-1]["rows"].append(confirm_row(entry))
            continue
        live = not isinstance(entry.get("end"), (int, float))
        text = str(entry.get("text") or "")
        result[-1]["rows"].append({
            "id": entry["id"],
            "time": time.strftime("%H:%M", time.localtime(entry["start"])),
            "rooms": rooms_text(entry),
            "count": rooms_count(entry),
            "text": text,
            # Μία γραμμή στη λίστα: οι παράγραφοι ενώνονται με κενό («…» το βάζει το GUI).
            "preview": " ".join(part.strip() for part in text.split("\n") if part.strip())
            if text else NO_TEXT,
            "duration": "" if live else ("—" if entry.get("interrupted")
                                         else duration_text(entry["end"] - entry["start"])),
            "live": live,
            "kind": KIND_LIVE,
        })
    return result


def _title(room: str, name: str) -> str:
    return room_title(room, name) if room else (name or "—")


CHANGE_STATES = {"approved": "εγκρίθηκε", "denied": "απορρίφθηκε",
                 "pending": "εκκρεμεί", "expired": "χωρίς απάντηση"}


def pc_text(entry: dict, *, pending: Callable[[str, float], bool] | None = None) -> tuple[str, str]:
    """(κείμενο, κατάσταση αίτησης ή "") μιας γραμμής υπολογιστή."""
    event = entry.get("event")
    parts: list[str] = []
    state = ""
    if event == EVENT_APPROVED:
        parts.append("Εγκρίθηκε αυτόματα")
        origin = _title(entry.get("origin_room", ""), entry.get("origin_name", ""))
        via = entry.get("via") or "code"
        parts.append({"clone": f"κλώνος του {origin}",
                      "reset": f"νέα ταυτότητα του {origin}"}.get(via, "κωδικός εγκατάστασης"))
    elif event == EVENT_CHANGE:
        parts.append(f"Αίτηση αλλαγής σε {_title(entry.get('to_room', ''), entry.get('to_name', ''))}")
        state = entry.get("state") or "pending"
        if state == "pending" and pending is not None and \
                not pending(entry.get("client_id", ""), float(entry.get("created", 0))):
            state = "expired"
        parts.append(CHANGE_STATES.get(state, state))
    elif event == EVENT_REVOKED:
        parts.append("Ανακλήθηκε")
        if entry.get("new_code"):
            parts.append("νέος κωδικός εγκατάστασης")
    else:
        parts.append(str(event or "—"))
    for key in ("hostname", "ip"):
        if entry.get(key):
            parts.append(entry[key])
    return " · ".join(parts), state


def pc_row(entry: dict, *, pending: Callable[[str, float], bool] | None = None) -> dict:
    text, state = pc_text(entry, pending=pending)
    return {"id": entry["id"], "kind": KIND_PC, "event": entry.get("event", ""),
            "via": entry.get("via", ""),
            "time": time.strftime("%H:%M", time.localtime(entry["start"])),
            "rooms": _title(entry.get("room", ""), entry.get("name", "")),
            "count": "", "text": text, "preview": text, "state": state, "duration": "",
            "live": False,
            "ref": entry.get("ref", ""), "client_id": entry.get("client_id", "")}


SCENARIO_SOURCES = {"schedule": "προγραμματισμένο", "quick": "γρήγορο κουμπί"}
SCENARIO_ENDS = {"done": "ολοκληρώθηκε", "stopped": "διακόπηκε", "skipped": "δεν εκτελέστηκε"}
#: Εκτέλεση που δεν έφτασε σε κανέναν υπολογιστή (εύρημα review 10/12/2026): αντί για
#: «ολοκληρώθηκε» (κίτρινο εικονίδιο στις Καταγραφές).
UNREACHED = "δεν έφτασε σε κανέναν υπολογιστή"
NOT_REACHED = "δεν έφτασε"


def scenario_unreached(entry: dict) -> bool:
    return entry.get("how") in ("done", "stopped") and entry.get("reached") == []


def scenario_missed(entry: dict) -> list[str]:
    """Αίθουσες-αποδέκτες (όχι «Όλες») όπου δεν έφτασε η εντολή."""
    reached = entry.get("reached")
    if reached is None or entry.get("all") or not reached:
        return []
    return [room for room in entry.get("rooms") or [] if room not in reached]


def scenario_text(entry: dict) -> str:
    """«Σενάριο: Άσκηση σεισμού · γρήγορο κουμπί · διακόπηκε» (μία γραμμή στις Καταγραφές)."""
    parts = [f"Σενάριο: {entry.get('name', '')}"]
    if entry.get("source") in SCENARIO_SOURCES:
        parts.append(SCENARIO_SOURCES[entry["source"]])
    how = entry.get("how")
    if scenario_unreached(entry):
        if how == "stopped":
            parts.append(SCENARIO_ENDS[how])
        parts.append(UNREACHED)
    elif how in SCENARIO_ENDS:
        parts.append(SCENARIO_ENDS[how])
        missed = len(scenario_missed(entry))
        if missed:
            parts.append(f"{NOT_REACHED} σε " + ("1 αίθουσα" if missed == 1
                                                  else f"{missed} αίθουσες"))
    if how == "skipped" and entry.get("reason"):
        parts.append(str(entry["reason"]))
    return " · ".join(parts)


def scenario_row(entry: dict) -> dict:
    live = not isinstance(entry.get("end"), (int, float))
    text = scenario_text(entry)
    skipped = entry.get("how") == "skipped"
    rooms = rooms_text(entry)
    missed = scenario_missed(entry)
    if missed:
        rooms += f" · {NOT_REACHED}: " + ", ".join(_short_rooms(missed))
    return {"id": entry["id"], "kind": KIND_SCENARIO,
            "time": time.strftime("%H:%M", time.localtime(entry["start"])),
            "rooms": rooms, "count": rooms_count(entry), "text": "",
            "preview": text, "live": live, "warn": scenario_unreached(entry) or bool(missed),
            "duration": "" if live or skipped else duration_text(entry["end"] - entry["start"])}


CONFIRM_TITLE = "Επιβεβαίωση ακρόασης"
CONFIRM_LABELS = ("Ερώτηση", "Ναι", "Χωρίς απάντηση", "Δεν παραδόθηκε")


def _short_rooms(rooms) -> list[str]:
    from director.room_order import sort_rooms
    return [short_room(room) for room in sort_rooms([str(room) for room in rooms])]


def confirm_text(entry: dict) -> tuple[int, int]:
    """(πόσες απάντησαν «Ναι», πόσες ρωτήθηκαν)."""
    rooms = entry.get("rooms") or []
    answers = entry.get("answers") or {}
    return sum(1 for room in rooms if room in answers), len(rooms)


def confirm_row(entry: dict) -> dict:
    """«Επιβεβαίωση ακρόασης: άκουσαν την ανακοίνωση 14/17 αίθουσες»· κλικ → λεπτομέρειες."""
    live = not isinstance(entry.get("end"), (int, float))
    yes, total = confirm_text(entry)
    rooms = list(entry.get("rooms") or [])
    answers = entry.get("answers") or {}
    asked = len(rooms) + len(entry.get("undelivered") or [])
    sent = time.strftime("%H:%M", time.localtime(entry["start"]))
    details = [(CONFIRM_LABELS[0], f"{entry.get('question', '')} · στάλθηκε {sent}")]
    said_yes = [room for room in rooms if room in answers]
    if said_yes:
        details.append((f"{CONFIRM_LABELS[1]} ({len(said_yes)})",
                        ", ".join(_short_rooms(said_yes))))
    silent = [room for room in rooms if room not in answers]
    if silent and not live:
        details.append((f"{CONFIRM_LABELS[2]} ({len(silent)})", ", ".join(_short_rooms(silent))))
    undelivered = list(entry.get("undelivered") or [])
    if undelivered:
        details.append((f"{CONFIRM_LABELS[3]} ({len(undelivered)})",
                        ", ".join(_short_rooms(undelivered))
                        + " · κανένας υπολογιστής συνδεδεμένος"))
    summary = f"{CONFIRM_TITLE}: άκουσαν την ανακοίνωση {yes}/{total} αίθουσες"
    return {"id": entry["id"], "kind": KIND_CONFIRM,
            "time": sent, "rooms": "", "count": (f"{asked} αίθουσες" if asked != 1
                                                 else "1 αίθουσα"),
            "text": "", "preview": summary, "yes": yes, "total": total,
            "details": details, "live": live,
            "duration": "" if live else ("—" if entry.get("interrupted")
                                         else duration_text(entry["end"] - entry["start"]))}


def delete_day(entry: dict) -> str:
    """«Τετάρτης 2/12, 10:58» (γενική), για τον διάλογο διαγραφής."""
    moment = time.localtime(entry["start"])
    return (f"{WEEKDAYS_GEN[moment.tm_wday]} {moment.tm_mday}/{moment.tm_mon}, "
            f"{time.strftime('%H:%M', moment)}")


def delete_prompt(entry: dict) -> str:
    what = {KIND_SCENARIO: "η εκτέλεση σεναρίου",
            KIND_CONFIRM: "η επιβεβαίωση ακρόασης"}.get(entry.get("kind"), "η ανακοίνωση")
    return f"Να διαγραφεί {what} της {delete_day(entry)};"


def short_preview(text: str, limit: int = 90) -> str:
    """Η αρχή του κειμένου σε μία γραμμή (διάλογος διαγραφής)."""
    flat = " ".join(part.strip() for part in str(text).split("\n") if part.strip())
    return flat if len(flat) <= limit else flat[:limit - 1].rstrip() + "…"


__all__ = ["AnnouncementLog", "CONFIRM_TITLE", "EMPTY", "KIND_CONFIRM", "KIND_PC", "KIND_SCENARIO",
           "confirm_row", "scenario_row", "scenario_text", "pc_row", "pc_text", "NO_TEXT", "PERIOD", "TITLE", "delete_day", "delete_prompt",
           "short_preview",
           "groups", "log_path", "logs_dir", "rooms_text"]
