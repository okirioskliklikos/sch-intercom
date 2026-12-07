"""Ένταση ανακοινώσεων στους Clients (απόφαση χρήστη 06–07/12/2026).

Ορίζεται **μόνο** κεντρικά, στις Ρυθμίσεις → Ήχοι του Manager (slider 40–100% ανά 5%,
προεπιλογή 95%). Ο Manager τη στέλνει σε κάθε σύνδεση και σε κάθε αλλαγή
(``MESSAGE_ANNOUNCEMENT_VOLUME``)· ο Client κρατά την τελευταία τιμή τοπικά και την
εφαρμόζει από την επόμενη ανακοίνωση. Οι άλλες εφαρμογές σιγούν πάντα κατά την ανακοίνωση
(δεν υπάρχει διακόπτης).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

DEFAULT = 95
MINIMUM = 40
MAXIMUM = 100
STEP = 5
#: Αρχείο του Client, δίπλα στο client.json.
CLIENT_FILE = "announcement-volume.json"


def valid(value) -> bool:
    return type(value) is int and MINIMUM <= value <= MAXIMUM


def check(value) -> int:
    if not valid(value):
        raise ValueError(f"Η ένταση ανακοινώσεων πρέπει να είναι ακέραιος {MINIMUM}–{MAXIMUM}%")
    return value


def snap(value: int) -> int:
    """Στο πλησιέστερο βήμα του slider, μέσα στα όρια."""
    value = int(round(value / STEP) * STEP)
    return max(MINIMUM, min(MAXIMUM, value))


def encode_payload(value: int) -> bytes:
    return json.dumps({"volume": check(value)}, separators=(",", ":")).encode("ascii")


def decode_payload(payload: bytes) -> int:
    try:
        data = json.loads(payload.decode("ascii"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Invalid volume message") from exc
    if not isinstance(data, dict) or set(data) != {"volume"}:
        raise ValueError("Invalid volume message")
    return check(data["volume"])


class ClientVolume:
    """Client: η τελευταία ένταση που έστειλε ο Manager (προεπιλογή 95% πριν μάθει κάποια).

    ``fixed``: μόνο για τις αυτόματες δοκιμές (κρυφό ``--announcement-volume``)· τότε ο
    Manager δεν την αλλάζει.
    """

    def __init__(self, path: Path | None, *, fixed: int | None = None):
        self.path = Path(path) if path is not None else None
        self.fixed = fixed
        self.value = fixed if fixed is not None else self._load()

    def _load(self) -> int:
        if self.path is None:
            return DEFAULT
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return check(data["volume"])
        except (OSError, ValueError, KeyError, TypeError):
            return DEFAULT

    def set(self, value: int) -> bool:
        """Νέα τιμή από τον Manager· True αν άλλαξε. Η αποθήκευση δεν σταματά ποτέ τον Client."""
        value = check(value)
        if self.fixed is not None or value == self.value:
            return False
        self.value = value
        if self.path is not None:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                temp = self.path.with_name(self.path.name + ".tmp")
                temp.write_text(json.dumps({"volume": value}), encoding="utf-8")
                os.replace(temp, self.path)
            except OSError as exc:
                print(f"[ήχος] Δεν αποθηκεύτηκε η ένταση ανακοινώσεων: {exc}", flush=True)
        return True
