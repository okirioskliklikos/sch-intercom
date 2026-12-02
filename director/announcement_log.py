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
"""
from __future__ import annotations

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
KEEP_DAYS = 365
TITLE = "Ανακοινώσεις"
PERIOD = "Τελευταίοι 12 μήνες"
NO_TEXT = "Ζωντανή ανακοίνωση χωρίς κείμενο"
EMPTY = "Καμία ανακοίνωση τους τελευταίους 12 μήνες"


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

    def delete(self, ident: str) -> bool:
        with self._lock:
            before = len(self.entries)
            self.entries = [entry for entry in self.entries
                            if entry.get("id") != ident or entry is self.current]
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


def rooms_text(entry: dict) -> str:
    rooms = [str(room) for room in entry.get("rooms") or []]
    if entry.get("all"):
        return f"Όλες ({len(rooms)})" if rooms else "Όλες"
    return ", ".join(rooms) if rooms else "—"


def groups(entries: list[dict], *, now: float | None = None) -> list[dict]:
    """Ανά ημέρα, νεότερες πρώτα: [{"day", "rows": [{id, time, rooms, text, preview,
    duration, live}]}]."""
    now = time.time() if now is None else now
    result: list[dict] = []
    for entry in sorted(entries, key=lambda item: item["start"], reverse=True):
        heading = day_heading(entry["start"], now=now)
        if not result or result[-1]["day"] != heading:
            result.append({"day": heading, "rows": []})
        live = not isinstance(entry.get("end"), (int, float))
        text = str(entry.get("text") or "")
        result[-1]["rows"].append({
            "id": entry["id"],
            "time": time.strftime("%H:%M", time.localtime(entry["start"])),
            "rooms": rooms_text(entry),
            "text": text,
            # Μία γραμμή στη λίστα: οι παράγραφοι ενώνονται με κενό («…» το βάζει το GUI).
            "preview": " ".join(part.strip() for part in text.split("\n") if part.strip())
            if text else NO_TEXT,
            "duration": "" if live else ("—" if entry.get("interrupted")
                                         else duration_text(entry["end"] - entry["start"])),
            "live": live,
        })
    return result


def delete_day(entry: dict) -> str:
    """«Τετάρτης 2/12, 10:58» (γενική), για τον διάλογο διαγραφής."""
    moment = time.localtime(entry["start"])
    return (f"{WEEKDAYS_GEN[moment.tm_wday]} {moment.tm_mday}/{moment.tm_mon}, "
            f"{time.strftime('%H:%M', moment)}")


def delete_prompt(entry: dict) -> str:
    return f"Να διαγραφεί η ανακοίνωση της {delete_day(entry)};"


def short_preview(text: str, limit: int = 90) -> str:
    """Η αρχή του κειμένου σε μία γραμμή (διάλογος διαγραφής)."""
    flat = " ".join(part.strip() for part in str(text).split("\n") if part.strip())
    return flat if len(flat) <= limit else flat[:limit - 1].rstrip() + "…"


__all__ = ["AnnouncementLog", "EMPTY", "NO_TEXT", "PERIOD", "TITLE", "delete_day", "delete_prompt",
           "short_preview",
           "groups", "log_path", "logs_dir", "rooms_text"]
