"""Σενάρια στον Client: κατάλογος και αρχεία (docs/scenarios.md §4).

Ο Manager στέλνει στη σύνδεση ήχου το ``rev`` του καταλόγου της αίθουσας (MESSAGE_SCENARIOS).
Αν ο Client δεν τον έχει, τον κατεβάζει από τη θύρα 50560 (mTLS, ίδια διαπιστευτήρια) μαζί με
όσα αρχεία λείπουν και αναφέρει τι έχει. Φάκελος ``scenarios/`` δίπλα στο client.json:

    catalog.json            ο τελευταίος κατάλογος (παίζει και χωρίς σύνδεση με τον Manager)
    files/<sha256>.<ext>    τα αρχεία, μόνο αφού ελεγχθούν μέγεθος και SHA-256

Οι ήχοι έναρξης/λήξης/συναγερμού (είδος «sound» στον κατάλογο) δεν κατεβαίνουν εδώ: έρχονται
με τους ήχους ανακοινώσεων (client.sounds).
"""
from __future__ import annotations

from collections.abc import Callable
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import ssl
import threading

from shared.transport_security import DEFAULT_SERVER_NAME
from shared.update_protocol import (IDLE_TIMEOUT, MAX_CATALOG_BYTES, UPDATE_PORT,
                                    UpdateProtocolError, parse_scenarios_ok, read_exact,
                                    read_message, scenarios_message, send_message)

FOLDER = "scenarios"
CATALOG_FILE = "catalog.json"
FILES_DIR = "files"
CONNECT_TIMEOUT = 5.0
RETRY_SECONDS = 30.0
_NAME = re.compile(r"^([0-9a-f]{64})\.(mp3|png|jpg|gif|svg|webm)$")
EXTS = ("mp3", "png", "jpg", "gif", "svg", "webm")


def check_catalog(data) -> dict:
    """Ελέγχει τη μορφή του καταλόγου (όχι τα βήματα· αυτά τα ελέγχει ο player)."""
    if not isinstance(data, dict) or data.get("v") != 1 or not isinstance(
            data.get("scenarios"), list) or not isinstance(data.get("files"), dict):
        raise ValueError("Άκυρος κατάλογος σεναρίων")
    for sha, entry in data["files"].items():
        if not _NAME.fullmatch(f"{sha}.{entry.get('ext') if isinstance(entry, dict) else ''}") \
                or type(entry.get("size")) is not int or entry["size"] <= 0 \
                or entry.get("kind") not in ("audio", "image", "anim", "sound"):
            raise ValueError("Άκυρο αρχείο στον κατάλογο σεναρίων")
    for item in data["scenarios"]:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) \
                or not isinstance(item.get("steps"), list) or not isinstance(item.get("name"), str):
            raise ValueError("Άκυρο σενάριο στον κατάλογο")
    return data


class ScenarioCache:
    def __init__(self, folder: Path, sounds=None):
        self.folder = Path(folder)
        #: client.sounds.SoundCache: οι ήχοι έναρξης/λήξης/συναγερμού.
        self.sounds = sounds
        self._lock = threading.Lock()
        self._catalog: dict | None = None
        self._rev: str | None = None

    @property
    def files_dir(self) -> Path:
        return self.folder / FILES_DIR

    @property
    def catalog_file(self) -> Path:
        return self.folder / CATALOG_FILE

    def catalog(self) -> dict:
        with self._lock:
            if self._catalog is None:
                try:
                    raw = self.catalog_file.read_bytes()
                    self._catalog = check_catalog(json.loads(raw.decode("utf-8")))
                    self._rev = hashlib.sha256(raw).hexdigest()
                except (OSError, ValueError, UnicodeError):
                    self._catalog, self._rev = {"v": 1, "scenarios": [], "files": {}}, ""
            return self._catalog

    @property
    def rev(self) -> str:
        self.catalog()
        return self._rev or ""

    def scenario(self, scenario_id: str) -> dict | None:
        for item in self.catalog()["scenarios"]:
            if item["id"] == scenario_id:
                return item
        return None

    def save_catalog(self, data: bytes, rev: str) -> dict:
        if hashlib.sha256(data).hexdigest() != rev:
            raise ValueError("Ο κατάλογος δεν ταιριάζει με το rev του Manager")
        catalog = check_catalog(json.loads(data.decode("utf-8")))
        self.folder.mkdir(parents=True, exist_ok=True)
        temp = self.catalog_file.with_name(CATALOG_FILE + ".tmp")
        temp.write_bytes(data)
        os.replace(temp, self.catalog_file)
        with self._lock:
            self._catalog, self._rev = catalog, rev
        return catalog

    def path(self, sha: str, ext: str) -> Path:
        return self.files_dir / f"{sha}.{ext}"

    @property
    def derived_dir(self) -> Path:
        """Μικρότερα αντίγραφα κινούμενων εικόνων (client.anim_derive), εκτός ``files``."""
        from client.anim_derive import DERIVED_DIR
        return self.folder / DERIVED_DIR

    def derived_for(self, sha: str, ext: str) -> Path | None:
        folder = self.derived_dir
        if not folder.is_dir():
            return None
        for path in sorted(folder.glob(f"{sha}-*.{ext}")):
            if path.is_file():
                return path
        return None

    def prune_derived(self, keep: set[str]) -> None:
        """Σβήνει αντίγραφα που δεν χρειάζονται (άλλο μέγεθος ή source που έφυγε)."""
        folder = self.derived_dir
        if not folder.is_dir():
            return
        for path in folder.iterdir():
            if path.name not in keep:
                try:
                    path.unlink()
                except OSError:
                    pass        # Windows: παίζει αυτή τη στιγμή· σβήνεται την επόμενη φορά

    def file_for(self, sha: str) -> Path | None:
        """Αρχείο για αναπαραγωγή: σεναρίου ή ήχος ανακοινώσεων. Για κινούμενη εικόνα, το
        μικρότερο αντίγραφο όταν υπάρχει (αλλιώς το αρχικό)."""
        entry = self.catalog()["files"].get(sha)
        if entry is not None and entry["kind"] != "sound":
            path = self.path(sha, entry["ext"])
            if not path.is_file():
                return None
            if entry["kind"] == "anim":
                return self.derived_for(sha, entry["ext"]) or path
            return path
        if self.sounds is not None:
            return self.sounds.file_for(sha)
        return None

    def have(self) -> set[str]:
        found = set()
        if self.files_dir.is_dir():
            for path in self.files_dir.iterdir():
                match = _NAME.fullmatch(path.name)
                if match:
                    found.add(match[1])
        return found

    def verify(self) -> None:
        """Μία φορά ανά εκκίνηση: σβήνει αρχεία που δεν ταιριάζουν με το όνομά τους."""
        if not self.files_dir.is_dir():
            return
        for path in self.files_dir.iterdir():
            match = _NAME.fullmatch(path.name)
            try:
                if match is None or _sha256(path) != match[1]:
                    path.unlink()
            except OSError:
                pass

    def remove_unused(self) -> None:
        keep = {f"{sha}.{e['ext']}" for sha, e in self.catalog()["files"].items()}
        shas = set(self.catalog()["files"])
        folder = self.derived_dir
        if folder.is_dir():                 # αντίγραφο φεύγει μαζί με το source του
            self.prune_derived({path.name for path in folder.iterdir()
                                if path.name.split("-", 1)[0] in shas})
        if not self.files_dir.is_dir():
            return
        for path in self.files_dir.iterdir():
            if path.name not in keep:
                try:
                    path.unlink()
                except OSError:
                    pass        # Windows: παίζει αυτή τη στιγμή· σβήνεται την επόμενη φορά

    def missing(self, catalog: dict | None = None) -> dict[str, dict]:
        catalog = catalog or self.catalog()
        have = self.have()
        return {sha: e for sha, e in catalog["files"].items()
                if e["kind"] != "sound" and sha not in have}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class ScenarioSync:
    """Ένα νήμα παρασκηνίου· ``trigger(host, rev)`` σε κάθε MESSAGE_SCENARIOS."""

    def __init__(self, cache: ScenarioCache, client_id: Callable[[], str],
                 tls_context: Callable[[], ssl.SSLContext], *,
                 server_name: str = DEFAULT_SERVER_NAME, port: int = UPDATE_PORT,
                 busy: Callable[[], bool] = lambda: False,
                 log: Callable[[str], None] = lambda s: print(s, flush=True),
                 retry_seconds: float = RETRY_SECONDS, idle_timeout: float = IDLE_TIMEOUT,
                 on_change: Callable[[], None] | None = None):
        self.cache = cache
        self.client_id = client_id
        self.tls_context = tls_context
        self.server_name = server_name
        self.port = port
        self.busy = busy
        self.log = log
        self.retry_seconds = retry_seconds
        self.idle_timeout = idle_timeout
        self.on_change = on_change
        self._lock = threading.Lock()
        self._pending: tuple[str, str] | None = None
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._verified = False
        self.last_result: str | None = None
        self.completed = threading.Event()

    def trigger(self, host: str | None, rev: str) -> None:
        if not host:
            return
        with self._lock:
            self._pending = (host, rev)
        self.completed.clear()
        self._wake.set()

    def start(self) -> "ScenarioSync":
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, daemon=True,
                                            name="client-scenarios")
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
            host, rev = pending
            try:
                self.last_result = self.run_once(host, rev)
                with self._lock:
                    if self._pending == pending:
                        self._pending = None
                        self.completed.set()
            except (OSError, EOFError, ValueError) as exc:
                self.last_result = f"error: {exc}"
                self.log(f"[Σενάρια] Η λήψη δεν ολοκληρώθηκε: {exc}· νέα προσπάθεια σε "
                         f"{self.retry_seconds:.0f}s.")
                if not self._stop.wait(self.retry_seconds):
                    self._wake.set()
            except _Busy as exc:
                self.last_result = "busy"
                if not self._stop.wait(exc.seconds):
                    self._wake.set()

    def _wait_quiet(self) -> None:
        """Λήψη μόνο όταν δεν παίζει ανακοίνωση ή σενάριο."""
        while not self._stop.is_set():
            try:
                if not self.busy():
                    return
            except Exception:  # noqa: BLE001
                return
            self._stop.wait(0.5)

    def _connect(self, host: str):
        raw = socket.create_connection((host, self.port), timeout=CONNECT_TIMEOUT)
        try:
            raw.settimeout(self.idle_timeout)
            return self.tls_context().wrap_socket(raw, server_hostname=self.server_name)
        except BaseException:
            raw.close()
            raise

    def run_once(self, host: str, rev: str) -> str:
        cache = self.cache
        if not self._verified:
            cache.verify()
            self._verified = True
        # Ακόμη και με τον τρέχοντα κατάλογο και όλα τα αρχεία, σύνδεση και «scenarios-have»:
        # ο Manager κρατά τις αναφορές μόνο στη μνήμη και μετά από επανεκκίνηση έδειχνε για
        # πάντα «Λείπουν αρχεία» (εύρημα review 10/12/2026). Όπως στους ήχους (client.sounds):
        # μία σύντομη σύνδεση ανά σύνδεση ήχου· ο Manager δεν ξαναστέλνει όσο έχει αναφορά.
        self._wait_quiet()
        changed = False
        with self._connect(host) as stream:
            send_message(stream, scenarios_message(self.client_id(), cache.rev))
            header = parse_scenarios_ok(read_message(stream))
            data = read_exact(stream, header["size"])
            if header["rev"] != cache.rev:
                cache.save_catalog(data, header["rev"])
                changed = True
                self.log(f"[Σενάρια] Νέος κατάλογος: {len(cache.catalog()['scenarios'])} "
                         f"σενάρια.")
            for sha, entry in sorted(cache.missing().items()):
                self._wait_quiet()
                self._download(stream, sha, entry)
                changed = True
                self.log(f"[Σενάρια] Λήφθηκε αρχείο {sha[:12]}… ({entry['size']} bytes)")
            have = json.dumps(sorted(cache.have()), separators=(",", ":")).encode("ascii")
            send_message(stream, {"type": "scenarios-have", "rev": cache.rev,
                                  "size": len(have)}, have)
            if read_message(stream).get("type") != "ok":
                raise UpdateProtocolError("Ο Manager δεν επιβεβαίωσε τα σενάρια")
        cache.remove_unused()
        if changed and self.on_change is not None:
            self.on_change()
        return "downloaded" if changed else "current"

    def _download(self, stream, sha: str, entry: dict) -> None:
        size = entry["size"]
        self.cache.files_dir.mkdir(parents=True, exist_ok=True)
        partial = self.cache.files_dir / f"{sha}.part"
        digest = hashlib.sha256()
        offset = 0
        try:
            with open(partial, "wb") as handle:
                while offset < size:
                    send_message(stream, {"type": "get-media", "sha256": sha, "offset": offset})
                    reply = read_message(stream)
                    kind = reply.get("type")
                    if kind == "busy":
                        retry = reply.get("retry")
                        raise _Busy(float(retry) if type(retry) is int and 0 < retry <= 300
                                    else 10.0)
                    if kind != "media-data" or reply.get("sha256") != sha or \
                            reply.get("offset") != offset or type(reply.get("size")) is not int \
                            or not 0 < reply["size"] <= size - offset:
                        raise UpdateProtocolError(reply.get("reason") or "Άκυρη απάντηση αρχείου")
                    chunk = read_exact(stream, reply["size"])
                    digest.update(chunk)
                    handle.write(chunk)
                    offset += len(chunk)
            if digest.hexdigest() != sha:
                raise ValueError("Το αρχείο δεν ταιριάζει με το SHA-256 του Manager")
            os.replace(partial, self.cache.path(sha, entry["ext"]))
        finally:
            partial.unlink(missing_ok=True)


class _Busy(Exception):
    def __init__(self, seconds: float):
        super().__init__("busy")
        self.seconds = seconds


__all__ = ["ScenarioCache", "ScenarioSync", "MAX_CATALOG_BYTES", "EXTS"]
