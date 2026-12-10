"""Σειρά αιθουσών (χωρίς Qt): αυτόματη ή χειροκίνητη, ίδια σε όλες τις σελίδες.

Αποφάσεις χρήστη 9–10/12/2026 (mockup ``seira-aithouson`` v1):

* Η σειρά ορίζεται ΜΟΝΟ στη σελίδα «Αίθουσες» και ισχύει παντού (Κεντρική,
  Καταγραφές, Σενάρια, ειδοποιήσεις).
* **Αυτόματη:** πρώτα τα τμήματα Α, Β, Γ, Δ, Ε, Στ με φυσική αρίθμηση (Γ2 πριν από Γ10)·
  το πρόθεμα χρονιάς «C2627-» δεν μετρά. Αίθουσα προηγούμενης χρονιάς (π.χ. «C2526-Γ1»)
  μπαίνει αμέσως μετά την αντίστοιχη της τρέχουσας. Μετά οι υπόλοιπες αλφαβητικά
  (χωρίς τόνους, πεζά-κεφαλαία ίδια, φυσική αρίθμηση).
* **Χειροκίνητη:** λίστα ονομάτων στο ``room-order.json`` δίπλα στο μητρώο (και στο
  backup, ενότητα ``room_order``)· ΟΧΙ στο υπογεγραμμένο μητρώο. Νέα αίθουσα μπαίνει
  εκεί που θα έμπαινε στην αυτόματη σειρά (όχι στο τέλος). Μετονομασία κρατά τη θέση·
  συγχώνευση κρατά τη θέση της αίθουσας-στόχου. Λίστα ίδια με την αυτόματη = αυτόματη
  (το αρχείο σβήνεται).

Η ενεργή σειρά της εφαρμογής ορίζεται μία φορά με `activate` (GuiRuntime)· χωρίς αυτήν
ισχύει η αυτόματη. Οι σελίδες καλούν `sort_rooms`.
"""
from __future__ import annotations

import json
import os
import re
import threading
import unicodedata
from collections.abc import Iterable
from pathlib import Path

from shared.room_names import PATTERN as YEAR_PATTERN, school_year

ORDER_FILE = "room-order.json"
SCHEMA = 1
#: Σειρά τμημάτων· «στ» πρώτο στον έλεγχο ώστε να μη διαβαστεί ως «σ».
SECTIONS = ("α", "β", "γ", "δ", "ε", "στ")
#: Λατινικά που μοιάζουν με ελληνικά (π.χ. «A1» πληκτρολογημένο με λατινικό A).
_LOOKALIKE = str.maketrans({"a": "α", "b": "β", "e": "ε"})
_SECTION = re.compile(r"^(στ|α|β|γ|δ|ε)(?=$|[\s\-_.]*\d)[\s\-_.]*(\d*)(.*)$", re.DOTALL)
_DIGITS = re.compile(r"(\d+)")


def _plain(text: str) -> str:
    """Πεζά χωρίς τόνους/διαλυτικά (σύγκριση «Αίθουσα» = «αιθουσα»)."""
    decomposed = unicodedata.normalize("NFD", str(text).casefold())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).strip()


def _natural(text: str) -> tuple:
    """Φυσική σειρά: «Εργαστήριο 2» πριν από «Εργαστήριο 10»."""
    parts = _DIGITS.split(_plain(text))
    return tuple((0, int(part), "") if part.isdigit() else (1, 0, part)
                 for part in parts if part != "")


def auto_key(room: str, year: str | None = None) -> tuple:
    """Κλειδί αυτόματης σειράς."""
    year = year or school_year()
    name, year_rank = str(room), (0, "")
    match = YEAR_PATTERN.match(name)
    if match and match.group(2).strip():
        name = match.group(2)
        # Τρέχουσα χρονιά πρώτη, μετά οι άλλες από τη νεότερη στην παλαιότερη.
        year_rank = (0, "") if match.group(1) == year else (1, f"{9999 - int(match.group(1)):04d}")
    plain = _plain(name)
    section = _SECTION.match(plain) or _SECTION.match(plain.translate(_LOOKALIKE))
    if section:
        letters, number, rest = section.groups()
        return (0, SECTIONS.index(letters), int(number) if number else 0, _natural(rest),
                year_rank, _natural(room), str(room))
    return (1, 0, 0, _natural(name), year_rank, _natural(room), str(room))


def auto_order(rooms: Iterable[str], year: str | None = None) -> list[str]:
    year = year or school_year()
    return sorted(dict.fromkeys(str(r) for r in rooms), key=lambda r: auto_key(r, year))


def merge(rooms: Iterable[str], manual: list[str] | None, year: str | None = None) -> list[str]:
    """Τελική σειρά των ``rooms``: χειροκίνητη λίστα + νέες αίθουσες στη θέση τους.

    Ονόματα της λίστας που δεν υπάρχουν πια αγνοούνται. Κάθε νέα αίθουσα μπαίνει αμέσως
    μετά την αίθουσα που την προηγείται στην αυτόματη σειρά (ή πρώτη, αν δεν υπάρχει).
    """
    auto = auto_order(rooms, year)
    if not manual:
        return auto
    present = set(auto)
    result = [r for r in dict.fromkeys(manual) if r in present]
    placed = set(result)
    for index, room in enumerate(auto):
        if room in placed:
            continue
        position = 0
        for previous in reversed(auto[:index]):
            if previous in placed:
                position = result.index(previous) + 1
                break
        result.insert(position, room)
        placed.add(room)
    return result


class RoomOrderStore:
    """Η χειροκίνητη σειρά στον δίσκο (``None`` = αυτόματη)."""

    def __init__(self, path: Path | str | None):
        self.path = Path(path) if path is not None else None
        self._lock = threading.Lock()
        self._manual: list[str] | None = self._load()

    def _load(self) -> list[str] | None:
        if self.path is None or not self.path.exists():
            return None
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        rooms = doc.get("rooms") if isinstance(doc, dict) else None
        if not isinstance(rooms, list) or not all(isinstance(r, str) for r in rooms):
            return None
        return list(dict.fromkeys(rooms)) or None

    def reload(self) -> None:
        with self._lock:
            self._manual = self._load()

    @property
    def manual(self) -> list[str] | None:
        with self._lock:
            return list(self._manual) if self._manual else None

    def is_manual(self, rooms: Iterable[str] | None = None) -> bool:
        """Χειροκίνητη; Με ``rooms``: μόνο αν η τελική σειρά τους διαφέρει από την αυτόματη."""
        manual = self.manual
        if manual is None:
            return False
        if rooms is None:
            return True
        rooms = list(rooms)
        return merge(rooms, manual) != auto_order(rooms)

    def sort(self, rooms: Iterable[str]) -> list[str]:
        return merge(rooms, self.manual)

    def save(self, order: list[str] | None, rooms: Iterable[str] | None = None) -> None:
        """Αποθήκευση· ``None`` ή λίστα ίδια με την αυτόματη (των ``rooms``) = αυτόματη."""
        order = list(dict.fromkeys(order)) if order else None
        if order is not None and order == auto_order(rooms if rooms is not None else order):
            order = None
        with self._lock:
            self._manual = order
            self._write(order)

    def rename(self, old: str, new: str) -> None:
        """Μετονομασία αίθουσας: ίδια θέση· αν το νέο όνομα υπάρχει ήδη (συγχώνευση),
        κρατιέται η θέση του και φεύγει το παλιό."""
        with self._lock:
            if not self._manual or old not in self._manual or old == new:
                return
            order = list(self._manual)
            if new in order:
                order.remove(old)
            else:
                order[order.index(old)] = new
            self._manual = order
            self._write(order)

    def _write(self, order: list[str] | None) -> None:
        if self.path is None:
            return
        if order is None:
            self.path.unlink(missing_ok=True)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_name(self.path.name + ".tmp")
        temp.write_text(json.dumps({"schema": SCHEMA, "rooms": order}, ensure_ascii=False,
                                   indent=2) + "\n", encoding="utf-8")
        os.replace(temp, self.path)


def order_path(registry_file: Path | str) -> Path:
    """room-order.json δίπλα στο μητρώο (π.χ. ~/.school-intercom/room-order.json)."""
    return Path(registry_file).with_name(ORDER_FILE)


_active: RoomOrderStore | None = None


def activate(store: RoomOrderStore | None) -> None:
    """Η σειρά που ακολουθούν όλες οι σελίδες της εφαρμογής (None = αυτόματη)."""
    global _active
    _active = store


def active() -> RoomOrderStore | None:
    return _active


def sort_rooms(rooms: Iterable[str]) -> list[str]:
    """Αίθουσες στη σειρά της σελίδας «Αίθουσες» (ενεργή χειροκίνητη ή αυτόματη)."""
    store = _active
    return store.sort(rooms) if store is not None else auto_order(rooms)


def position_key(rooms: Iterable[str]):
    """Συνάρτηση-κλειδί (θέση στη σειρά) για ταξινόμηση εγγραφών ανά αίθουσα."""
    positions = {room: index for index, room in enumerate(sort_rooms(rooms))}
    return lambda room: positions.get(room, len(positions))


__all__ = ["ORDER_FILE", "RoomOrderStore", "activate", "active", "auto_key", "auto_order",
           "merge", "order_path", "position_key", "sort_rooms"]
