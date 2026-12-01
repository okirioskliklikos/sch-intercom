"""Ήχοι ανακοινώσεων (Ζωντανή ανακοίνωση Α1): ρόλοι, προκαθορισμένοι ήχοι, μορφή λίστας.

Τρεις ρόλοι: έναρξη, λήξη (παίζουν πάντα στην αρχή και στο τέλος κάθε ζωντανής ανακοίνωσης,
από το Α2) και συναγερμός (μόνο από τα μελλοντικά Σενάρια). Οι προκαθορισμένοι ήχοι είναι
συνθετικοί (tools/make_default_sounds.py) και έρχονται με την εγκατάσταση σε Manager και
Client, στον φάκελο ``shared/sounds/``. Δικός μας ήχος = αρχείο MP3 που ο Manager στέλνει
ολόκληρο σε κάθε Client (όχι ροή), με έλεγχο SHA-256.

Η «λίστα ήχων» (manifest) που στέλνει ο Manager στη σύνδεση ήχου:
``{"start": {"sha256": ..., "size": ...}, "end": {...}, "alarm": {...}}``.
"""
from __future__ import annotations

from functools import lru_cache
import hashlib
from pathlib import Path
import re

ROLES = ("start", "end", "alarm")
ROLE_TITLES = {"start": "Έναρξη ανακοίνωσης", "end": "Λήξη ανακοίνωσης",
               "alarm": "Συναγερμός"}
DEFAULT_LABELS = {"start": "Ντιν-ντον", "end": "Ντον-ντιν", "alarm": "Σειρήνα"}
#: Μέγιστη διάρκεια ανά ρόλο σε δευτερόλεπτα (εγκεκριμένη πρόταση Α1).
MAX_SECONDS = {"start": 15, "end": 15, "alarm": 60}
#: Μέγιστο μέγεθος δικού μας MP3 (χωρά τρία στο κρυπτογραφημένο backup).
MAX_BYTES = 2 * 1024 * 1024
ASSETS = Path(__file__).resolve().parent / "sounds"
_HASH = re.compile(r"^[0-9a-f]{64}$")


def default_path(role: str) -> Path:
    if role not in ROLES:
        raise ValueError(f"Άγνωστος ήχος: {role}")
    return ASSETS / f"{role}.mp3"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@lru_cache(maxsize=None)
def default_entry(role: str) -> dict:
    """{sha256, size} του προκαθορισμένου ήχου (μία ανάγνωση ανά διεργασία)."""
    path = default_path(role)
    return {"sha256": sha256_file(path), "size": path.stat().st_size}


def default_hashes() -> dict[str, Path]:
    """SHA-256 → αρχείο, για όλους τους προκαθορισμένους ήχους."""
    return {default_entry(role)["sha256"]: default_path(role) for role in ROLES}


def is_hash(value) -> bool:
    return isinstance(value, str) and bool(_HASH.fullmatch(value))


def check_manifest(data) -> dict:
    """Ελέγχει τη λίστα ήχων· επιστρέφει αντίγραφο μόνο με τα γνωστά πεδία.

    Άγνωστος ρόλος (νεότερος Manager) αγνοείται, ώστε να μη χρειάζεται νέο πρωτόκολλο.
    """
    if not isinstance(data, dict):
        raise ValueError("Άκυρη λίστα ήχων")
    result = {}
    for role, entry in data.items():
        if role not in ROLES:
            continue
        if (not isinstance(entry, dict) or not is_hash(entry.get("sha256"))
                or type(entry.get("size")) is not int or not 0 < entry["size"] <= MAX_BYTES):
            raise ValueError(f"Άκυρη εγγραφή ήχου: {role}")
        result[role] = {"sha256": entry["sha256"], "size": entry["size"]}
    return result


def duration_text(seconds: float) -> str:
    """3.2 → «0:03» (όπως στο mockup)."""
    total = int(round(seconds))
    return f"{total // 60}:{total % 60:02d}"
