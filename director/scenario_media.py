"""Σενάρια: διανομή καταλόγων και αρχείων στους Clients (docs/scenarios.md §4).

Ο Manager που εξυπηρετεί (Κύριος) στέλνει σε κάθε σύνδεση ήχου το ``rev`` του καταλόγου της
αίθουσας του Client (MESSAGE_SCENARIOS). Ο Client που δεν τον έχει ανοίγει τη θύρα 50560 (mTLS)
με πρώτο μήνυμα ``scenarios``, παίρνει τον κατάλογο, κατεβάζει όσα αρχεία του λείπουν σε
κομμάτια και αναφέρει τι έχει. Ό,τι ανέφερε κάθε Client κρατιέται μόνο στη μνήμη (μετά από
επανεκκίνηση του Manager οι Clients ξανασυνδέονται και ξαναναφέρουν).
"""
from __future__ import annotations

from collections.abc import Callable
import json
import random
import threading
import time

from shared.audio import encode_scenarios
from shared.update_protocol import (CHUNK_BYTES, UpdateProtocolError, decode_have,
                                    parse_get_media, parse_scenarios_have, read_exact,
                                    read_message, send_message)

MAX_TRANSFERS = 5
REPUSH_SECONDS = 60.0


class ScenarioDistributor:
    """``store``: director.scenarios.ScenarioStore. ``room_of``: client_id → αίθουσα στο μητρώο
    (για τη θύρα 50560, όπου δεν υπάρχει σύνδεση ήχου για να τη ρωτήσουμε)."""

    def __init__(self, store, *, room_of: Callable[[str], str | None] | None = None,
                 log: Callable[[str], None] = lambda s: None,
                 max_transfers: int = MAX_TRANSFERS, repush_seconds: float = REPUSH_SECONDS,
                 clock: Callable[[], float] = time.monotonic):
        self.store = store
        self.room_of = room_of or (lambda client_id: None)
        self.log = log
        self.repush_seconds = repush_seconds
        self.clock = clock
        self._lock = threading.Lock()
        self._broadcaster = None
        self._catalogs: dict[str, tuple[dict, str, bytes]] = {}     # αίθουσα → (κατάλογος, rev, bytes)
        self._stamp = None
        self._sent: dict[str, tuple[str, float]] = {}               # client_id → (rev, πότε)
        self._reports: dict[str, tuple[str, frozenset[str]]] = {}   # client_id → (rev, έχει)
        self._transfers = threading.BoundedSemaphore(max_transfers)
        self.transfers = 0

    # -- κατάλογοι ανά αίθουσα --------------------------------------------------------------
    def _source_stamp(self):
        sounds = None
        if self.store.sounds is not None:
            sounds = tuple((i.role, i.sha256) for i in self.store.sounds.all())
        return self.store._file_stamp(), sounds

    def catalog(self, room: str) -> tuple[dict, str, bytes]:
        with self._lock:
            stamp = self._source_stamp()
            if stamp != self._stamp:
                self._catalogs, self._stamp = {}, stamp
            cached = self._catalogs.get(room)
        if cached is None:
            catalog, rev = self.store.catalog(room)
            data = json.dumps(catalog, ensure_ascii=False, sort_keys=True,
                              separators=(",", ":")).encode("utf-8")
            cached = (catalog, rev, data)
            with self._lock:
                self._catalogs[room] = cached
        return cached

    # -- σύνδεση ήχου -------------------------------------------------------------------
    def attach(self, broadcaster) -> None:
        with self._lock:
            self._broadcaster = broadcaster
            self._sent = {}
        if self._join not in broadcaster.join_hooks:
            broadcaster.join_hooks.append(self._join)
        self.poll()

    def detach(self) -> None:
        with self._lock:
            broadcaster, self._broadcaster = self._broadcaster, None
        if broadcaster is not None and self._join in broadcaster.join_hooks:
            broadcaster.join_hooks.remove(self._join)

    @property
    def attached(self) -> bool:
        return self._broadcaster is not None

    def _join(self, client_id: str, room: str) -> list[bytes]:
        if self._broadcaster is None:
            return []
        _catalog, rev, _data = self.catalog(room)
        with self._lock:
            self._sent[client_id] = (rev, self.clock())
        return [encode_scenarios(rev)]

    def poll(self) -> None:
        """Από το νήμα παρακολούθησης της θύρας 50560 (ανά 2 s): νέος κατάλογος → σε όσους
        δεν τον έχουν· όσοι δεν ανέφεραν ότι τον έχουν τον ξαναπαίρνουν ανά λεπτό."""
        broadcaster = self._broadcaster
        if broadcaster is None:
            return
        now = self.clock()
        pushes: dict[str, list[str]] = {}
        online = broadcaster.clients_snapshot()
        with self._lock:
            known = {cid for cid, _room in online}
            self._sent = {cid: v for cid, v in self._sent.items() if cid in known}
        for client_id, room in online:
            _catalog, rev, _data = self.catalog(room)
            with self._lock:
                sent = self._sent.get(client_id)
                reported = self._reports.get(client_id)
                if sent is None or sent[0] != rev:
                    pushes.setdefault(rev, []).append(client_id)
                    self._sent[client_id] = (rev, now)
                elif (reported is None or reported[0] != rev) and \
                        now - sent[1] >= self.repush_seconds:
                    pushes.setdefault(rev, []).append(client_id)
                    self._sent[client_id] = (rev, now)
        for rev, client_ids in pushes.items():
            broadcaster.send_to(client_ids, encode_scenarios(rev))

    # -- τι έχουν οι Clients -------------------------------------------------------------
    def record(self, client_id: str, rev: str, have) -> None:
        with self._lock:
            self._reports[client_id] = (rev, frozenset(have))

    def report(self, client_id: str) -> tuple[str, frozenset[str]] | None:
        with self._lock:
            return self._reports.get(client_id)

    def needed_files(self, scenario: dict) -> set[str]:
        return {step["file"] for step in scenario["steps"] if "file" in step}

    def missing_rooms(self, scenario: dict, online: list[tuple[str, str]]) -> list[str]:
        """Αίθουσες-αποδέκτες όπου **κανένας** συνδεδεμένος υπολογιστής δεν έχει τον τρέχοντα
        κατάλογο της αίθουσας και όλα τα αρχεία του σεναρίου (απόφαση 8/12). Αναφορά για
        παλιότερο κατάλογο δεν μετράει: π.χ. αλλαγή διάρκειας χωρίς νέα αρχεία (review
        10/12/2026, PR 117). Αίθουσες χωρίς συνδεδεμένους δεν μετράνε."""
        needed = self.needed_files(scenario)
        rooms: dict[str, list[str]] = {}
        for client_id, room in online:
            if scenario["rooms"] is None or room in scenario["rooms"]:
                rooms.setdefault(room, []).append(client_id)
        revs = {room: self.catalog(room)[1] for room in rooms}
        missing = []
        with self._lock:
            for room, ids in sorted(rooms.items()):
                ready = False
                for cid in ids:
                    rev, have = self._reports.get(cid, ("", frozenset()))
                    if rev == revs[room] and needed <= have:
                        ready = True
                        break
                if not ready:
                    missing.append(room)
        return missing

    # -- συνεδρία στη θύρα 50560 --------------------------------------------------------
    def serve(self, stream, client_id: str, stop: threading.Event) -> None:
        """Μετά το «scenarios» (ήδη ελεγμένο mTLS και μητρώο)."""
        room = self.room_of(client_id)
        if room is None:
            send_message(stream, {"type": "error", "reason": "Άγνωστη αίθουσα"})
            return
        _catalog, rev, data = self.catalog(room)
        send_message(stream, {"type": "scenarios-ok", "rev": rev, "size": len(data)}, data)
        holding = False
        try:
            while not stop.is_set():
                try:
                    message = read_message(stream)
                except EOFError:
                    return
                kind = message.get("type")
                if kind == "get-media":
                    request = parse_get_media(message)
                    path = self.store.file_path(request["sha256"])
                    chunk = None
                    if path is not None:
                        try:
                            with open(path, "rb") as handle:
                                handle.seek(request["offset"])
                                chunk = handle.read(CHUNK_BYTES)
                        except OSError:
                            chunk = None
                    if not chunk:
                        send_message(stream, {"type": "error",
                                              "reason": "Το αρχείο δεν διατίθεται"})
                        continue
                    if not holding:
                        if not self._transfers.acquire(False):
                            send_message(stream, {"type": "busy",
                                                  "retry": random.randint(5, 15)})
                            continue
                        holding = True
                        with self._lock:
                            self.transfers += 1
                    send_message(stream, {"type": "media-data", "sha256": request["sha256"],
                                          "offset": request["offset"], "size": len(chunk)},
                                 chunk)
                elif kind == "scenarios-have":
                    header = parse_scenarios_have(message)
                    have = decode_have(read_exact(stream, header["size"]))
                    self.record(client_id, header["rev"], have)
                    send_message(stream, {"type": "ok"})
                else:
                    raise UpdateProtocolError(f"Άγνωστο μήνυμα σεναρίων: {kind}")
        finally:
            if holding:
                with self._lock:
                    self.transfers -= 1
                self._transfers.release()
