"""Καταγραφή αυτόματων εγκρίσεων για τις κάρτες «Εγκρίθηκε αυτόματα» (απόφαση χρήστη 2/12/2026).

Κάθε έγκριση χωρίς κλικ (κωδικός εγκατάστασης, κλώνος, «Νέα ταυτότητα») γράφεται στο
``auto-approvals.json`` δίπλα στο μητρώο και φαίνεται στη στήλη «Αιτήσεις» μέχρι ο
διαχειριστής να πατήσει «Εντάξει» (ή «Εντάξει σε όλες»). Δεν είναι μέρος του μητρώου:
δεν υπογράφεται και δεν μπαίνει στο backup.
"""
from __future__ import annotations

import json
from pathlib import Path
import threading
import time
import uuid

from shared.client_registry import _atomic_write

FILE_NAME = "auto-approvals.json"
FILE_VERSION = 1
MAX_RECORDS = 200
FIELDS = ("via", "client_id", "room", "name", "hostname", "ip",
          "origin", "origin_room", "origin_name")


def path_for(registry_file: Path) -> Path:
    return Path(registry_file).with_name(FILE_NAME)


class AutoApprovals:
    def __init__(self, path: Path | None, *, clock=time.time, log=print):
        self.path = Path(path) if path is not None else None
        self.clock = clock
        self.log = log
        self._lock = threading.Lock()
        self._records: list[dict] = []
        self._load()

    def _load(self) -> None:
        if self.path is None:
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, UnicodeError, ValueError) as exc:
            self.log(f"[Εγγραφή] Αγνοήθηκε το {self.path.name}: {exc}")
            return
        if not isinstance(data, dict) or data.get("version") != FILE_VERSION or \
                not isinstance(data.get("records"), list):
            self.log(f"[Εγγραφή] Αγνοήθηκε το {self.path.name} (άγνωστη μορφή)")
            return
        for item in data["records"][-MAX_RECORDS:]:
            if isinstance(item, dict) and isinstance(item.get("id"), str) and \
                    isinstance(item.get("at"), (int, float)) and \
                    all(isinstance(item.get(key, ""), str) for key in FIELDS):
                self._records.append({"id": item["id"], "at": float(item["at"]),
                                      **{key: item.get(key, "") for key in FIELDS}})

    def _save(self) -> None:
        if self.path is None:
            return
        data = {"version": FILE_VERSION, "records": self._records}
        try:
            _atomic_write(self.path, json.dumps(data, ensure_ascii=False, indent=1).encode("utf-8"))
        except OSError as exc:
            self.log(f"[Εγγραφή] Δεν αποθηκεύτηκε το {self.path.name}: {exc}")

    def add(self, record: dict) -> dict:
        item = {"id": uuid.uuid4().hex, "at": self.clock(),
                **{key: str(record.get(key) or "") for key in FIELDS}}
        with self._lock:
            self._records.append(item)
            del self._records[:-MAX_RECORDS]
            self._save()
        return dict(item)

    def records(self) -> list[dict]:
        """Τα πιο πρόσφατα πρώτα."""
        with self._lock:
            return [dict(item) for item in reversed(self._records)]

    def dismiss(self, record_id: str) -> bool:
        with self._lock:
            before = len(self._records)
            self._records = [item for item in self._records if item["id"] != record_id]
            if len(self._records) == before:
                return False
            self._save()
            return True

    def dismiss_all(self) -> int:
        with self._lock:
            count = len(self._records)
            if count:
                self._records = []
                self._save()
            return count
