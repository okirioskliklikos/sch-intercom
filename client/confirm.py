"""Επιβεβαίωση ακρόασης στον Client, χωρίς Qt (docs/katagrafes.md §7.1).

Ο Manager ρωτά «Παρακαλώ, ακούσατε την τελευταία ανακοίνωση;». Η κατάσταση ``confirm`` του
``ClientStatus`` ανοίγει το παράθυρο «Επιβεβαίωση ακρόασης» (client/qt_confirm.py):

- ``{"id", "question", "deadline", "state": "ask"}`` → ερώτηση με «Ναι» και αντίστροφη μέτρηση·
- ``"yes"`` (πατήθηκε «Ναι» εδώ) → «Καταγράφηκε · 10:59» και κλείσιμο σε λίγα δευτερόλεπτα·
- ``"other"`` (απάντησε άλλος υπολογιστής της αίθουσας) / ``"expired"`` → κλείσιμο.

Κάθε ερώτηση γράφει μία γραμμή στο Ιστορικό: «Επιβεβαίωση ακρόασης · Ναι» ή «… · χωρίς
απάντηση».
"""
from __future__ import annotations

from collections.abc import Callable
import threading
import time

from client import status as st

ASK = "ask"
YES = "yes"
OTHER = "other"
EXPIRED = "expired"
#: Πόσο μένει το «Καταγράφηκε» πριν κλείσει το παράθυρο.
THANKS_SECONDS = 4.0


class ConfirmState:
    def __init__(self, status: st.ClientStatus, history: st.History, *,
                 clock: Callable[[], float] = time.time,
                 auto_answer: float | None = None):
        self.status = status
        self.history = history
        self.clock = clock
        #: ``send(frame) -> bool``: απάντηση προς τον Manager (ουρά heartbeat της σύνδεσης).
        self.send: Callable[[bytes], bool] | None = None
        #: Μόνο για τις αυτόματες δοκιμές (κρυφό ``--test-confirm-answer``): «Ναι» μετά από
        #: τόσα δευτερόλεπτα, χωρίς παράθυρο.
        self.auto_answer = auto_answer
        self._lock = threading.Lock()
        self._current: dict | None = None
        self._closed_at: float | None = None

    @property
    def current(self) -> dict | None:
        with self._lock:
            return None if self._current is None else dict(self._current)

    def message(self, data: dict) -> None:
        """MESSAGE_CONFIRM από τον Manager (νήμα δικτύου)."""
        if data["op"] == "ask":
            self._finish_open(EXPIRED)        # παλιά ερώτηση που δεν απαντήθηκε
            now = self.clock()
            with self._lock:
                self._current = {"id": data["id"], "question": data["question"],
                                 "asked": now, "deadline": now + data["seconds"],
                                 "state": ASK}
                self._closed_at = None
                current = dict(self._current)
            self.status.update(confirm=current)
            print(f"[Client] Επιβεβαίωση ακρόασης: «{data['question']}»", flush=True)
        elif data["op"] == "done":
            with self._lock:
                match = self._current is not None and self._current["id"] == data["id"]
            if match:
                self._finish_open(OTHER)

    def answer(self, ident: str) -> bool:
        """«Ναι» στο παράθυρο. False αν η ερώτηση έληξε ή δεν στάλθηκε η απάντηση."""
        with self._lock:
            current = self._current
            if current is None or current["id"] != ident or current["state"] != ASK:
                return False
            if self.clock() >= current["deadline"]:
                return False
            send = self.send
        if send is None:
            print("[Client] Επιβεβαίωση ακρόασης: χωρίς σύνδεση με τον Manager", flush=True)
            return False
        from shared.control import encode_confirm_answer
        if send(encode_confirm_answer(ident)) is False:
            return False
        now = self.clock()
        with self._lock:
            if self._current is None or self._current["id"] != ident:
                return False
            self._current.update(state=YES, answered=now)
            self._closed_at = now + THANKS_SECONDS
            current = dict(self._current)
        self.history.add(st.KIND_CONFIRM, answer=YES)
        self.status.update(confirm=current)
        print("[Client] Επιβεβαίωση ακρόασης: Ναι", flush=True)
        return True

    def _finish_open(self, state: str) -> None:
        with self._lock:
            current = self._current
            if current is None or current["state"] != ASK:
                return
            current["state"] = state
            self._closed_at = self.clock()
            snapshot = dict(current)
        self.history.add(st.KIND_CONFIRM, answer=state)
        self.status.update(confirm=snapshot)
        print("[Client] Επιβεβαίωση ακρόασης: " +
              ("απάντησε άλλος υπολογιστής της αίθουσας" if state == OTHER
               else "χωρίς απάντηση"), flush=True)

    def tick(self) -> None:
        """Λήξη της ερώτησης και κλείσιμο του «Καταγράφηκε» (περιοδικά)."""
        with self._lock:
            current = None if self._current is None else dict(self._current)
            closed_at = self._closed_at
        if current is None:
            return
        now = self.clock()
        if current["state"] == ASK:
            if self.auto_answer is not None and now - current["asked"] >= self.auto_answer:
                self.answer(current["id"])
            elif now >= current["deadline"]:
                self._finish_open(EXPIRED)
            return
        if closed_at is not None and now >= closed_at:
            with self._lock:
                if self._current is not None and self._current["id"] == current["id"]:
                    self._current = None
            self.status.update(confirm=None)

    def start_ticker(self, stop: threading.Event, interval: float = 0.25) -> threading.Thread:
        def loop() -> None:
            while not stop.wait(interval):
                try:
                    self.tick()
                except Exception as exc:  # noqa: BLE001 — δεν σταματά ποτέ τον Client
                    print(f"[Client] Επιβεβαίωση ακρόασης: {exc}", flush=True)
        thread = threading.Thread(target=loop, name="client-confirm", daemon=True)
        thread.start()
        return thread


__all__ = ["ASK", "ConfirmState", "EXPIRED", "OTHER", "THANKS_SECONDS", "YES"]
