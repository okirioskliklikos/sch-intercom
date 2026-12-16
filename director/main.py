"""Director: μία λήψη μικροφώνου, μετάδοση σε πολλούς TCP Clients.

ΠΡΟΣΟΧΗ: πειραματικό mTLS v5 με υπογεγραμμένο μητρώο Clients.
Η δικτυακή εγγραφή και το GUI έγκρισης δεν έχουν υλοποιηθεί ακόμη.
"""

import argparse
from contextlib import ExitStack
from functools import partial
import os
import ssl
import subprocess
import sys
from pathlib import Path
import queue
import secrets
import socket
import threading
import time
import uuid

from director.backup import BackupError, ensure_no_interrupted_restore, manager_lock, rollback
from director.broadcast import AudioBroadcaster, MAX_CLIENTS
from director.registry_reports import RegistryReports, ReportedRegistry
from shared.manager_key import ManagerKeyError, migrate as migrate_manager_key, password_path
from director.security import LastSeenStore, last_seen_path, track_last_seen
from shared.client_registry import RegistryError, SignedClientRegistry, digest
from director.manager_state import (RoleError, PROMOTE_WARNING, acknowledge,
                                    change_role, describe, load as load_manager_state,
                                    path_for as manager_state_path, require_primary)
from director.serving import ServingConflict, ServingController, SocketServingService
from director.registry_sync import (apply_from_file, examine, export_registry,
                                    status as registry_export_status, _display as show_registry_preview)
from shared.discovery import BeaconWatcher
from shared.update_protocol import UPDATE_PORT
from shared.enrollment import EnrollmentServer, ENROLL_PORT, SPONSOR_RESET
from shared.install_code import InstallCodeStore, store_path as install_code_path
from director.auto_approvals import AutoApprovals, path_for as auto_approvals_path
from director.computer_events import ComputerEvents, approved_hook
from shared.discovery import announce, director_id, DISCOVERY_PORT
from shared.identity import ProtocolMismatch, receive_hello_full, send_welcome
from director.notices import address_label
from shared.change_request import DIRECTOR_FILE as CHANGES_FILE, ChangeRequests
from shared.transport_security import accept_tls, server_context
from shared.audio import BLOCK_BYTES, BLOCK_SAMPLES, CHANNELS, DEFAULT_PORT, DTYPE, SAMPLE_RATE

# Κοινή ουρά λήψης του μικροφώνου (5 x 20 ms = 100 ms).
MAX_PENDING_BLOCKS = 5
STATS_INTERVAL_SECONDS = 5


class DirectorStats:
    """Thread-safe μετρητές και προαιρετική περιοδική εμφάνιση."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.started = time.monotonic()
        self.frames = 0
        self.microphone_dropped = 0
        self.periodic = False

    def update(self, frames: int, dropped: int) -> None:
        with self._lock:
            self.frames = frames
            self.microphone_dropped = dropped

    def set_periodic(self, enabled: bool) -> None:
        with self._lock:
            self.periodic = enabled

    def periodic_enabled(self) -> bool:
        with self._lock:
            return self.periodic

    def report(self, broadcaster: AudioBroadcaster) -> str:
        with self._lock:
            frames, lost = self.frames, self.microphone_dropped
        elapsed = time.monotonic() - self.started
        return (
            f"[Manager] {frames} blocks / {elapsed:.1f}s | "
            f"χαμένα μικροφώνου: {lost} | "
            f"χαμένα ουρών Clients: {broadcaster.dropped} | "
            f"Clients: {broadcaster.client_count}"
        )


def periodic_stats(stats: DirectorStats, broadcaster: AudioBroadcaster,
                   stop: threading.Event) -> None:
    while not stop.wait(STATS_INTERVAL_SECONDS):
        if stats.periodic_enabled():
            print(stats.report(broadcaster), flush=True)


def show_help() -> str:
    return """Διαθέσιμες εντολές:
  help, ?       Εμφάνιση διαθέσιμων εντολών
  status        Ρόλος/εξυπηρέτηση/μητρώο και Online/Offline Clients
  stats         Εμφάνιση στατιστικών μία φορά
  stats on      Στατιστικά κάθε 5 δευτερόλεπτα
  stats off     Διακοπή περιοδικών στατιστικών (προεπιλογή)
  all           Μετάδοση σε όλους τους Clients
  none          Παύση ομιλίας προς όλους
  announce [αίθουσα ...]  Ανακοίνωση με ήχους: ήχος έναρξης, φωνή (σε όλους ή στις αίθουσες)
  announce [αίθουσα ...] --with|--end <κείμενο>  Με κείμενο μαζί με την ανακοίνωση ή στο τέλος
  announce stop Λήξη ανακοίνωσης με ήχο λήξης (πριν από τη φωνή: ακύρωση χωρίς ήχο)
  room <όνομα>  Μετάδοση σε μία ή περισσότερες αίθουσες
  client <UUID> Μετάδοση σε έναν ή περισσότερους Clients
  revoke <UUID> [new-code]  Ανάκληση μόνο αυτού του Client και άμεση αποσύνδεσή του
                 (new-code: και νέος κωδικός εγκατάστασης)
  install-code   Κωδικός εγκατάστασης, από πότε ισχύει και πόσες φορές χρησιμοποιήθηκε
  install-code new confirm  Νέος κωδικός εγκατάστασης (ο τωρινός παύει αμέσως)
  approvals      Αυτόματες εγκρίσεις (κωδικός, κλώνος, νέα ταυτότητα)· approvals ok: Εντάξει σε όλες
  new-identity <UUID> <IP> [<αίθουσα> <όνομα>]  Νέα ταυτότητα στον υπολογιστή της IP
                 (σε διπλή ταυτότητα· χωρίς αίθουσα/όνομα: τα τρέχοντα)
  changes        Αιτήματα αλλαγής αίθουσας/ονόματος από υπολογιστές (χωρίς κωδικό)
  approve-change <ID> / deny-change <ID>  Έγκριση/απόρριψη αιτήματος αλλαγής
                 (ID = οι 8 πρώτοι χαρακτήρες του UUID)
  set-room <UUID> <αίθουσα>  Αλλαγή αίθουσας χωρίς νέο κλειδί
  set-name <UUID> <όνομα>    Αλλαγή ονόματος χωρίς νέο κλειδί
  serve on [force] / serve off      Έναρξη/διακοπή εξυπηρέτησης
  role primary confirm / role backup confirm  Αλλαγή ρόλου
  notice ok       Επιβεβαίωση ειδοποίησης μετά από restore
  registry export <φάκελος ή αρχείο>   Εξαγωγή υπογεγραμμένου μητρώου
  registry import <αρχείο> [confirm]  Εισαγωγή νεότερου μητρώου
  registry import <αρχείο> merge [prefer-incoming] confirm  Συγχώνευση
  registry accept-current [confirm]   Συνέχεια με αυτό το μητρώο (νεότερο που ανέφεραν
                                      Clients θεωρείται χαμένο· μόνο Κύριος)
  announce ... --duck|--same|--pause  Όσο τρέχει σενάριο: χαμηλώνει / ίδια ένταση / παύση
  scenario list | status | run <όνομα> | next | stop   Σενάρια (next = «Συνέχεια»)
  confirm [αίθουσα ...]  Επιβεβαίωση ακρόασης («Παρακαλώ, ακούσατε…;», 2 λεπτά)·
                 confirm status / confirm clear
  sounds        Ήχοι ανακοινώσεων και σε πόσες ενεργές αίθουσες έχουν φτάσει
                 (αλλαγή: python -m director.sounds set/default)
  quit          Τερματισμός Director"""




def stream_microphone(broadcaster: AudioBroadcaster, *, device: int | None = None,
                      latency: str | float = "low", stop: threading.Event | None = None,
                      stats: DirectorStats | None = None,
                      level_callback=None, ready_callback=None) -> None:
    import sounddevice as sd

    pending: queue.Queue[tuple[int, bytes]] = queue.Queue(maxsize=MAX_PENDING_BLOCKS)
    dropped = 0

    def on_audio(indata, frames, timestamp, status):
        nonlocal dropped
        if status:
            print(f"[ήχος] {status}", flush=True)
        if frames != BLOCK_SAMPLES:
            return
        block = bytes(indata)
        if level_callback is not None:
            # Η στάθμη είναι ένδειξη λήψης μικροφώνου, όχι επιβεβαίωση
            # ότι ακούστηκε η ανακοίνωση σε κάποιον Client.
            samples = memoryview(block).cast("h")
            peak = max((abs(sample) for sample in samples), default=0) / 32768
            level_callback(min(1.0, peak))
        if len(block) != BLOCK_BYTES:
            return
        item = (time.monotonic_ns() // 1000, block)
        try:
            pending.put_nowait(item)
        except queue.Full:
            dropped += 1
            try:
                pending.get_nowait()
                pending.put_nowait(item)
            except queue.Empty:
                pass

    frames_sent = 0
    with sd.RawInputStream(
        samplerate=SAMPLE_RATE, channels=CHANNELS, dtype=DTYPE,
        blocksize=BLOCK_SAMPLES, device=device, latency=latency, callback=on_audio,
    ) as microphone:
        if ready_callback is not None:
            ready_callback()
        print(
            f"Μικρόφωνο ενεργό — μιλήστε. Ctrl+C για τερματισμό. "
            f"Καθυστέρηση κάρτας ήχου {microphone.latency * 1000:.0f} ms",
            flush=True,
        )
        while stop is None or not stop.is_set():
            try:
                captured_us, block = pending.get(timeout=0.2)
            except queue.Empty:
                continue
            broadcaster.publish(block, captured_us)
            frames_sent += 1
            if stats is not None:
                stats.update(frames_sent, dropped)


#: 4.4: ήπια μελωδία για τον έλεγχο με το αυτί (C4 E4 G4 C5 G4 E4, 400 ms η νότα, με
#: απαλή αρχή/τέλος κάθε νότας): κλικ και κενά ακούγονται εύκολα, χωρίς να κουράζει.
MELODY_HZ = (261.63, 329.63, 392.0, 523.25, 392.0, 329.63)
MELODY_NOTE_BLOCKS = 20
MELODY_FADE_SAMPLES = 1600      # 100 ms
MELODY_AMPLITUDE = 1200


#: --test-tone speech: 1,5 s χαμηλός τόνος (RMS ~−35 dBFS, πάνω από το όριο σιωπής του
#: Client), 0,5 s σιωπή, ώστε η προσαρμοζόμενη ουρά να επιστρέφει μόνο στις «παύσεις».
SPEECH_HZ = 220.0
SPEECH_AMPLITUDE = 600
SPEECH_ON_BLOCKS = 75
SPEECH_CYCLE_BLOCKS = 100


def stream_test_tone(broadcaster: AudioBroadcaster, *, stop: threading.Event | None = None,
                     stats: DirectorStats | None = None, melody: bool = False,
                     report=None, silent: bool = False, speech: bool = False) -> None:
    """Μόνο για αυτόματες πραγματικές δοκιμές (κρυφό ``--test-tone``): σταθερός, χαμηλός
    τόνος 440 Hz σε πραγματικό χρόνο αντί για μικρόφωνο, ώστε η δοκιμή να μην εξαρτάται
    από συσκευή εισόδου ή άδεια μικροφώνου. ``melody``: νότες αντί για σταθερό τόνο (4.4).
    ``report``: TestReport· ένα γεγονός «pub» ανά block (αύξων, χρόνος, παραλήπτες).
    ``speech``: σαν ομιλία για την προσαρμοζόμενη ουρά: χαμηλός τόνος 1,5 s, παύση 0,5 s."""
    import math

    samples = BLOCK_BYTES // 2
    period = BLOCK_SAMPLES / SAMPLE_RATE
    angle = 0.0
    frames_sent = 0
    next_at = time.monotonic()
    amplitude = (0 if silent else MELODY_AMPLITUDE if melody
                 else SPEECH_AMPLITUDE if speech else 800)
    print("Πηγή δοκιμής ενεργή (" + ("σιωπή" if silent else "μελωδία" if melody
                                     else "ομιλία: τόνος/παύση" if speech
                                     else "τόνος 440 Hz") + ", όχι μικρόφωνο).", flush=True)
    while stop is None or not stop.is_set():
        frequency = (MELODY_HZ[(frames_sent // MELODY_NOTE_BLOCKS) % len(MELODY_HZ)]
                     if melody else SPEECH_HZ if speech else 440.0)
        talking = not speech or frames_sent % SPEECH_CYCLE_BLOCKS < SPEECH_ON_BLOCKS
        step = 2 * math.pi * frequency / SAMPLE_RATE
        block = bytearray()
        note_start = (frames_sent % MELODY_NOTE_BLOCKS) * samples
        note_length = MELODY_NOTE_BLOCKS * samples
        for index in range(samples):
            # Συνεχής φάση και στις αλλαγές νότας: καμία ασυνέχεια (κλικ) από την πηγή.
            gain = 1.0
            if melody:
                position = note_start + index
                gain = min(1.0, position / MELODY_FADE_SAMPLES,
                           (note_length - position) / MELODY_FADE_SAMPLES)
            if speech:
                position = (frames_sent % SPEECH_CYCLE_BLOCKS) * samples + index
                length = SPEECH_ON_BLOCKS * samples
                gain = min(1.0, position / MELODY_FADE_SAMPLES,
                           (length - position) / MELODY_FADE_SAMPLES) if talking else 0.0
            value = int(amplitude * gain * math.sin(angle + step * index))
            block += value.to_bytes(2, "little", signed=True)
        angle = (angle + step * samples) % (2 * math.pi)
        published_us = time.monotonic_ns() // 1000
        result = broadcaster.publish(bytes(block), published_us)
        if report is not None and result is not None:
            report.event("pub", t=published_us, seq=result[0], n=result[1])
        frames_sent += 1
        if stats is not None:
            stats.update(frames_sent, 0)
        next_at += period
        delay = next_at - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        else:
            next_at = time.monotonic()


#: Ταυτόχρονες προσπάθειες σύνδεσης (TLS + HELLO σε εξέλιξη), όχι όριο
#: συνδεδεμένων Clients. Οι επιπλέον κλείνουν αμέσως και ο Client ξαναδοκιμάζει
#: μετά από 5 s ±1 s (client.main.RECONNECT_DELAY_SECONDS).
MAX_PENDING_HANDSHAKES = 25
#: Ένα μήνυμα ανά τόσα δευτερόλεπτα για απορρίψεις λόγω φόρτου.
BUSY_LOG_INTERVAL_SECONDS = 5.0
HELLO_TIMEOUT_SECONDS = 2.0


def _reject_full(connection: socket.socket, broadcaster: AudioBroadcaster, client_id: str,
                 room: str, name: str) -> None:
    """4.3C1: «γεμάτος» πριν από το WELCOME· ο Client το γράφει και ξαναδοκιμάζει σε 30 s."""
    if broadcaster.note_full(client_id, room, name):
        waiting = len(broadcaster.full_waiting())
        print(f"[Manager] Όριο {broadcaster.max_clients} Clients: ο {name or client_id} "
              f"({room}) περιμένει θέση· σε αναμονή {waiting}", flush=True)
    try:
        send_welcome(connection, accepted=False, full=True)
    except OSError:
        pass
    connection.close()


def _admit_client(connection: socket.socket, address, broadcaster: AudioBroadcaster,
                  tls_context: ssl.SSLContext, *,
                  registry: SignedClientRegistry | None = None,
                  reports=None, changes: ChangeRequests | None = None) -> None:
    """TLS και HELLO ενός Client, σε δικό του νήμα ώστε να μην καθυστερεί τους άλλους."""
    # Το TLS ολοκληρώνεται πριν επιτραπεί οποιοδήποτε HELLO/PCM.
    try:
        connection = accept_tls(connection, tls_context)
        connection.settimeout(HELLO_TIMEOUT_SECONDS)
        client_id, room, seen, host = receive_hello_full(connection)
        if registry is not None:
            with registry.lock:
                reason = registry.rejection_reason(
                    connection.getpeercert(binary_form=True), client_id, room)
                if reason is not None:
                    print(f"[Manager] Μη εγκεκριμένος Client {address}: {client_id}: {reason}",
                          flush=True)
                    connection.close()
                    return
                entry = registry.approved_entry(client_id)
                if entry is None:
                    connection.close()
                    return
                if room != entry["room"]:
                    print(f"[Manager] Client {client_id}: δηλώνει {room}, "
                          f"ο Manager ορίζει {entry['room']}", flush=True)
                registry_version, registry_hash = registry.welcome_info()
                if reports is not None:
                    # 4.2D3: μόνο εγκεκριμένος Client· μόνο ένδειξη, όχι εμπιστοσύνη.
                    reports.record(client_id, seen, room=entry["room"],
                                   name=entry.get("name") or "",
                                   local_rv=registry_version, local_hash=registry_hash)
                if not broadcaster.has_room(client_id):
                    _reject_full(connection, broadcaster, client_id, entry["room"],
                                 entry.get("name") or "")
                    return
                send_welcome(connection, accepted=True, registry_version=registry_version,
                             registry_hash=registry_hash)
                status = changes.status_for(client_id) if changes is not None else None
                if not broadcaster.add_client(connection, client_id, entry["room"],
                                              address, name=entry.get("name") or "",
                                              change_status=status, host=host):
                    print(f"[Manager] Όριο Clients: {broadcaster.max_clients}", flush=True)
                return
        # Legacy isolated transport tests only; production always supplies registry.
        if not broadcaster.has_room(client_id):
            _reject_full(connection, broadcaster, client_id, room, "")
            return
        send_welcome(connection, accepted=True)
    except ProtocolMismatch as exc:
        print(f"[Manager] Απόρριψη {address}: {exc}", flush=True)
        if exc.client_version is not None:
            # Ο νεότερος/διαφορετικός Client καταλαβαίνει την απάντηση· ο παλιός όχι.
            try:
                send_welcome(connection, accepted=False)
            except OSError:
                pass
        connection.close()
        return
    except (OSError, EOFError, ValueError) as exc:
        print(f"[Manager] Μη αποδεκτή δήλωση {address}: {exc}", flush=True)
        connection.close()
        return
    if not broadcaster.add_client(connection, client_id, room, address, host=host):
        print(f"[Manager] Απόρριψη Client {address}: όριο {broadcaster.max_clients}", flush=True)


class RegistryTrust:
    """Τρέχον mTLS context ενωμένο με το μητρώο: ανάκληση και αναδημιουργία ατομικά."""

    def __init__(self, registry: SignedClientRegistry, certfile: Path, keyfile: Path):
        self.registry = registry
        self._certfile = certfile
        self._keyfile = keyfile
        self._context = registry.tls_server_context(certfile, keyfile)
        self._manager_state_path = manager_state_path(registry.path)
        self.reports = RegistryReports()
        #: 5C2: αιτήματα αλλαγής αίθουσας/ονόματος· ο broadcaster δίνεται με το ``attach``.
        self._broadcaster: AudioBroadcaster | None = None
        #: Ιστορικό: γεγονότα υπολογιστών (απόφαση χρήστη 3/12/2026)· το ``main`` βάζει
        #: το ίδιο `AnnouncementLog` με το GUI. Χωρίς αυτό: τίποτα.
        self.events = ComputerEvents(None)
        self.changes = ChangeRequests(registry.path.with_name(CHANGES_FILE),
                                      apply=self._apply_change,
                                      log=lambda line: print(line, flush=True),
                                      on_event=lambda kind, request:
                                      self.events.change(kind, request))
        #: 5C3: «Νέα ταυτότητα στο <IP>»: client_id → (token, λήξη, IP). Το token γυρίζει
        #: στο αίτημα εγγραφής της νέας ταυτότητας, ώστε να εγκριθεί χωρίς κωδικό.
        self._identity_tokens: dict[str, tuple[str, float, str]] = {}
        self._tokens_lock = threading.Lock()

    def attach(self, broadcaster: AudioBroadcaster) -> None:
        """Συνδέει τα αιτήματα αλλαγής με τις ζωντανές συνδέσεις (5C2)."""
        self._broadcaster = broadcaster
        broadcaster.on_change_request = self.change_request
        self.changes.notify = broadcaster.send_change_status

    def change_request(self, client_id: str, room: str, name: str) -> dict:
        """Από τη σύνδεση εγκεκριμένου Client: νέο αίτημα· η απάντηση προς τον Client."""
        with self.registry.lock:
            entry = self.registry.approved_entry(client_id)
            if entry is None:
                raise ValueError("Ο υπολογιστής δεν είναι εγκεκριμένος")
            current_room, current_name = entry["room"], entry.get("name") or ""
        return self.changes.submit(client_id, room, name, current_room=current_room,
                                   current_name=current_name)

    def new_identity(self, client_id: str, ip: str, room: str, name: str,
                     broadcaster: AudioBroadcaster) -> bool:
        """5C3: εντολή «Νέα ταυτότητα» μόνο στη σύνδεση της ``ip`` (phase5.md §6.6).

        True αν στάλθηκε τώρα, False αν περιμένει την επόμενη σύνδεση από αυτή την IP
        (με διπλή ταυτότητα οι δύο υπολογιστές «κλέβουν» τη σύνδεση εναλλάξ).
        """
        from shared.change_request import check_name, check_room
        room, name = check_room(room), check_name(name)
        with self.registry.lock:
            require_primary(load_manager_state(self._manager_state_path))
            if self.registry.approved_entry(client_id) is None:
                raise RegistryError("Ο υπολογιστής δεν είναι εγκεκριμένος")
        token = secrets.token_hex(16)
        with self._tokens_lock:
            self._identity_tokens[client_id] = (token, time.time() + 24 * 3600, ip)
        return broadcaster.send_new_identity(client_id, ip, room, name, token)

    def sponsor_entry(self, kind: str, origin: str, token: str) -> dict | None:
        """Για τη θύρα εγγραφής (5C3): η εγκεκριμένη εγγραφή της παλιάς ταυτότητας.

        Η «Νέα ταυτότητα» δεκτή μόνο με το token που έστειλε αυτός ο Manager (σβήνεται με
        την έγκριση).
        """
        entry = self.registry.approved_entry(origin)
        if entry is None:
            raise RegistryError("Η παλιά ταυτότητα δεν είναι εγκεκριμένη")
        if kind == SPONSOR_RESET:
            with self._tokens_lock:
                expected = self._identity_tokens.get(origin)
                if expected is None or expected[1] <= time.time() or \
                        not secrets.compare_digest(expected[0], token or ""):
                    raise RegistryError("Άγνωστο token νέας ταυτότητας")
        return entry

    def derived(self, client_id: str) -> list[dict]:
        """Εγκεκριμένοι κλώνοι/νέες ταυτότητες με σύσταση του ``client_id`` (5C3)."""
        return self.registry.derived(client_id)

    def _apply_change(self, client_id: str, room: str, name: str) -> None:
        if self._broadcaster is None:
            raise RegistryError("Ο Manager δεν τρέχει")
        self.update_info(client_id, self._broadcaster, room=room, name=name)

    def reported(self) -> ReportedRegistry | None:
        """Νεότερο/διαφορετικό μητρώο που ανέφεραν εγκεκριμένοι Clients (4.2D3)."""
        version, registry_hash = self.registry.welcome_info()
        approved = {e["client_id"] for e in self.registry.snapshot()["clients"]
                    if e["status"] == "approved"}
        return self.reports.reported(version, registry_hash, approved=approved)

    def accept_current(self, *, newer_hosts: tuple[str, ...] = ()) -> int:
        """«Συνέχεια με αυτό το μητρώο»: μόνο στον Κύριο, μόνο για αναφορές Clients.

        ``newer_hosts``: Managers σε λειτουργία με νεότερο μητρώο (beacon)· τότε
        η σωστή ενέργεια είναι η εισαγωγή, οπότε άρνηση.
        """
        with self.registry.lock:
            require_primary(load_manager_state(self._manager_state_path))
            if newer_hosts:
                raise RegistryError(f"Ο υπολογιστής {newer_hosts[0]} έχει νεότερο μητρώο "
                                    "σε λειτουργία· εισαγάγετέ το αντί γι' αυτό.")
            reported = self.reported()
            if reported is None:
                raise RegistryError("Δεν υπάρχει αναφορά νεότερου μητρώου από Clients.")
            return self.registry.advance_version(reported.target_version)

    def context(self) -> ssl.SSLContext:
        with self.registry.lock:
            return self._context

    def approve(self, client_id: str, room: str, cert_pem: bytes, *,
                name: str = "", origin: str | None = None, hostname: str = "") -> None:
        """Έγκριση (και νέου κλειδιού μετά από ανάκληση) με άμεσο νέο mTLS context."""
        with self.registry.lock:
            require_primary(load_manager_state(self._manager_state_path))
            self.registry.approve(client_id, room, cert_pem, name=name, origin=origin,
                                  hostname=hostname)
            if origin is not None:
                with self._tokens_lock:
                    self._identity_tokens.pop(origin, None)
            self._context = self.registry.tls_server_context(self._certfile, self._keyfile)

    def update_info(self, client_id: str, broadcaster: AudioBroadcaster, *,
                    room: str | None = None, name: str | None = None) -> dict:
        with self.registry.lock:
            require_primary(load_manager_state(self._manager_state_path))
            info = self.registry.update_client_info(client_id, room=room, name=name)
            broadcaster.update_client_info(client_id, info["room"], info["name"])
            return info

    def revoke(self, client_id: str, broadcaster: AudioBroadcaster, *,
               new_code: bool = False) -> None:
        with self.registry.lock:
            require_primary(load_manager_state(self._manager_state_path))
            entry = self.registry.approved_entry(client_id)
            self.registry.revoke(client_id)
            if entry is not None:
                self.events.revoked(entry, new_code=new_code)
            self.reports.forget(client_id)
            self.changes.forget(client_id)
            broadcaster.forget_client(client_id)
            self._context = self.registry.tls_server_context(self._certfile, self._keyfile)


    def import_registry(self, source: Path, broadcaster: AudioBroadcaster,
                        *, merge_conflict: bool = False,
                        prefer: str = "local",
                        expected_digest: str | None = None) -> dict:
        """Εφαρμογή/αντικατάσταση TLSContext και ζωντανών συνδέσεων ατομικά."""
        with self.registry.lock:
            old = {e["client_id"]: e for e in self.registry.snapshot()["clients"]}
            result = apply_from_file(
                self.registry, source, merge_conflict=merge_conflict,
                prefer=prefer, expected_digest=expected_digest)
            if not result["changed"]:
                return result
            new = {e["client_id"]: e for e in result["registry"]["clients"]}
            self._context = self.registry.tls_server_context(self._certfile, self._keyfile)
            for client_id, previous in old.items():
                current = new.get(client_id)
                if (current is None or current["status"] != "approved" or
                        current["spki_sha256"] != previous["spki_sha256"]):
                    broadcaster.forget_client(client_id)
            for client_id, current in new.items():
                if current["status"] == "approved":
                    broadcaster.update_client_info(
                        client_id, current["room"], current.get("name", ""))
            return result


def accept_clients(server: socket.socket, broadcaster: AudioBroadcaster,
                   stop: threading.Event, *, tls_context: ssl.SSLContext | None = None,
                   max_pending: int = MAX_PENDING_HANDSHAKES,
                   registry: SignedClientRegistry | None = None,
                   context_provider=None, reports=None, changes=None) -> None:
    """Αποδέχεται νέους Clients ανεξάρτητα από την καταγραφή ήχου.

    Το νήμα αυτό μόνο δέχεται συνδέσεις. Το TLS και το HELLO κάθε Client γίνονται
    σε ξεχωριστό νήμα, ώστε μια αργή ή σιωπηλή σύνδεση να μην καθυστερεί τους
    υπόλοιπους. Το πολύ `max_pending` τέτοια νήματα ταυτόχρονα.
    """
    if not isinstance(tls_context, ssl.SSLContext):
        raise ValueError("TLS context required for incoming Clients")
    pending = threading.BoundedSemaphore(max_pending)
    busy_rejections = 0
    last_busy_log = 0.0
    server.settimeout(0.2)
    while not stop.is_set():
        try:
            connection, address = server.accept()
        except socket.timeout:
            continue
        except OSError:
            if not stop.is_set():
                raise
            break
        if not pending.acquire(blocking=False):
            # Ο Client ξαναδοκιμάζει μόνος του· ένα σύντομο μήνυμα, όχι ένα ανά σύνδεση.
            connection.close()
            busy_rejections += 1
            now = time.monotonic()
            if now - last_busy_log >= BUSY_LOG_INTERVAL_SECONDS:
                print(f"[Manager] {busy_rejections} συνδέσεις σε αναμονή λόγω φόρτου· "
                      "οι Clients ξαναδοκιμάζουν αυτόματα", flush=True)
                busy_rejections = 0
                last_busy_log = now
            continue

        def admit(connection=connection, address=address):
            try:
                current_tls = context_provider() if context_provider is not None else tls_context
                _admit_client(connection, address, broadcaster, current_tls, registry=registry,
                              reports=reports, changes=changes)
            finally:
                pending.release()

        threading.Thread(target=admit, daemon=True, name=f"admit-{address}").start()


class ConsoleControls:
    """Α2: στόχοι της εντολής ``announce`` (ίδιο συμβόλαιο με το gui.AnnouncementControls)."""

    def __init__(self, broadcaster: AudioBroadcaster):
        self.broadcaster = broadcaster
        self.active = False

    def start(self, rooms: set[str] | None = None) -> None:
        self.broadcaster.set_targets(rooms=rooms, client_ids=None if rooms is None else set())
        self.active = True

    def stop(self) -> None:
        self.broadcaster.set_targets(rooms=set(), client_ids=set())
        self.active = False


def command_loop(broadcaster: AudioBroadcaster, stop: threading.Event,
                 stats: DirectorStats, *, revoke=None,
                 enrollment: EnrollmentServer | None = None, trust=None,
                 approvals=None, controller=None, watcher=None, state_path=None,
                 registry_file=None, tls_cert=None, sounds=None, gate=None,
                 runner=None, confirm_seconds: int | None = None,
                 scenarios=None) -> None:
    """Προσωρινός έλεγχος παραληπτών από το τερματικό του Director.

    ``sounds``: Α1, director.sounds.SoundDistributor της θύρας 50560.
    ``gate``: Α2, η πύλη φωνής (gui.VoiceGate) μπροστά από μικρόφωνο/τόνο· ανοιχτή εκτός
    από τον ήχο έναρξης της ``announce``.
    """
    sequence = None
    if gate is not None:
        from director.chimes import AnnouncementChimes, AnnouncementSequence
        chimes = (AnnouncementChimes(sounds.store, broadcaster, None)
                  if sounds is not None else None)
        log = None
        if registry_file is not None:
            from director.announcement_log import AnnouncementLog, log_path
            log = AnnouncementLog(log_path(Path(registry_file).parent)).load()
        sequence = AnnouncementSequence(ConsoleControls(broadcaster), gate, chimes, log=log)
        sequence.runner = runner
    # Επιβεβαίωση ακρόασης (docs/anafores.md §7.1): «confirm [αίθουσα ...]».
    from director.chimes import PHASE_IDLE as _IDLE
    from director.confirm import ConfirmRequests
    from shared.confirm import SECONDS as _CONFIRM_SECONDS
    confirm = ConfirmRequests(
        broadcaster, log=sequence.log if sequence is not None else None,
        busy=lambda: sequence is not None and sequence.phase != _IDLE,
        seconds=confirm_seconds or _CONFIRM_SECONDS)
    confirm.start_ticker(stop)
    print("Πληκτρολογήστε help για τις διαθέσιμες εντολές.", flush=True)
    while not stop.is_set():
        try:
            line = input("Manager> ").strip()
        except (EOFError, OSError):
            return
        if not line:
            continue
        command, *values = line.split()
        text = None
        scenario_mode = None
        if command == "announce":
            # Σενάρια: «announce --pause …» = τι κάνει το σενάριο που τρέχει (προεπιλογή duck).
            for flag in ("--duck", "--same", "--pause"):
                if f" {flag}" in f" {line} ":
                    scenario_mode = flag[2:]
                    line = " ".join(part for part in line.split() if part != flag)
                    values = [v for v in values if v != flag]
            # Α4: «announce Α1 Β2 --with Το κείμενο…»· ό,τι ακολουθεί τη σημαία είναι κείμενο.
            for flag, mode in (("--with", "with"), ("--end", "end")):
                head, sep, tail = (" " + line + " ").partition(f" {flag} ")
                if sep:
                    values = head.split()[1:]
                    text = {"text": tail.strip(), "mode": mode}
                    break
        try:
            if command in ("help", "?") and not values:
                print(show_help(), flush=True)
            elif command == "stats" and not values:
                print(stats.report(broadcaster), flush=True)
            elif command == "stats" and values == ["on"]:
                stats.set_periodic(True)
                print("Περιοδικά στατιστικά ενεργά (κάθε 5 δευτερόλεπτα)", flush=True)
            elif command == "stats" and values == ["off"]:
                stats.set_periodic(False)
                print("Περιοδικά στατιστικά ανενεργά", flush=True)
            elif command == "quit" and not values:
                stop.set()
                print("Τερματισμός Manager...", flush=True)
                return
            elif command == "status" and not values:
                if state_path is not None:
                    local_state = load_manager_state(state_path)
                    print(describe(local_state), flush=True)
                    if controller is not None:
                        print("[Manager] Πραγματική εξυπηρέτηση: " +
                              ("ενεργή" if controller.active else "σταματημένη"), flush=True)
                    if trust is not None:
                        snapshot = trust.registry.snapshot()
                        print(f'[Manager] Μητρώο v{snapshot["registry_version"]}', flush=True)
                        if local_state.role == "primary" and tls_cert is not None:
                            info = registry_export_status(registry_file, tls_cert)
                            print("[Manager] Αλλαγές που δεν έχουν εξαχθεί: " +
                                  ("ποτέ" if info["unexported"] is None else
                                   str(info["unexported"])), flush=True)
                    if trust is not None:
                        reported = trust.reported()
                        if reported is not None:
                            print(reported.status_line(), flush=True)
                    if watcher is not None:
                        for other in watcher.others():
                            print(f'[Manager] Άλλος Manager: {other.info.host} '
                                  f'({other.ip}), μητρώο v{other.info.rv}', flush=True)
                            if trust is not None and other.info.rv > trust.registry.version:
                                print(f'[Manager] Το αντίγραφο χρειάζεται ενημέρωση: '
                                      f'ο υπολογιστής {other.info.host} έχει μητρώο '
                                      f'v{other.info.rv}, εδώ v{trust.registry.version}.', flush=True)
                clients = broadcaster.status_snapshot()
                online = sum(1 for _, _, active, _ in clients if active)
                print(f"Clients online: {online} | offline: {len(clients) - online}", flush=True)
                for client_id, room, active, age in clients:
                    state = "Online" if active else "Offline"
                    print(f"  {client_id} | {room} | {state} | τελευταίο heartbeat πριν {age:.1f}s", flush=True)
                waiting = broadcaster.full_waiting()
                if waiting:
                    print(f"[Manager] Όριο {broadcaster.max_clients} Clients: "
                          f"{len(waiting)} περιμένουν θέση", flush=True)
                    for client_id, room, name in waiting:
                        print(f"  {client_id} | {room} | {name or '—'}", flush=True)
                for client_id, room, addresses in broadcaster.duplicate_identities():
                    shown = ", ".join(address_label(ip, broadcaster.host_for(client_id, ip))
                                      for ip in addresses)
                    print(f"[Manager] Ίδια ταυτότητα σε δύο υπολογιστές: {client_id} ({room}) "
                          f"από {shown}", flush=True)
            elif command == "scenario" and runner is not None:
                print(scenario_command(runner, values, distributor=scenarios,
                                       online=broadcaster.clients_snapshot()), flush=True)
            elif command == "sounds" and not values and sounds is not None:
                print(describe_sounds(sounds, broadcaster.clients_snapshot()), flush=True)
            elif command == "serve" and controller is not None:
                if values in (["on"], ["on", "force"]):
                    controller.start(force=values == ["on", "force"])
                    print("[Manager] Εξυπηρέτηση: ενεργή", flush=True)
                elif values == ["off"]:
                    controller.stop()
                    print("[Manager] Εξυπηρέτηση: σταματημένη", flush=True)
                else:
                    print("Χρήση: serve on [force] ή serve off", flush=True)
            elif command == "role" and state_path is not None and values:
                if values == ["primary"]:
                    print(PROMOTE_WARNING, flush=True)
                    if watcher is not None and trust is not None:
                        for other in watcher.newer(trust.registry.version):
                            print(f"Ο υπολογιστής {other.info.host} έχει νεότερο "
                                  f"μητρώο (v{other.info.rv}). Εισαγάγετέ το πρώτα.",
                                  flush=True)
                    print("Για επιβεβαίωση: role primary confirm", flush=True)
                elif values == ["backup"]:
                    print("Για επιβεβαίωση: role backup confirm", flush=True)
                elif len(values) == 2 and values[1] == "confirm" and values[0] in (
                        "primary", "backup"):
                    if values[0] == "primary":
                        print(PROMOTE_WARNING, flush=True)
                        if watcher is not None and trust is not None:
                            for other in watcher.newer(trust.registry.version):
                                print(f"Ο υπολογιστής {other.info.host} έχει νεότερο "
                                      f"μητρώο (v{other.info.rv}). Εισαγάγετέ το πρώτα.",
                                      flush=True)
                    new_state = change_role(state_path, values[0])
                    if controller is not None:
                        controller.role_changed()
                    print(describe(new_state), flush=True)
                else:
                    print("Χρήση: role primary|backup confirm", flush=True)
            elif command == "notice" and values == ["ok"] and state_path is not None:
                print(describe(acknowledge(state_path)), flush=True)
            elif command == "registry" and values and trust is not None:
                action = values[0]
                if action == "export" and len(values) >= 2:
                    destination = " ".join(values[1:])
                    result = export_registry(registry_file, tls_cert, Path(destination))
                    print(f"[Manager] Εξαγωγή: {result}", flush=True)
                elif action == "import" and len(values) >= 2:
                    source = Path(values[1])
                    merge_conflict = "merge" in values[2:]
                    prefer = "incoming" if "prefer-incoming" in values[2:] else "local"
                    approved = "confirm" in values[2:]
                    if any(item not in ("merge", "prefer-incoming", "confirm")
                           for item in values[2:]):
                        raise ValueError("Άγνωστη επιλογή εισαγωγής")
                    document, local, relation_kind, view = examine(
                        registry_file, tls_cert, source,
                        allow_merge=merge_conflict, prefer=prefer)
                    show_registry_preview(view)
                    if relation_kind == "same":
                        print("Το μητρώο είναι ήδη ενημερωμένο.", flush=True)
                    elif not approved:
                        print("Προσθέστε confirm για εφαρμογή.", flush=True)
                    else:
                        result = trust.import_registry(
                            source, broadcaster, merge_conflict=merge_conflict,
                            prefer=prefer, expected_digest=digest(local))
                        print(f'[Manager] Εισαγωγή: {result["relation"]}', flush=True)
                elif action == "accept-current" and values[1:] in ([], ["confirm"]):
                    newer_hosts = (tuple(o.info.host for o in watcher.newer(
                        trust.registry.version)) if watcher is not None else ())
                    reported = trust.reported()
                    if reported is None:
                        print("Δεν υπάρχει αναφορά νεότερου μητρώου από Clients.", flush=True)
                    elif values[1:] == []:
                        print(reported.status_line(), flush=True)
                        print(reported.accept_warning(), flush=True)
                        print("Για επιβεβαίωση: registry accept-current confirm", flush=True)
                    else:
                        version = trust.accept_current(newer_hosts=newer_hosts)
                        print(f"[Manager] Συνέχεια με αυτό το μητρώο: νέα έκδοση v{version}",
                              flush=True)
                else:
                    print("Χρήση: registry export|import <αρχείο> ή registry accept-current "
                          "[confirm]", flush=True)
            elif command == "revoke" and values and revoke is not None and (
                    len(values) == 1 or values[1:] == ["new-code"]):
                if len(values) == 2:
                    revoke(values[0], new_code=True)   # η γραμμή στο Ιστορικό το λέει
                else:
                    revoke(values[0])
                print(f"Ανακλήθηκε ο Client {values[0]}", flush=True)
                if len(values) == 2 and enrollment is not None:
                    require_primary(load_manager_state(state_path))
                    print(f"Νέος κωδικός εγκατάστασης: {enrollment.codes.regenerate()}",
                          flush=True)
            elif command == "install-code" and enrollment is not None and \
                    values in ([], ["new", "confirm"], ["new"]):
                if values == ["new"]:
                    print("Ο τωρινός κωδικός θα πάψει να ισχύει. Για επιβεβαίωση: "
                          "install-code new confirm", flush=True)
                    continue
                if values:
                    require_primary(load_manager_state(state_path))
                    enrollment.codes.regenerate()
                info = enrollment.codes.info()
                since = time.strftime("%d/%m/%Y %H:%M", time.localtime(info["created"]))
                last = info["last_use"]
                used = (f" · τελευταία: {last.get('room', '')} · {last.get('name', '')}, "
                        f"{time.strftime('%d/%m %H:%M', time.localtime(last.get('at', 0)))}"
                        if last else "")
                print(f"Κωδικός εγκατάστασης: {info['code']} | ισχύει από {since} | "
                      f"χρήσεις: {info['uses']}{used}", flush=True)
            elif command == "approvals" and values in ([], ["ok"]) and approvals is not None:
                if values:
                    print(f"Εντάξει σε {approvals.dismiss_all()} καταγραφές.", flush=True)
                    continue
                records = approvals.records()
                if not records:
                    print("Δεν υπάρχουν αυτόματες εγκρίσεις.", flush=True)
                for item in records:
                    when = time.strftime("%d/%m %H:%M", time.localtime(item["at"]))
                    how = {"clone": f"κλώνος του {item['origin_room']} · {item['origin_name']}",
                           "reset": f"νέα ταυτότητα του {item['origin_room']} · "
                                    f"{item['origin_name']}"}.get(item["via"],
                                                                  "κωδικός εγκατάστασης")
                    print(f"  {when} | {item['room']} | {item['name']} | {how} | "
                          f"{item['hostname'] or '—'} | {item['ip']}", flush=True)
            elif command == "new-identity" and len(values) in (2, 4) and trust is not None:
                entry = trust.registry.approved_entry(values[0])
                if entry is None:
                    print("Άγνωστος ή μη εγκεκριμένος Client", flush=True)
                    continue
                room, name = ((values[2], values[3]) if len(values) == 4
                              else (entry["room"], entry.get("name") or ""))
                sent = trust.new_identity(values[0], values[1], room, name, broadcaster)
                print(f"Νέα ταυτότητα στο {values[1]}: " +
                      ("στάλθηκε" if sent else "στέλνεται στην επόμενη σύνδεση"), flush=True)
            elif command == "changes" and not values and trust is not None:
                requests = trust.changes.pending()
                if not requests:
                    print("Δεν υπάρχουν αιτήματα αλλαγής.", flush=True)
                for request in requests:
                    until = time.strftime("%d/%m %H:%M", time.localtime(request.expires))
                    print(f"  {request.client_id[:8]} | {request.old_room} · {request.old_name}"
                          f" → {request.room} · {request.name} | λήγει {until}", flush=True)
            elif command in ("approve-change", "deny-change") and len(values) == 1 \
                    and trust is not None:
                client_id = trust.changes.resolve(values[0])
                decided = trust.changes.decide(client_id, approve=command == "approve-change")
                print(("Εγκρίθηκε" if command == "approve-change" else "Απορρίφθηκε") +
                      f" η αλλαγή: {decided.old_room} · {decided.old_name} → "
                      f"{decided.room} · {decided.name}", flush=True)
            elif command == "set-room" and len(values) == 2 and trust is not None:
                info = trust.update_info(values[0], broadcaster, room=values[1])
                print(f"Ενημερώθηκε αίθουσα: {info['room']}", flush=True)
            elif command == "set-name" and len(values) >= 2 and trust is not None:
                info = trust.update_info(values[0], broadcaster, name=" ".join(values[1:]))
                print(f"Ενημερώθηκε όνομα: {info['name']}", flush=True)
            elif command == "confirm" and values == ["status"]:
                print(confirm.status_line(), flush=True)
            elif command == "confirm" and values == ["clear"]:
                print("Καθαρίστηκε" if confirm.dismiss() else "Δεν υπάρχει ολοκληρωμένο αίτημα",
                      flush=True)
            elif command == "confirm":
                online = {room for _, room in broadcaster.clients_snapshot()}
                # Αίθουσες χωρίς συνδεδεμένο υπολογιστή γράφονται «Δεν παραδόθηκε».
                view = confirm.request(set(values) if values else online)
                print(f"Επιβεβαίωση ακρόασης σε {view['total']} αίθουσες"
                      + (" (μετά το τέλος της ανακοίνωσης)" if view["state"] == "waiting" else ""),
                      flush=True)
            elif command == "announce" and sequence is not None and values == ["stop"]:
                sequence.stop()
                remaining = sequence.remaining
                print("Λήξη ανακοίνωσης" + (f" · ήχος λήξης {remaining:.1f} s" if remaining
                                            else ""), flush=True)
            elif command == "announce" and sequence is not None:
                from director.chimes import PHASE_IDLE
                if sequence.phase != PHASE_IDLE:
                    print("Υπάρχει ήδη ανακοίνωση ή παίζει ο ήχος λήξης.", flush=True)
                    continue
                gate.close()            # η φωνή περνά μετά τον ήχο έναρξης
                sequence.start(set(values) if values else None, text,
                               scenario_mode=scenario_mode)
                print("Ανακοίνωση σε " + (", ".join(values) if values else "όλους")
                      + " · ήχος έναρξης, μετά φωνή"
                      + (f" · κείμενο ({text['mode']}, {len(text['text'])} χαρακτήρες)"
                         if text and text["text"] else ""), flush=True)
            elif command == "all" and not values:
                if gate is not None:
                    gate.open()
                broadcaster.set_targets()
                print("Μετάδοση σε όλους τους Clients", flush=True)
            elif command == "none" and not values:
                broadcaster.set_targets(rooms=set(), client_ids=set())
                print("Παύση ομιλίας προς όλους (σιωπηλά blocks)", flush=True)
            elif command == "room" and values:
                if gate is not None:
                    gate.open()
                broadcaster.set_targets(rooms=set(values), client_ids=set())
                print("Επιλεγμένες αίθουσες:", ", ".join(values), flush=True)
            elif command == "client" and values:
                if gate is not None:
                    gate.open()
                broadcaster.set_targets(rooms=set(), client_ids=set(values))
                print("Επιλεγμένοι Clients:", ", ".join(values), flush=True)
            else:
                print("Άγνωστη εντολή. Πληκτρολογήστε help.", flush=True)
        except ValueError as exc:
            print(f"Μη έγκυρη επιλογή: {exc}", flush=True)


def parse_latency(value: str) -> str | float:
    if value in ("low", "high"):
        return value
    return float(value)


def main() -> None:
    parser = argparse.ArgumentParser(description="School Intercom — Manager (πρωτότυπο)")
    parser.add_argument("--host", default="0.0.0.0", help="IP δέσμευσης (default 0.0.0.0)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--discovery-port", type=int, default=DISCOVERY_PORT,
                        help="UDP θύρα ανακάλυψης (default 50556)")
    parser.add_argument("--director-id-file", type=Path,
                        default=Path.home() / ".school-intercom" / "director.id",
                        help="Αρχείο σταθερής ταυτότητας Manager")
    parser.add_argument("--device", type=int, default=None, help="Αριθμός συσκευής εισόδου PortAudio")
    parser.add_argument("--latency", type=parse_latency, default="low",
                        help="Καθυστέρηση κάρτας ήχου: low, high ή δευτερόλεπτα")
    parser.add_argument("--tls-cert", type=Path, required=True,
                        help="Πιστοποιητικό TLS Manager (PEM, SAN DNS)")
    parser.add_argument("--tls-key", type=Path, required=True,
                        help="Ιδιωτικό κλειδί TLS Manager (εκτός repository)")
    parser.add_argument("--enrollment-port", type=int, default=ENROLL_PORT,
                        help="Ξεχωριστή TLS θύρα εγγραφής (πάντα ανοιχτή, έως 50 αιτήματα)")
    # Μόνο για τα αυτόματα scripts πραγματικής δοκιμής (όριο αιτημάτων χωρίς 50 εγγραφές).
    # Μόνο για τις αυτόματες δοκιμές: γνωστός κωδικός εγκατάστασης στην εκκίνηση.
    parser.add_argument("--test-install-code", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--watch-port", type=int, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--test-tone", nargs="?", const="440", choices=("440", "melody", "silent", "speech"),
                        default=None, help=argparse.SUPPRESS)
    # Μόνο για τις δοκιμές 4.4 (μαζί με --test-tone): ένα γεγονός ανά block σε αρχείο JSONL.
    parser.add_argument("--test-report", type=Path, default=None, help=argparse.SUPPRESS)
    # Μόνο για τις αυτόματες δοκιμές: συντομότερη επιβεβαίωση ακρόασης αντί για 120 s.
    parser.add_argument("--test-confirm-seconds", type=int, default=None, help=argparse.SUPPRESS)
    parser.add_argument("--extra-beacon-port", type=int, default=None,
                        help=argparse.SUPPRESS)
    parser.add_argument("--update-port", type=int, default=UPDATE_PORT,
                        help="TLS θύρα ενημερώσεων Client (Φάση 5B2, default 50560)")
    # Μόνο για τις αυτόματες δοκιμές 5B2: κλειδί δοκιμής αντί του ενσωματωμένου.
    parser.add_argument("--update-trusted-key", action="append", default=None,
                        help=argparse.SUPPRESS)
    parser.add_argument("--start-check-seconds", type=float, default=3.0,
                        help=argparse.SUPPRESS)
    parser.add_argument("--registry-file", type=Path,
                        default=Path.home() / ".school-intercom" / "clients-registry.json",
                        help="Υπογεγραμμένο μητρώο Clients")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--approve-client-cert", type=Path,
                         help="Έγκριση από τοπικό πιστοποιητικό PEM (εκτός σύνδεσης)")
    actions.add_argument("--revoke-client", metavar="UUID",
                         help="Ανάκληση πιστοποίησης Client (εκτός σύνδεσης)")
    actions.add_argument("--list-clients", action="store_true",
                         help="Προβολή μητρώου Clients")
    parser.add_argument("--approve-room", default=None,
                        help="Αίθουσα που αντιστοιχεί στο πιστοποιητικό")
    parser.add_argument("--tray", action="store_true", help="Εκκίνηση στο systray (με --gui)")
    parser.add_argument("--gui", action="store_true",
                        help="Κεντρική οθόνη Manager (PySide6, pip install -e .[gui])")
    args = parser.parse_args()
    data_dir = args.registry_file.parent
    runtime = ExitStack()
    # Χωριστά, ώστε το GUI να αφήσει το κλείδωμα πριν από επαναφορά (Ρυθμίσεις → Συντήρηση).
    lock = ExitStack()
    runtime.callback(lock.close)
    restart = False
    try:
        if not (args.approve_client_cert or args.revoke_client or args.list_clients):
            # Ο Manager κρατά το κλείδωμα σε ΟΛΗ τη λειτουργία του (CLI και --gui), ώστε
            # το «python -m director.backup restore» να αρνείται όσο τρέχει (4.2C §6.2).
            # Οι σύντομες offline εντολές (approve/revoke/list) δεν το κρατούν, γιατί
            # τρέχουν και δίπλα σε ενεργό Manager· ελέγχουν μόνο το journal.
            lock.enter_context(manager_lock(data_dir))
            from client.install_paths import atomic_write_json
            args.control_session = str(uuid.uuid4())
            control_endpoint = data_dir / 'manager-runtime.json'
            atomic_write_json(control_endpoint, {'pid': os.getpid(), 'session': args.control_session})
            runtime.callback(lambda: control_endpoint.unlink(missing_ok=True))
            try:
                ensure_no_interrupted_restore(data_dir)
            except BackupError:
                # Με --gui: ερώτηση στο παράθυρο αντί για εντολή στο τερματικό.
                if not args.gui or not _ask_gui_rollback():
                    raise
                rollback(data_dir)
            # 4.2C2: παλιό ακρυπτογράφητο κλειδί → κρυπτογράφηση στη θέση του (ίδιο αποτύπωμα).
            if migrate_manager_key(args.tls_key):
                print("Το ιδιωτικό κλειδί TLS του Manager κρυπτογραφήθηκε στον δίσκο "
                      f"(κωδικός στο {password_path(args.tls_key).name}).", flush=True)
        else:
            ensure_no_interrupted_restore(data_dir)
        tls_context = server_context(args.tls_cert, args.tls_key)
        try:
            registry = SignedClientRegistry(args.registry_file, args.tls_cert, args.tls_key)
            if args.approve_client_cert:
                from cryptography import x509
                from cryptography.x509.oid import NameOID
                if args.approve_room is None:
                    parser.error("--approve-client-cert απαιτεί --approve-room")
                pem = args.approve_client_cert.read_bytes()
                names = x509.load_pem_x509_certificate(pem).subject.get_attributes_for_oid(
                    NameOID.COMMON_NAME)
                if len(names) != 1:
                    raise RegistryError("Certificate identity does not match UUID")
                client_id = names[0].value
                require_primary(load_manager_state(manager_state_path(args.registry_file)))
                registry.approve(client_id, args.approve_room, pem)
                print(f"Εγκρίθηκε Client {client_id} (v{registry.version})", flush=True)
                return
            if args.revoke_client:
                require_primary(load_manager_state(manager_state_path(args.registry_file)))
                registry.revoke(args.revoke_client)
                print(f"Ανακλήθηκε Client {args.revoke_client} (v{registry.version})", flush=True)
                return
        except RoleError as exc:
            parser.exit(6, f"Σφάλμα ρόλου Manager: {exc}\n")
        except (RegistryError, ValueError, OSError) as exc:
            parser.exit(2, f"Σφάλμα μητρώου Clients: {exc}\n")
        if args.list_clients:
            for entry in registry.snapshot()["clients"]:
                print("{} | {} | {}".format(entry["client_id"], entry["room"], entry["status"]))
            return
        trust = RegistryTrust(registry, args.tls_cert, args.tls_key)
        secure_accept = partial(accept_clients, tls_context=trust.context(),
                                registry=registry, context_provider=trust.context,
                                reports=trust.reports, changes=trust.changes)
        # Θύρα εγγραφής με τον κωδικό εγκατάστασης· ανοιχτή μόνο στον Κύριο που εξυπηρετεί.
        codes = InstallCodeStore(install_code_path(args.registry_file))
        if args.test_install_code:
            codes.regenerate(args.test_install_code)
        approvals = AutoApprovals(auto_approvals_path(args.registry_file))
        # Ιστορικό: ένα αρχείο για ανακοινώσεις και γεγονότα υπολογιστών (GUI και χωρίς GUI).
        from director.announcement_log import AnnouncementLog, log_path
        event_log = AnnouncementLog(log_path(Path(args.registry_file).parent)).load()
        trust.events = ComputerEvents(event_log)
        enrollment = EnrollmentServer(args.tls_cert, args.tls_key, trust, codes,
                                      host=args.host, port=args.enrollment_port,
                                      on_approved=approved_hook(approvals, trust.events))
        last_seen = LastSeenStore(last_seen_path(args.registry_file))
        updates = make_update_server(args, trust)
        updates.runner.history = event_log
        # Κλείσιμο (και επανεκκίνηση μετά από επαναφορά): τερματίζει και τη δημιουργία εφέ φάσματος.
        runtime.callback(updates.spectrum_maker.stop)

        def release_lock() -> None:
            # Πριν από επαναφορά backup από το GUI: κανένα νέο αρχείο στον φάκελο σεναρίων.
            updates.spectrum_maker.stop()
            lock.close()
        if args.gui:
            from director.gui import run_gui
            restart = bool(run_gui(args, accept_clients=secure_accept,
                                   stream_microphone=stream_microphone,
                                   enrollment=enrollment, trust=trust, last_seen=last_seen,
                                   release_lock=release_lock, updates=updates,
                                   approvals=approvals, event_log=event_log))
            return

        broadcaster = AudioBroadcaster(max_clients=MAX_CLIENTS, on_event=lambda s: print(s, flush=True))
        trust.attach(broadcaster)
        stop = threading.Event()
        stats = DirectorStats()
        identifier = director_id(args.director_id_file)
        # Ο BeaconWatcher τρέχει ακόμη και όταν η εξυπηρέτηση είναι σταματημένη.
        instance_id = str(uuid.uuid4())
        school_id = registry.snapshot()["school_id"]
        watcher = BeaconWatcher(school_id, instance_id,
                                port=args.watch_port or args.discovery_port)
        network = SocketServingService(
            args, identifier=identifier, inst=instance_id,
            registry=registry, accept_clients=secure_accept,
            broadcaster=broadcaster, enrollment=enrollment, updates=updates)
        controller = ServingController(
            manager_state_path(args.registry_file), watcher,
            start_network=network.start, stop_network=network.stop,
            change_enrollment=network.change_enrollment,
            check_seconds=args.start_check_seconds)
        watcher.start()
        try:
            controller.startup()
            print(describe(load_manager_state(manager_state_path(args.registry_file))),
                  flush=True)
            # Α2: πύλη φωνής για την «announce» (ανοιχτή: all/none/room όπως πριν).
            from director.gui import VoiceGate
            gate = VoiceGate(broadcaster)
            gate.open()
            commands = threading.Thread(
                target=command_loop, args=(broadcaster, stop, stats),
                kwargs={"revoke": lambda cid, new_code=False: trust.revoke(
                    cid, broadcaster, new_code=new_code),
                        "enrollment": enrollment, "trust": trust, "approvals": approvals,
                        "controller": controller, "watcher": watcher,
                        "state_path": manager_state_path(args.registry_file),
                        "registry_file": args.registry_file, "tls_cert": args.tls_cert,
                        "sounds": updates.sounds, "gate": gate,
                        "runner": updates.runner,
                        "scenarios": getattr(updates, "scenarios", None),
                        "confirm_seconds": args.test_confirm_seconds},
                daemon=True, name="director-commands")
            commands.start()
            reporter = threading.Thread(
                target=periodic_stats, args=(stats, broadcaster, stop),
                daemon=True, name="director-stats")
            reporter.start()
            seen = threading.Thread(
                target=track_last_seen, args=(last_seen, broadcaster, stop),
                daemon=True, name="director-last-seen")
            seen.start()

            def monitor_other_managers():
                while not stop.wait(0.5):
                    controller.poll_conflicts()
            monitoring = threading.Thread(
                target=monitor_other_managers,
                daemon=True, name="director-collision-monitor")
            monitoring.start()
            try:
                if args.test_tone:
                    tone_report = None
                    if args.test_report is not None:
                        from shared.test_report import TestReport
                        tone_report = TestReport(args.test_report)
                        runtime.callback(tone_report.close)
                    stream_test_tone(gate, stop=stop, stats=stats,
                                     melody=args.test_tone == "melody", report=tone_report,
                                     silent=args.test_tone == "silent",
                                     speech=args.test_tone == "speech")
                else:
                    stream_microphone(gate, device=args.device, latency=args.latency,
                                      stop=stop, stats=stats)
            except KeyboardInterrupt:
                print("\nΟ Manager τερματίστηκε.", flush=True)
            finally:
                stop.set()
                controller.shutdown()
                watcher.close()
                reporter.join(timeout=1)
                monitoring.join(timeout=1)
                seen.join(timeout=2)
                broadcaster.close()
        finally:
            controller.shutdown()
            watcher.close()

    except BackupError as exc:
        parser.exit(exc.status, str(exc) + "\n")
    except ManagerKeyError as exc:
        parser.exit(2, str(exc) + "\n")
    finally:
        runtime.close()
        if restart:  # μετά το runtime.close(): όλα τα sockets και το κλείδωμα είναι ελεύθερα
            restart_manager()


def scenario_command(runner, values: list[str], *, distributor=None, online=()) -> str:
    """Εντολή «scenario» της κονσόλας (και των live tests). ``files``: όπως η κίτρινη
    ένδειξη «Λείπουν αρχεία» της σελίδας «Σενάρια» (director.scenario_media.missing_rooms)."""
    from director.scenario_runner import RunnerError
    from shared import scenario as sc
    command, rest = (values[0], " ".join(values[1:])) if values else ("status", "")
    if command == "list":
        lines = []
        for scenario in runner.store.scenarios():
            timeline = runner.store.timeline(scenario)
            lines.append(f"  {scenario['name']} · {sc.steps_text(timeline.phases)} · "
                         f"{sc.time_text(timeline.duration)} · {sc.schedule_text(scenario)}")
        return "\n".join(lines) or "Δεν υπάρχουν σενάρια."
    if command == "run" and rest:
        scenario = runner.store.find(rest)
        if scenario is None:
            return f"Δεν βρέθηκε σενάριο «{rest}»."
        try:
            status = runner.start(scenario["id"])
        except RunnerError as exc:
            return f"Δεν ξεκίνησε: {exc}"
        return f"[Σενάρια] Ξεκίνησε «{status.name}» · {status.caption}"
    if command == "files" and distributor is not None:
        lines = []
        for scenario in runner.store.scenarios():
            if sc.is_empty(scenario["steps"]):
                continue
            missing = distributor.missing_rooms(scenario, list(online))
            lines.append(f"[Σενάρια] Αρχεία «{scenario['name']}»: "
                         + (f"λείπουν στις {', '.join(missing)}" if missing else "εντάξει"))
        return "\n".join(lines) or "Δεν υπάρχουν σενάρια."
    if command == "next":
        return "[Σενάρια] Συνέχεια" if runner.continue_() else "Δεν περιμένει «Συνέχεια»."
    if command == "stop":
        return "[Σενάρια] Διακοπή" if runner.stop() else "Δεν τρέχει σενάριο."
    if command == "status":
        status = runner.status()
        if status is None:
            return "[Σενάρια] Δεν τρέχει σενάριο."
        state = " · περιμένει «Συνέχεια»" if status.waiting else (
            " · σε παύση" if status.paused else (" · χαμηλωμένο" if status.ducked else ""))
        return (f"[Σενάρια] Τρέχει «{status.name}» · {status.caption} · "
                f"{sc.time_text(status.elapsed)}{state}")
    return "Χρήση: scenario list | status | files | run <όνομα> | next | stop"


def describe_sounds(distributor, online) -> str:
    """Εντολή «sounds»: ήχοι και κάλυψη ενεργών αιθουσών (ίδια λογική με την καρτέλα)."""
    from director.sounds import describe
    lines = [describe(distributor.store)]
    if distributor.attached:
        for role, cover in distributor.coverage(online).items():
            lines.append(f"[Ήχοι] {role}: {cover.ok}/{cover.total} ενεργές αίθουσες"
                         + (f" (λείπει από: {', '.join(cover.missing)})" if cover.missing
                            else ""))
    else:
        lines.append("[Ήχοι] Δεν διανέμονται: τους στέλνει μόνο ο Κύριος που εξυπηρετεί.")
    return "\n".join(lines)


def make_update_server(args, trust):
    """Φάση 5B2: θύρα ενημερώσεων Client· ανοίγει μόνο όταν εξυπηρετεί ο Κύριος."""
    from director.updates import STATUS_FILE, UpdateServer, UpdateStatus, UpdateStore, updates_dir
    folder = updates_dir(args.registry_file.parent)
    store = UpdateStore(folder, trusted_keys=args.update_trusted_key)
    store.remove_old_packages()     # ό,τι δεν σβήστηκε στην προηγούμενη εισαγωγή (Windows)
    server = UpdateServer(trust, store,
                          UpdateStatus(folder / STATUS_FILE), host=args.host,
                          port=args.update_port)
    # Α1: ήχοι ανακοινώσεων από την ίδια θύρα (μόνο ο Κύριος που εξυπηρετεί).
    from director.sounds import SoundDistributor, SoundStore, sounds_dir
    sound_store = SoundStore(sounds_dir(args.registry_file.parent))
    sound_store.remove_unused()
    server.sounds = SoundDistributor(sound_store, log=server.log)
    # Σενάρια: κατάλογοι ανά αίθουσα και αρχεία από την ίδια θύρα.
    from director.scenario_media import ScenarioDistributor
    from director.scenarios import ScenarioStore, scenarios_dir
    scenario_store = ScenarioStore(scenarios_dir(args.registry_file.parent), sound_store)
    scenario_store.remove_unused()
    # Εφέ φάσματος: τα βίντεο που λείπουν φτιάχνονται στο παρασκήνιο (PR 124).
    from director.spectrum_video import SpectrumMaker
    server.spectrum_maker = SpectrumMaker(scenario_store, log=server.log)
    scenario_store.on_spectra = server.spectrum_maker.request
    server.spectrum_maker.start()

    def room_of(client_id: str) -> str | None:
        entry = trust.registry.approved_entry(client_id)
        return None if entry is None else entry.get("room")
    server.scenarios = ScenarioDistributor(scenario_store, room_of=room_of, log=server.log)
    from director.scenario_runner import ScenarioRunner
    server.runner = ScenarioRunner(scenario_store, log=server.log)
    from director.scheduler import AutomaticSchedule, ScenarioScheduler
    server.automatic_schedule = AutomaticSchedule()
    server.make_scheduler = lambda: ScenarioScheduler(
        scenario_store, server.runner, log=server.log, automatic=server.automatic_schedule)
    return server


def _ask_gui_rollback() -> bool:
    try:
        from director.qt_maintenance import ask_rollback
    except ImportError:
        return False
    return ask_rollback()


def restart_command() -> list[str]:
    """Επανεκκίνηση με ορατό παράθυρο, ακόμη και μετά από αυτόματη εκκίνηση στο tray."""
    return [sys.executable, *(arg for arg in sys.orig_argv[1:] if arg != "--tray")]


def restart_manager() -> None:
    """Νέα εκκίνηση μετά από επαναφορά ή αλλαγή κλίμακας από το GUI· το κλείδωμα έχει ήδη αφεθεί."""
    print("Επανεκκίνηση Manager…", flush=True)
    command = restart_command()
    if os.name == "nt":
        subprocess.Popen(command)  # ίδια κονσόλα· η τρέχουσα διεργασία τελειώνει αμέσως
        return
    os.execv(command[0], command)


if __name__ == "__main__":
    main()
