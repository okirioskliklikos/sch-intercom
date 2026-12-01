"""Ήχοι ανακοινώσεων στον Client (Ζωντανή ανακοίνωση Α1).

Ο Manager στέλνει στη σύνδεση ήχου τη λίστα ήχων (MESSAGE_SOUNDS: ρόλος → SHA-256, μέγεθος).
Οι προκαθορισμένοι ήχοι υπάρχουν ήδη στην εγκατάσταση (shared/sounds/)· όσοι λείπουν
κατεβαίνουν ολόκληροι από τη θύρα 50560 (mTLS, ίδια διαπιστευτήρια) και φυλάγονται στον
φάκελο ``sounds/`` δίπλα στο client.json ως ``<sha256>.mp3``, μόνο αφού ελεγχθούν μέγεθος
και SHA-256. Στο τέλος ο Client αναφέρει στον Manager τι έχει.

``sounds/sounds.json`` κρατά την τελευταία λίστα του Manager, ώστε ο Client να ξέρει ποιον ήχο
να παίξει (από το Α2) και χωρίς σύνδεση.
"""
from __future__ import annotations

from collections.abc import Callable
import json
import os
from pathlib import Path
import socket
import ssl
import threading
import time

from shared.default_sounds import (ROLES, check_manifest, default_hashes, is_hash,
                                   sha256_file)
from shared.transport_security import DEFAULT_SERVER_NAME
from shared.update_protocol import (IDLE_TIMEOUT, UPDATE_PORT, UpdateProtocolError,
                                    read_exact, read_message, send_message, sounds_message)

FOLDER = "sounds"
ASSIGNMENT_FILE = "sounds.json"
CONNECT_TIMEOUT = 5.0
RETRY_SECONDS = 30.0


class SoundCache:
    """Ο φάκελος ήχων του Client."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self._checked = False

    @property
    def assignment_file(self) -> Path:
        return self.folder / ASSIGNMENT_FILE

    def path(self, digest: str) -> Path:
        return self.folder / f"{digest}.mp3"

    def verify(self) -> None:
        """Μία φορά ανά εκκίνηση: σβήνει αρχεία που δεν ταιριάζουν με το όνομά τους."""
        if self._checked or not self.folder.is_dir():
            self._checked = True
            return
        for path in self.folder.glob("*.mp3"):
            try:
                if not is_hash(path.stem) or sha256_file(path) != path.stem:
                    path.unlink()
            except OSError:
                pass
        for path in self.folder.glob("*.part"):
            path.unlink(missing_ok=True)
        self._checked = True

    def have(self) -> set[str]:
        """SHA-256 που μπορεί να παίξει τώρα: προκαθορισμένοι + αποθηκευμένοι."""
        found = set(default_hashes())
        if self.folder.is_dir():
            found.update(path.stem for path in self.folder.glob("*.mp3") if is_hash(path.stem))
        return found

    def file_for(self, digest: str) -> Path | None:
        defaults = default_hashes()
        if digest in defaults:
            return defaults[digest]
        path = self.path(digest)
        return path if path.is_file() else None

    def assignment(self) -> dict:
        try:
            return check_manifest(json.loads(self.assignment_file.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return {}

    def file_for_role(self, role: str) -> Path | None:
        """Ο ήχος που ισχύει για τον ρόλο (από το Α2)· αλλιώς ο προκαθορισμένος."""
        entry = self.assignment().get(role)
        found = self.file_for(entry["sha256"]) if entry else None
        if found is None:
            from shared.default_sounds import default_path
            found = default_path(role)
        return found

    def save_assignment(self, manifest: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        temp = self.assignment_file.with_name(ASSIGNMENT_FILE + ".tmp")
        temp.write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, self.assignment_file)

    def store(self, digest: str, data: bytes) -> None:
        import hashlib
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("Ο ήχος δεν ταιριάζει με το SHA-256 του Manager")
        self.folder.mkdir(parents=True, exist_ok=True)
        partial = self.folder / f"{digest}.part"
        partial.write_bytes(data)
        os.replace(partial, self.path(digest))

    def remove_unused(self, manifest: dict) -> None:
        keep = {entry["sha256"] for entry in manifest.values()}
        if not self.folder.is_dir():
            return
        for path in self.folder.glob("*.mp3"):
            if path.stem not in keep:
                try:
                    path.unlink()
                except OSError:
                    pass    # Windows: παίζει αυτή τη στιγμή· σβήνεται την επόμενη φορά


class SoundSync:
    """Ένα νήμα παρασκηνίου· ``trigger(host, manifest)`` σε κάθε MESSAGE_SOUNDS."""

    def __init__(self, cache: SoundCache, client_id: Callable[[], str],
                 tls_context: Callable[[], ssl.SSLContext], *,
                 server_name: str = DEFAULT_SERVER_NAME, port: int = UPDATE_PORT,
                 announcement=None, log: Callable[[str], None] = lambda s: print(s, flush=True),
                 retry_seconds: float = RETRY_SECONDS, idle_timeout: float = IDLE_TIMEOUT):
        self.cache = cache
        self.client_id = client_id
        self.tls_context = tls_context
        self.server_name = server_name
        self.port = port
        self.announcement = announcement
        self.log = log
        self.retry_seconds = retry_seconds
        self.idle_timeout = idle_timeout
        self._lock = threading.Lock()
        self._pending: tuple[str, dict] | None = None
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_result: str | None = None
        self.completed = threading.Event()

    def trigger(self, host: str | None, manifest: dict) -> None:
        if not host:
            return
        with self._lock:
            self._pending = (host, manifest)
        self.completed.clear()
        self._wake.set()

    def start(self) -> "SoundSync":
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, daemon=True,
                                            name="client-sounds")
            self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=2)

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._wake.wait()
            self._wake.clear()
            if self._stop.is_set():
                return
            with self._lock:
                pending = self._pending
            if pending is None:
                continue
            host, manifest = pending
            try:
                self.last_result = self.run_once(host, manifest)
                with self._lock:
                    if self._pending == pending:
                        self._pending = None
                        self.completed.set()
            except (OSError, EOFError, ValueError) as exc:
                self.last_result = f"error: {exc}"
                self.log(f"[Ήχοι] Η λήψη ήχων δεν ολοκληρώθηκε: {exc}· νέα προσπάθεια σε "
                         f"{self.retry_seconds:.0f}s.")
                if not self._stop.wait(self.retry_seconds):
                    self._wake.set()
            except _Busy as exc:
                self.last_result = "busy"
                if not self._stop.wait(exc.seconds):
                    self._wake.set()

    def _wait_quiet(self) -> None:
        """Λήψη μόνο όταν δεν παίζει ανακοίνωση (όπως οι ενημερώσεις)."""
        while self.announcement is not None and self.announcement.active and \
                not self._stop.is_set():
            self._stop.wait(0.5)

    def run_once(self, host: str, manifest: dict) -> str:
        cache = self.cache
        cache.verify()
        cache.save_assignment(manifest)
        missing = [entry for role in ROLES if (entry := manifest.get(role))
                   and entry["sha256"] not in cache.have()]
        unique = {entry["sha256"]: entry for entry in missing}
        self._wait_quiet()
        raw = socket.create_connection((host, self.port), timeout=CONNECT_TIMEOUT)
        try:
            raw.settimeout(self.idle_timeout)
            stream = self.tls_context().wrap_socket(raw, server_hostname=self.server_name)
        except BaseException:
            raw.close()
            raise
        with stream:
            send_message(stream, sounds_message(self.client_id(), cache.have()))
            reply = read_message(stream)
            if reply.get("type") != "sounds-ok":
                raise UpdateProtocolError("Ο Manager δεν δέχτηκε λήψη ήχων")
            for digest, entry in unique.items():
                cache.store(digest, self._download(stream, digest, entry["size"]))
                self.log(f"[Ήχοι] Λήφθηκε ήχος {digest[:12]}… ({entry['size']} bytes)")
            send_message(stream, {"type": "sounds-have", "have": sorted(cache.have())})
            if read_message(stream).get("type") != "ok":
                raise UpdateProtocolError("Ο Manager δεν επιβεβαίωσε τους ήχους")
        cache.remove_unused(manifest)
        return "downloaded" if unique else "current"

    def _download(self, stream, digest: str, size: int) -> bytes:
        data = bytearray()
        while len(data) < size:
            send_message(stream, {"type": "get-sound", "sha256": digest, "offset": len(data)})
            reply = read_message(stream)
            kind = reply.get("type")
            if kind == "busy":
                retry = reply.get("retry")
                raise _Busy(float(retry) if type(retry) is int and 0 < retry <= 300 else 10.0)
            if kind != "sound-data" or reply.get("sha256") != digest or \
                    reply.get("offset") != len(data) or type(reply.get("size")) is not int or \
                    not 0 < reply["size"] <= size - len(data):
                raise UpdateProtocolError(reply.get("reason") or "Άκυρη απάντηση ήχου")
            data.extend(read_exact(stream, reply["size"]))
        return bytes(data)


class _Busy(Exception):
    def __init__(self, seconds: float):
        super().__init__("busy")
        self.seconds = seconds
