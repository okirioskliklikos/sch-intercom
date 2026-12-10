"""Επιβεβαίωση ακρόασης στον Manager, χωρίς Qt (docs/katagrafes.md §7.1).

Ο Manager ρωτά τις επιλεγμένες αίθουσες «Παρακαλώ, ακούσατε την τελευταία ανακοίνωση;» και
μετρά για 2 λεπτά ποιες απάντησαν «Ναι». Αποφάσεις χρήστη 9–10/12/2026:

- Ένα αίτημα τη φορά· η αίθουσα μετρά «Ναι» με το πρώτο «Ναι» από οποιονδήποτε υπολογιστή
  της· οι άλλοι υπολογιστές της αίθουσας κλείνουν το παράθυρο («done»).
- Ρωτώνται μόνο οι αίθουσες με συνδεδεμένο υπολογιστή· όσες επιλεγμένες δεν είχαν κανέναν
  γράφονται «Δεν παραδόθηκε».
- Το αίτημα επιτρέπεται και όσο γίνεται ανακοίνωση: τότε φεύγει **μετά** το τέλος της (μετά
  τον ήχο λήξης) και τα 2 λεπτά μετρούν από εκεί.
- Τα ✓ / «—» και το πλαίσιο της Κεντρικής φεύγουν με νέα ανακοίνωση, με νέο αίτημα ή με ✕·
  το αποτέλεσμα μένει στις Καταγραφές (``kind: "confirm"``).
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
import secrets
import threading
import time

from shared.audio import encode_confirm
from shared.confirm import QUESTION, SECONDS, countdown

#: Περιθώριο για απαντήσεις που ξεκίνησαν πριν από τη λήξη (δίκτυο).
GRACE_SECONDS = 5.0
WAITING = "waiting"      # ζητήθηκε όσο γινόταν ανακοίνωση· φεύγει στο τέλος της
OPEN = "open"
DONE = "done"


class ConfirmRequests:
    """``tick()`` καλείται περιοδικά (GUI ανά 100 ms, κονσόλα από δικό της νήμα)."""

    def __init__(self, broadcaster, *, log=None, busy: Callable[[], bool] = lambda: False,
                 clock: Callable[[], float] = time.time, seconds: int = SECONDS,
                 question: str = QUESTION, on_event: Callable[[str], None] | None = None):
        self.broadcaster = broadcaster
        #: director.announcement_log.AnnouncementLog (ή None).
        self.log = log
        #: Γίνεται ανακοίνωση (φάση έναρξης, ομιλία ή ήχος λήξης);
        self.busy = busy
        self.clock = clock
        self.seconds = seconds
        self.question = question
        self.on_event = on_event or (lambda message: print(message, flush=True))
        self._lock = threading.Lock()
        self.current: dict | None = None
        self._was_busy = False
        #: Αυξάνει σε κάθε αλλαγή (το GUI ξαναζωγραφίζει μόνο τότε).
        self.revision = 0
        if broadcaster is not None and hasattr(broadcaster, "on_confirm"):
            broadcaster.on_confirm = self.answer

    # --- αίτημα -----------------------------------------------------------------------
    @property
    def can_request(self) -> bool:
        with self._lock:
            return self.current is None or self.current["state"] == DONE

    def request(self, rooms: Iterable[str]) -> dict:
        """Νέο αίτημα στις αίθουσες ``rooms`` (πλήρη ονόματα). ValueError αν υπάρχει ανοιχτό
        ή αν δεν δόθηκε καμία αίθουσα."""
        rooms = sorted({str(room) for room in rooms})
        if not rooms:
            raise ValueError("Καμία αίθουσα για επιβεβαίωση")
        busy = bool(self.busy())
        with self._lock:
            if self.current is not None and self.current["state"] != DONE:
                raise ValueError("Υπάρχει ήδη ανοιχτό αίτημα επιβεβαίωσης")
            self.current = {"id": secrets.token_hex(6), "question": self.question,
                            "rooms": rooms, "state": WAITING, "asked": self.clock(),
                            "sent": None, "deadline": None, "delivered": [],
                            "clients": {}, "answers": {}, "ended": None}
            self._was_busy = busy
            self.revision += 1
            ident = self.current["id"]
        if busy:
            self.on_event(f"[Manager] Επιβεβαίωση ακρόασης ({len(rooms)} αίθουσες): "
                          "θα σταλεί μετά το τέλος της ανακοίνωσης")
        else:
            self._send(ident)
        return self.view()

    def _send(self, ident: str) -> None:
        with self._lock:
            current = self.current
            if current is None or current["id"] != ident or current["state"] != WAITING:
                return
            rooms = set(current["rooms"])
        from director.broadcast import deliver
        snapshot = self.broadcaster.clients_snapshot() if self.broadcaster is not None else []
        targets = [client_id for client_id, room in snapshot if room in rooms]
        frame = encode_confirm("ask", ident, question=self.question, seconds=self.seconds)
        # Παραλήπτες = όσοι πήραν πράγματι την ερώτηση (όχι όσοι ήταν στο στιγμιότυπο: αν ο
        # μοναδικός υπολογιστής μιας αίθουσας αποσυνδεθεί στο μεταξύ, «Δεν παραδόθηκε»).
        clients = dict(deliver(self.broadcaster, targets, frame)) if targets else {}
        delivered = sorted(set(clients.values()))
        now = self.clock()
        with self._lock:
            if self.current is None or self.current["id"] != ident:
                return
            self.current.update(state=OPEN, sent=now, deadline=now + self.seconds,
                                delivered=delivered, clients=clients)
            self.revision += 1
            entry = dict(self.current)
        self.on_event(f"[Manager] Επιβεβαίωση ακρόασης στάλθηκε σε {len(delivered)} "
                      f"αίθουσες ({len(clients)} υπολογιστές)")
        if self.log is not None:
            try:
                self.log.confirm_begin(ident, question=entry["question"], rooms=delivered,
                                       undelivered=sorted(rooms - set(delivered)), start=now)
            except Exception as exc:  # noqa: BLE001 — η καταγραφή δεν σταματά το αίτημα
                self.on_event(f"[Καταγραφές] {exc}")
        if not delivered:
            self._finish(ident)

    # --- απαντήσεις ----------------------------------------------------------------------
    def answer(self, client_id: str, room: str, name: str, ident: str) -> bool:
        """«Ναι» από έναν Client (νήμα δικτύου). True αν μέτρησε."""
        others: list[str] = []
        with self._lock:
            current = self.current
            if current is None or current["id"] != ident or current["state"] != OPEN:
                return False
            if self.clock() > current["deadline"] + GRACE_SECONDS:
                return False
            # Η αίθουσα της στιγμής της ερώτησης (όχι αν άλλαξε στο μεταξύ).
            room = current["clients"].get(client_id, room)
            if room not in current["delivered"] or room in current["answers"]:
                return False
            current["answers"][room] = {"t": self.clock(), "pc": name or ""}
            others = [cid for cid, other in current["clients"].items()
                      if other == room and cid != client_id]
            complete = len(current["answers"]) == len(current["delivered"])
            self.revision += 1
        if others and hasattr(self.broadcaster, "send_to"):
            self.broadcaster.send_to(others, encode_confirm("done", ident))
        if complete:
            self._finish(ident)
        return True

    def _finish(self, ident: str) -> None:
        with self._lock:
            current = self.current
            if current is None or current["id"] != ident or current["state"] != OPEN:
                return
            current["state"] = DONE
            current["ended"] = self.clock()
            self.revision += 1
            answers = {room: dict(value) for room, value in current["answers"].items()}
            end = current["ended"]
            yes, total = len(answers), len(current["delivered"])
        self.on_event(f"[Manager] Επιβεβαίωση ακρόασης: άκουσαν {yes}/{total} αίθουσες")
        if self.log is not None:
            try:
                self.log.confirm_end(ident, answers=answers, end=end)
            except Exception as exc:  # noqa: BLE001
                self.on_event(f"[Καταγραφές] {exc}")

    # --- χρόνος ------------------------------------------------------------------------
    def tick(self) -> None:
        busy = bool(self.busy())
        with self._lock:
            started = busy and not self._was_busy
            self._was_busy = busy
            current = self.current
            if current is None:
                return
            state, ident = current["state"], current["id"]
            if started and state == DONE:
                # Νέα ανακοίνωση: τα ✓ / «—» και το πλαίσιο φεύγουν.
                self.current = None
                self.revision += 1
                return
            expired = state == OPEN and self.clock() >= current["deadline"]
        if state == WAITING and not busy:
            self._send(ident)
        elif expired:
            self._finish(ident)

    def dismiss(self) -> bool:
        """✕ στο πλαίσιο (μόνο μετά το τέλος)."""
        with self._lock:
            if self.current is None or self.current["state"] != DONE:
                return False
            self.current = None
            self.revision += 1
        return True

    # --- εμφάνιση ----------------------------------------------------------------------
    def view(self) -> dict:
        """Για την Κεντρική: ``state`` None/waiting/open/done, ``yes``/``total``, ``remaining``
        («1:24»), ``marks`` {αίθουσα: "yes"|"none"}, ``tips`` {αίθουσα: tooltip}, ``tooltip``."""
        with self._lock:
            current = None if self.current is None else dict(self.current)
            if current is not None:
                current["answers"] = dict(current["answers"])
        if current is None:
            return {"state": None, "yes": 0, "total": 0, "remaining": "", "marks": {},
                    "tips": {}, "tooltip": ""}
        state = current["state"]
        answers = current["answers"]
        marks = {room: "yes" for room in answers}
        tips = {room: "Ναι · " + _clock(value["t"]) + (f" · {value['pc']}" if value["pc"] else "")
                for room, value in answers.items()}
        if state == DONE:
            for room in current["rooms"]:
                marks.setdefault(room, "none")
                tips.setdefault(room, "Χωρίς απάντηση" if room in current["delivered"]
                                else "Δεν παραδόθηκε· κανένας υπολογιστής συνδεδεμένος")
        if state == WAITING:
            remaining = countdown(self.seconds)
            tooltip = f"Ερώτηση: «{current['question']}» · μετά το τέλος της ανακοίνωσης"
        else:
            remaining = countdown(current["deadline"] - self.clock()) if state == OPEN else ""
            tooltip = f"Ερώτηση: «{current['question']}» · στάλθηκε {_clock(current['sent'])}"
        return {"state": state, "yes": len(answers),
                "total": len(current["delivered"]) if state != WAITING else len(current["rooms"]),
                "remaining": remaining, "marks": marks, "tips": tips, "tooltip": tooltip,
                "id": current["id"]}

    def status_line(self) -> str:
        view = self.view()
        if view["state"] is None:
            return "Επιβεβαίωση ακρόασης: κανένα αίτημα"
        label = {WAITING: "περιμένει το τέλος της ανακοίνωσης",
                 OPEN: f"ανοιχτό, απομένει {view['remaining']}", DONE: "ολοκληρώθηκε"}
        line = (f"Επιβεβαίωση ακρόασης: άκουσαν {view['yes']}/{view['total']} αίθουσες "
                f"({label[view['state']]})")
        missing = sorted(room for room, mark in view["marks"].items() if mark == "none")
        if missing:
            line += " · χωρίς απάντηση: " + ", ".join(missing)
        return line

    def start_ticker(self, stop: threading.Event, interval: float = 0.5) -> threading.Thread:
        """Κονσόλα: ``tick`` σε δικό του νήμα μέχρι το ``stop``."""
        def loop() -> None:
            while not stop.wait(interval):
                try:
                    self.tick()
                except Exception as exc:  # noqa: BLE001
                    self.on_event(f"[Manager] Επιβεβαίωση ακρόασης: {exc}")
        thread = threading.Thread(target=loop, name="confirm-ticker", daemon=True)
        thread.start()
        return thread


def _clock(when: float | None) -> str:
    return time.strftime("%H:%M", time.localtime(when)) if when else ""


__all__ = ["ConfirmRequests", "DONE", "GRACE_SECONDS", "OPEN", "WAITING"]
