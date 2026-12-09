"""Λήψη ενημερώσεων Client από τον Manager (Φάση 5B2a/5B2c, docs/phase5.md §5.3–5.4).

Σε κάθε σύνδεση/επανασύνδεση (και όταν ο Manager το ζητήσει με UPDATE_CHECK) ο Client
στέλνει CHECK στη θύρα 50560 με mTLS. Αν υπάρχει νεότερη έκδοση:

1. παίρνει το ``manifest.json`` με την υπογραφή του και τα ελέγχει **εδώ** (ενσωματωμένο
   κλειδί, όχι downgrade, συμβατός updater) πριν κατεβάσει οτιδήποτε άλλο·
2. χτίζει τη νέα έκδοση στο ``staging\\<έκδοση>\\tree``: τα αρχεία με ίδιο SHA-256 στην
   έκδοση που τρέχει τα **αντιγράφει** (η παλιά μένει ανέπαφη για rollback), τα υπόλοιπα
   τα κατεβάζει ένα ένα με συνέχιση από offset· όσο παίζει ανακοίνωση δεν ζητείται
   επόμενο κομμάτι (η σύνδεση κλείνει και η λήψη συνεχίζει μετά)·
3. κάθε αρχείο ελέγχεται με μέγεθος και SHA-256 του υπογεγραμμένου manifest· μετά
   μετονομασία σε ``versions\\<έκδοση>``·
4. REPORT «ready». Την εναλλαγή έκδοσης την κάνει ο supervisor (5B2b).

Ο Client δεν εμπιστεύεται ούτε τον Manager ούτε το δίκτυο: μόνο την υπογραφή.
"""
from __future__ import annotations

from collections.abc import Callable
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import socket
import ssl
import threading
import time

from client.install_paths import Layout, atomic_write_json
from shared.identity import CONNECTION_PROTOCOL
from shared.package import UPDATER_VERSION, PackageError, check_version, verify_manifest
from shared.transport_security import DEFAULT_SERVER_NAME
from shared.update_protocol import (CHUNK_BYTES, IDLE_TIMEOUT, MAX_MANIFEST_BYTES,
                                    MAX_SIGNATURE_BYTES, UPDATE_PORT, UpdateProtocolError,
                                    check_message, parse_offer, read_exact, read_message,
                                    report_message, send_message)
from shared.version import parse_version

STAGING = "staging"
CONNECT_TIMEOUT = 5.0
#: 5B2b: εναλλαγή μόνο 10 s μετά το τέλος της τελευταίας ανακοίνωσης (§5.4.4).
SWITCH_QUIET_SECONDS = 10.0
#: Διακοπή στη μέση λήψης (δίκτυο/Manager): συνέχιση από το offset μετά από τόσα s.
ERROR_RETRY = 30.0


class AnnouncementState:
    """Αν παίζει τώρα ανακοίνωση (το ενημερώνει η λήψη ήχου)."""

    def __init__(self, clock=time.monotonic,
                 on_change: Callable[[bool], None] | None = None) -> None:
        self._active = threading.Event()
        self.clock = clock
        self._ended: float | None = None
        #: 5C1: αρχή/τέλος ανακοίνωσης για το ιστορικό του Client (μόνο στις αλλαγές).
        self.on_change = on_change

    def set(self, active: bool) -> None:
        was = self._active.is_set()
        if active:
            self._active.set()
        else:
            if was:
                self._ended = self.clock()
            self._active.clear()
        if was != active and self.on_change is not None:
            try:
                self.on_change(active)
            except Exception:  # noqa: BLE001 — ποτέ διακοπή του ήχου από το ιστορικό
                pass

    def quiet_for(self) -> float:
        """Δευτερόλεπτα χωρίς ανακοίνωση (από το τελευταίο τέλος· άπειρο αν καμία)."""
        if self._active.is_set():
            return 0.0
        return float("inf") if self._ended is None else self.clock() - self._ended

    @property
    def active(self) -> bool:
        return self._active.is_set()


class BusyState:
    """Σενάρια: «απασχολημένος» = ανακοίνωση ή σενάριο που τρέχει (όχι λήψεις τότε).

    Ίδιο συμβόλαιο με την AnnouncementState (``active``, ``quiet_for``) για Updater/SoundSync.
    """

    def __init__(self, announcement: AnnouncementState, busy: Callable[[], bool]):
        self.announcement = announcement
        self.busy = busy

    @property
    def active(self) -> bool:
        return self.announcement.active or bool(self.busy())

    def quiet_for(self) -> float:
        return 0.0 if self.busy() else self.announcement.quiet_for()


class Retry(Exception):
    def __init__(self, seconds: float, reason: str):
        super().__init__(reason)
        self.seconds = seconds


class Updater:
    """Ένα νήμα παρασκηνίου· ``trigger(host)`` ζητά έλεγχο στον Manager ``host``."""

    def __init__(self, layout: Layout, client_id: str, tls_context: ssl.SSLContext, *,
                 server_name: str = DEFAULT_SERVER_NAME, port: int = UPDATE_PORT,
                 trusted_keys=None, announcement: AnnouncementState | None = None,
                 log: Callable[[str], None] = lambda s: print(s, flush=True),
                 idle_timeout: float = IDLE_TIMEOUT, pause_poll: float = 0.5,
                 error_retry: float = ERROR_RETRY,
                 switch_quiet: float = SWITCH_QUIET_SECONDS,
                 send_command: Callable | None = None,
                 on_state: Callable[..., None] | None = None):
        self.layout = layout
        #: 5C1: (state, version, detail, progress) για το παράθυρο του Client.
        self.on_state = on_state
        self.client_id = client_id
        self.tls_context = tls_context
        self.server_name = server_name
        self.port = port
        self.trusted_keys = trusted_keys
        self.announcement = announcement or AnnouncementState()
        self.log = log
        self.idle_timeout = idle_timeout
        self.pause_poll = pause_poll
        self.error_retry = error_retry
        self.switch_quiet = switch_quiet
        if send_command is None:
            from client.supervisor import send_command
        self.send_command = send_command
        self.ready_version: str | None = None
        self._downloading = False
        self._host: str | None = None
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_result: str | None = None

    @property
    def staging(self) -> Path:
        return self.layout.home / STAGING

    # -- νήμα ------------------------------------------------------------------------
    def trigger(self, host: str | None) -> None:
        if host:
            self._host = host
            self._wake.set()

    def start(self) -> "Updater":
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, daemon=True,
                                            name="client-updater")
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
            host = self._host
            try:
                self.last_result = self.run_once(host)
                if self.last_result == "none":
                    self._notify("current", None)
                if self.last_result == "ready" and self.ready_version:
                    self.request_switch(self.ready_version)
            except Retry as exc:
                self.last_result = f"retry: {exc}"
                self.log(f"[Ενημέρωση] {exc}· νέα προσπάθεια σε {exc.seconds:.0f}s.")
                if not self._stop.wait(exc.seconds):
                    self._wake.set()
            except (OSError, EOFError, ValueError) as exc:
                self.last_result = f"error: {exc}"
                if self._downloading:
                    # Μισή λήψη: συνέχιση από το offset χωρίς να περιμένουμε επανασύνδεση.
                    self.log(f"[Ενημέρωση] Η λήψη διακόπηκε: {exc}· συνέχιση σε "
                             f"{self.error_retry:.0f}s.")
                    if not self._stop.wait(self.error_retry):
                        self._wake.set()
                else:
                    # Ο Manager θα ξαναελεγχθεί στην επόμενη σύνδεση ή όταν το ζητήσει.
                    self.log(f"[Ενημέρωση] Ο έλεγχος δεν ολοκληρώθηκε: {exc}")
            finally:
                self._downloading = False

    # -- ένας έλεγχος ------------------------------------------------------------------
    def _connect(self, host: str):
        raw = socket.create_connection((host, self.port), timeout=CONNECT_TIMEOUT)
        try:
            raw.settimeout(self.idle_timeout)
            return self.tls_context.wrap_socket(raw, server_hostname=self.server_name)
        except BaseException:
            raw.close()
            raise

    def _notify(self, state: str, version: str | None, detail: str = "",
                progress: int | None = None) -> None:
        if self.on_state is not None:
            try:
                self.on_state(state, version, detail, progress)
            except Exception:  # noqa: BLE001 — το GUI δεν σταματά την ενημέρωση
                pass

    def _report(self, stream, state: str, version: str | None, detail: str = "") -> None:
        self._notify(state, version, detail)
        send_message(stream, report_message(state, version, detail))
        reply = read_message(stream)
        if reply.get("type") != "ok":
            raise UpdateProtocolError("Ο Manager δεν επιβεβαίωσε την αναφορά")

    def _mark_failed(self, version: str) -> None:
        state = self.layout.read_current()
        if state is None or version in state["failed"]:
            return
        state["failed"] = (state["failed"] + [version])[-20:]
        atomic_write_json(self.layout.current_file, state)

    def installed_version(self, state: dict) -> str:
        """Η έκδοση που τρέχει: ο supervisor τη δίνει στο περιβάλλον (και στη δοκιμή)."""
        from client.supervisor import VERSION_ENV
        running = os.environ.get(VERSION_ENV)
        try:
            parse_version(running)
            return running
        except ValueError:
            return state["current"]

    def _send_result(self, stream) -> None:
        """5B2b: αποτέλεσμα εναλλαγής από τον supervisor (update-result.json) στον Manager."""
        from client.supervisor import RESULT_FILE
        path = self.layout.home / RESULT_FILE
        try:
            result = json.loads(path.read_text(encoding="utf-8"))
            version = result["version"]
            parse_version(version)
        except FileNotFoundError:
            return
        except (OSError, ValueError, KeyError, TypeError):
            path.unlink(missing_ok=True)
            return
        state = "installed" if result.get("ok") else "failed"
        self._report(stream, state, version, str(result.get("reason") or "")[:300])
        path.unlink(missing_ok=True)

    def request_switch(self, version: str) -> bool:
        """Ζητά από τον supervisor εναλλαγή όταν δεν παίζει ανακοίνωση εδώ και 10 s."""
        waited = False
        while not self._stop.is_set():
            if self.announcement.quiet_for() >= self.switch_quiet:
                break
            if not waited:
                self.log(f"[Ενημέρωση] Η εναλλαγή στην {version} περιμένει το τέλος της "
                         "ανακοίνωσης (+10 s).")
                waited = True
            time.sleep(self.pause_poll)
        if self._stop.is_set():
            return False
        try:
            answer = self.send_command(self.layout, "switch", version=version)
        except OSError as exc:
            self.log(f"[Ενημέρωση] Χωρίς supervisor δεν γίνεται εναλλαγή: {exc}")
            return False
        if not answer.get("ok"):
            self.log(f"[Ενημέρωση] Ο supervisor δεν έκανε εναλλαγή: {answer.get('error')}")
            return False
        self.log(f"[Ενημέρωση] Εναλλαγή στην έκδοση {version}.")
        return True

    #: Πόσο περιμένει ο έλεγχος το commit της δοκιμής (update-result.json) μετά τη σύνδεση.
    COMMIT_WAIT_SECONDS = 10.0

    def _settled_state(self) -> dict | None:
        """current.json, αφού ολοκληρωθεί η δοκιμή που μόλις συνδέθηκε.

        Ο έλεγχος γίνεται αμέσως μετά τη σύνδεση, ενώ ο supervisor κάνει commit λίγο μετά
        (όταν μάθει τη σύνδεση) και τότε γράφει το update-result.json. Χωρίς αναμονή ο
        Manager έβλεπε «current» και το «installed» έμενε για τον επόμενο έλεγχο.
        """
        state = self.layout.read_current()
        deadline = time.monotonic() + self.COMMIT_WAIT_SECONDS
        while (state is not None and state.get("trial") and not self._stop.is_set()
               and time.monotonic() < deadline):
            time.sleep(0.2)
            state = self.layout.read_current()
        return state

    def run_once(self, host: str) -> str:
        state = self._settled_state()
        if state is None:
            return "not-installed"
        installed = self.installed_version(state)
        self.ready_version = None
        with self._connect(host) as stream:
            send_message(stream, check_message(self.client_id, installed,
                                               updater=UPDATER_VERSION,
                                               protocol=CONNECTION_PROTOCOL,
                                               failed=state["failed"]))
            offer = parse_offer(read_message(stream))
            self._send_result(stream)
            if offer is None:
                return "none"
            version = offer["version"]
            if version in state["failed"]:
                self._notify("failed", version)
                return "failed-before"
            if \
                    parse_version(version) <= parse_version(installed):
                return "none"   # ο Manager δεν μπορεί να επιβάλει downgrade
            if (self.layout.version_dir(version) / "VERSION").is_file():
                self._report(stream, "ready", version)
                self.ready_version = version
                return "ready"
            self._downloading = True
            try:
                manifest = self._manifest(stream, offer, installed)
            except PackageError as exc:
                return self._rejected(stream, version, exc)
            except _Transfer as exc:
                return self._transfer_failed(stream, version, exc)
        # Αντιγραφή/έλεγχος τοπικά χωρίς ανοιχτή σύνδεση: ο Manager κλείνει σύνδεση που μένει
        # αδρανής 30 s, και σε αργό υπολογιστή αυτό κρατά περισσότερο (VM Windows 10, 28/11/2026).
        return self._fetch(host, offer, manifest, installed)

    def _session(self, host: str, offer: dict):
        """Νέα σύνδεση για το ίδιο πακέτο (check → ίδιο offer), μετά από τοπική δουλειά."""
        stream = self._connect(host)
        try:
            state = self.layout.read_current() or {"current": None, "failed": []}
            send_message(stream, check_message(self.client_id, self.installed_version(state),
                                               updater=UPDATER_VERSION,
                                               protocol=CONNECTION_PROTOCOL,
                                               failed=state["failed"]))
            again = parse_offer(read_message(stream))
            if again is None or again["version"] != offer["version"] or \
                    again["sha256"] != offer["sha256"]:
                raise Retry(0, f"Ο Manager άλλαξε πακέτο κατά τη λήψη της {offer['version']}")
        except BaseException:
            stream.close()
            raise
        return stream

    def _report_new(self, host: str, offer: dict, state: str, detail: str) -> None:
        """Αναφορά αποτυχίας σε νέα σύνδεση (best effort)."""
        try:
            with self._session(host, offer) as stream:
                self._report(stream, state, offer["version"], detail)
        except (OSError, EOFError, ValueError, Retry):
            self._notify(state, offer["version"], detail)

    def _rejected(self, stream, version: str, exc: Exception) -> str:
        # Υπογραφή/περιεχόμενο: δεν ξανακατεβαίνει μέχρι να υπάρξει νεότερη έκδοση.
        self._mark_failed(version)
        self._cleanup(version)
        self.log(f"[Ενημέρωση] Απορρίφθηκε η έκδοση {version}: {exc}")
        if stream is not None:
            self._report(stream, "failed", version, str(exc))
        return "failed"

    def _transfer_failed(self, stream, version: str, exc: Exception) -> str:
        # Μπορεί να φταίει μόνο η μεταφορά: ξαναδοκιμάζεται στον επόμενο έλεγχο.
        self.log(f"[Ενημέρωση] {exc}· νέα προσπάθεια στον επόμενο έλεγχο.")
        if stream is not None:
            self._report(stream, "failed", version, str(exc))
        return "failed"

    # -- λήψη (5B2c: μόνο τα αρχεία που άλλαξαν) -------------------------------------
    def _work_dir(self, offer: dict) -> Path:
        """``staging\\<έκδοση>`` συνεχίζεται μόνο για το ίδιο ακριβώς manifest."""
        self.staging.mkdir(parents=True, exist_ok=True)
        work = self.staging / offer["version"]
        meta = self.staging / f"{offer['version']}.json"
        try:
            known = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            known = None
        expected = {"sha256": offer["sha256"]}
        if known != expected:
            shutil.rmtree(work, ignore_errors=True)
            atomic_write_json(meta, expected)
        for other in self.staging.iterdir():   # παλιότερες μισές λήψεις
            if other.name not in (work.name, meta.name):
                if other.is_dir():
                    shutil.rmtree(other, ignore_errors=True)
                else:
                    other.unlink(missing_ok=True)
        work.mkdir(exist_ok=True)
        return work

    def _manifest(self, stream, offer: dict, installed: str) -> dict:
        send_message(stream, {"type": "get-manifest", "version": offer["version"]})
        reply = read_message(stream)
        if reply.get("type") == "error":
            raise UpdateProtocolError(f"Manager: {reply.get('reason')}")
        size, sig_size = reply.get("size"), reply.get("sig_size")
        if reply.get("type") != "manifest" or type(size) is not int or \
                type(sig_size) is not int or not 0 < size <= MAX_MANIFEST_BYTES or \
                not 0 < sig_size <= MAX_SIGNATURE_BYTES:
            raise UpdateProtocolError("Άκυρο manifest ενημέρωσης")
        data = read_exact(stream, size)
        signature = read_exact(stream, sig_size)
        if hashlib.sha256(data).hexdigest() != offer["sha256"]:
            raise _Transfer("Λάθος SHA-256 manifest")
        manifest = verify_manifest(data, signature, trusted_keys=self.trusted_keys)
        if manifest["version"] != offer["version"]:
            raise PackageError(f"Το manifest είναι για την έκδοση {manifest['version']}")
        check_version(manifest, installed, UPDATER_VERSION)
        return manifest

    def _fetch(self, host: str, offer: dict, manifest: dict, installed: str) -> str:
        version = offer["version"]
        try:
            work = self._work_dir(offer)
            tree = work / "tree"
            needed, linked, copied, trusted = self._prepare(tree, manifest, installed)
            total = sum(item["size"] for item in manifest["files"])
            need = sum(item["size"] for item in needed)
            count = len(manifest["files"])
            self.log(f"[Ενημέρωση] Λήψη έκδοσης {version}: {len(needed)} από {count} αρχεία "
                     f"({_amount(need)} από {_amount(total)}), από την {installed}: "
                     f"{linked} με hard link, {copied} αντιγράφηκαν.")
            if needed:
                with self._session(host, offer) as stream:
                    self._report(stream, "downloading", version,
                                 f"{len(needed)} από {count} αρχεία, {_amount(need)} από "
                                 f"{_amount(total)}")
                    done = 0
                    for item in needed:
                        self._download_file(stream, version, item, work, tree, done, need)
                        done += item["size"]
            self._finish(tree, manifest, version, trusted)
        except PackageError as exc:
            self._rejected(None, version, exc)
            self._report_new(host, offer, "failed", str(exc))
            return "failed"
        except _Transfer as exc:
            self._transfer_failed(None, version, exc)
            self._report_new(host, offer, "failed", str(exc))
            return "failed"
        self._cleanup(version)
        self.log(f"[Ενημέρωση] Η έκδοση {version} επαληθεύτηκε και είναι έτοιμη.")
        self.ready_version = version
        try:
            with self._session(host, offer) as stream:
                self._report(stream, "ready", version)
        except (OSError, EOFError, ValueError, Retry) as exc:
            # Η έκδοση είναι έτοιμη στον δίσκο· ο Manager θα το μάθει στον επόμενο έλεγχο.
            self.log(f"[Ενημέρωση] Η αναφορά «έτοιμη» δεν στάλθηκε: {exc}")
        return "ready"

    def _prepare(self, tree: Path, manifest: dict, installed: str) -> tuple[list, int, int, set]:
        """Τι λείπει. Ό,τι υπάρχει ίδιο στην έκδοση που τρέχει γίνεται hard link (NTFS, χωρίς
        admin: ούτε αντιγραφή ούτε διπλός χώρος)· αλλιώς αντιγραφή με έλεγχο SHA-256."""
        source = self.layout.version_dir(installed)
        needed, linked, copied, trusted = [], 0, 0, set()
        cache = self._load_hash_cache()
        used: dict = {}
        for item in manifest["files"]:
            target = _within(tree, item["path"])
            if item["size"] == 0:
                if not _matches(target, item):
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(b"")
                    if not _matches(target, item):
                        raise PackageError(f"Λάθος SHA-256 κενού αρχείου: {item['path']}")
                continue
            origin = _within(source, item["path"])
            digest = _cached_sha256(origin, item["size"], cache, used)
            if digest == item["sha256"] and _link(origin, target):
                linked += 1
                trusted.add(item["path"])
                continue
            if _matches(target, item):
                continue
            if _copy_verified(origin, target, item):
                copied += 1
                continue
            needed.append(item)
        self._hash_cache = used
        return needed, linked, copied, trusted

    # -- SHA-256 των αρχείων της έκδοσης που τρέχει (για να μην ξαναδιαβάζονται κάθε φορά) --
    def _load_hash_cache(self) -> dict:
        try:
            data = json.loads((self.layout.home / HASH_CACHE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _save_hash_cache(self, tree: Path, manifest: dict, trusted) -> None:
        """Κρατά τα hashes της νέας έκδοσης (hard links: ίδιο μέγεθος/mtime με την πηγή)."""
        cache = dict(getattr(self, "_hash_cache", {}) or {})
        for item in manifest["files"]:
            if item["path"] not in trusted:
                continue
            path = _within(tree, item["path"])
            try:
                info = path.stat()
            except OSError:
                continue
            cache[str(path)] = [info.st_size, info.st_mtime_ns, item["sha256"]]
        try:
            atomic_write_json(self.layout.home / HASH_CACHE, cache)
        except OSError:
            pass

    def _download_file(self, stream, version: str, item: dict, work: Path, tree: Path,
                       done: int, need: int) -> None:
        # Μισό αρχείο με όνομα το SHA-256 του: συνεχίζεται μόνο για το ίδιο περιεχόμενο.
        partial = work / "partial"
        partial.mkdir(exist_ok=True)
        part = partial / f"{item['sha256']}.part"
        if part.exists() and part.stat().st_size > item["size"]:
            part.unlink()
        offset = part.stat().st_size if part.exists() else 0
        if offset:
            self.log(f"[Ενημέρωση] Συνέχιση λήψης {version}: {item['path']} από "
                     f"{offset * 100 // item['size']}%")
        size = item["size"]
        with open(part, "ab") as sink:
            while offset < size:
                if self.announcement.active:
                    self._report(stream, "waiting", version, "ανακοίνωση σε εξέλιξη")
                    stream.close()
                    self.log("[Ενημέρωση] Παύση λήψης όσο παίζει ανακοίνωση.")
                    while self.announcement.active and not self._stop.is_set():
                        time.sleep(self.pause_poll)
                    raise Retry(0, f"Συνέχεια λήψης {version} μετά την ανακοίνωση")
                progress = (done + offset) * 100 // need if need else 100
                self._notify("downloading", version, "", min(100, progress))
                send_message(stream, {"type": "get-file", "version": version,
                                      "path": item["path"], "offset": offset,
                                      "progress": min(100, progress)})
                reply = read_message(stream)
                kind = reply.get("type")
                if kind == "busy":
                    retry = reply.get("retry")
                    seconds = retry if type(retry) is int and 1 <= retry <= 600 else 30
                    raise Retry(seconds, "Ο Manager στέλνει ήδη σε άλλους υπολογιστές")
                if kind == "error":
                    raise UpdateProtocolError(f"Manager: {reply.get('reason')}")
                length = reply.get("size")
                if kind != "data" or reply.get("path") != item["path"] or \
                        reply.get("offset") != offset or type(length) is not int or \
                        not 0 < length <= CHUNK_BYTES or offset + length > size:
                    raise UpdateProtocolError("Άκυρο κομμάτι ενημέρωσης")
                sink.write(read_exact(stream, length))
                sink.flush()
                offset += length
        if _sha256(part) != item["sha256"]:
            part.unlink(missing_ok=True)
            raise _Transfer(f"Λάθος SHA-256 λήψης: {item['path']}")
        target = _within(tree, item["path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(part, target)

    def _finish(self, tree: Path, manifest: dict, version: str, trusted=frozenset()) -> None:
        """Μόνο τα αρχεία του manifest, όλα σωστά· μετά μετονομασία σε versions\\<έκδοση>.

        Τα ``trusted`` είναι hard links σε αρχεία της έκδοσης που τρέχει (ίδια bytes, ήδη
        ελεγμένα στην εγκατάστασή της): ελέγχεται μόνο το μέγεθος, χωρίς ξανά SHA-256."""
        wanted = {item["path"] for item in manifest["files"]}
        tree.mkdir(parents=True, exist_ok=True)
        for path in sorted(tree.rglob("*"), reverse=True):
            relative = path.relative_to(tree).as_posix()
            if path.is_file() and relative not in wanted:
                path.unlink()
            elif path.is_dir() and not any(path.iterdir()):
                path.rmdir()
        for item in manifest["files"]:
            path = _within(tree, item["path"])
            if item["path"] in trusted:
                try:
                    good = path.is_file() and path.stat().st_size == item["size"]
                except OSError:
                    good = False
            else:
                good = _matches(path, item)
            if not good:
                raise _Transfer(f"Άλλαξε αρχείο στο staging: {item['path']}")
        destination = self.layout.version_dir(version)
        if destination.exists():
            shutil.rmtree(destination)   # μισή έκδοση χωρίς VERSION (π.χ. διακοπή ρεύματος)
        destination.parent.mkdir(parents=True, exist_ok=True)
        os.replace(tree, destination)
        self._save_hash_cache(destination, manifest, trusted)

    def _cleanup(self, version: str) -> None:
        shutil.rmtree(self.staging / version, ignore_errors=True)
        (self.staging / f"{version}.json").unlink(missing_ok=True)


HASH_CACHE = "hash-cache.json"


class _Transfer(Exception):
    """Λάθος στη μεταφορά (όχι στο πακέτο): ξαναδοκιμάζεται, δεν μπαίνει στα failed."""


def _amount(size: int) -> str:
    if size < 1024 * 1024:
        return f"{max(1, round(size / 1024)) if size else 0} KB"
    return f"{size / 1e6:.1f} MB"


def _within(root: Path, relative: str) -> Path:
    """Η διαδρομή του manifest (ήδη ελεγμένη με safe_path) μέσα στο ``root``."""
    target = root.joinpath(*PurePosixPath(relative).parts)
    if root.resolve() not in target.resolve().parents:
        raise PackageError(f"Μη ασφαλής διαδρομή: {relative}")
    return target


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _matches(path: Path, item: dict) -> bool:
    try:
        return path.is_file() and path.stat().st_size == item["size"] and \
            _sha256(path) == item["sha256"]
    except OSError:
        return False


def _link(source: Path, target: Path) -> bool:
    """Hard link (NTFS, χωρίς admin). False αν δεν γίνεται (FAT32, άλλος δίσκος, δικαιώματα):
    τότε αντιγραφή όπως πριν."""
    try:
        if target.exists():
            return os.path.samefile(source, target)
        target.parent.mkdir(parents=True, exist_ok=True)
        os.link(source, target)
        return True
    except OSError:
        return False


def _cached_sha256(path: Path, size: int, cache: dict, used: dict) -> str | None:
    """SHA-256 αρχείου της έκδοσης που τρέχει· από την cache αν μέγεθος και mtime δεν άλλαξαν."""
    try:
        info = path.stat()
    except OSError:
        return None
    if not path.is_file() or info.st_size != size:
        return None
    key = str(path)
    entry = cache.get(key)
    if isinstance(entry, list) and len(entry) == 3 and entry[0] == info.st_size and \
            entry[1] == info.st_mtime_ns and isinstance(entry[2], str):
        digest = entry[2]
    else:
        try:
            digest = _sha256(path)
        except OSError:
            return None
    used[key] = [info.st_size, info.st_mtime_ns, digest]
    return digest


def _copy_verified(source: Path, target: Path, item: dict) -> bool:
    """Αντιγραφή (όχι μετακίνηση) από την τρέχουσα έκδοση, με έλεγχο SHA-256 καθώς γράφει."""
    try:
        if not source.is_file() or source.stat().st_size != item["size"]:
            return False
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(target.name + ".copy")
        digest = hashlib.sha256()
        with open(source, "rb") as reader, open(temp, "wb") as writer:
            for chunk in iter(lambda: reader.read(1024 * 1024), b""):
                digest.update(chunk)
                writer.write(chunk)
        if digest.hexdigest() != item["sha256"]:
            temp.unlink(missing_ok=True)
            return False
        os.replace(temp, target)
        return True
    except OSError:
        return False


def peer_host(connection) -> str | None:
    """IP του Manager της σύνδεσης ήχου (εκεί είναι και η θύρα ενημερώσεων)."""
    getter = getattr(connection, "getpeername", None)
    try:
        return getter()[0] if getter else None
    except (OSError, IndexError, TypeError):
        return None

