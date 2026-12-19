"""Διανομή μίας ροής PCM σε επιλεγμένες αίθουσες ή Clients.

Ο broadcaster δεν πιστοποιεί ο ίδιος ταυτότητες: ο Manager οφείλει
να ελέγξει το πιστοποιητικό πριν από την προσθήκη Client.
"""

import collections
import queue
import socket
import threading
import time
from collections.abc import Callable

from shared.audio import (encode_frame, encode_control, encode_client_settings,
                          encode_change_status, encode_new_identity,
                          MESSAGE_KEEPALIVE, MESSAGE_PCM, MESSAGE_STREAM_STOP,
                          MESSAGE_UPDATE_CHECK)
from shared.control import (HEARTBEAT_TIMEOUT_SECONDS, KEEPALIVE_INTERVAL_SECONDS,
                            heartbeat_receiver)
from shared.identity import validate_identity
from director.notices import address_label

#: Συνδεδεμένοι Clients ταυτόχρονα. Ροή ανά Client ~0,3 Mbps στο καλώδιο
#: (PCM 16 kHz mono + TLS/TCP/IP): 70 Clients ≈ 21 Mbps στη σύνδεση του Director.
#: Στο μέλλον μπορεί να χρειαστεί συμπίεση ήχου (π.χ. Opus)· βλ. docs/prototype.md.
MAX_CLIENTS = 70
MAX_CLIENT_PENDING_BLOCKS = 5
#: 4.3C1: ένα μήνυμα «γεμάτος» ανά Client ανά λεπτό· «περιμένει» όσο ξαναδοκιμάζει
#: (ο Client ξαναδοκιμάζει ανά 30 s όταν ο Manager είναι γεμάτος).
FULL_LOG_SECONDS = 60.0
FULL_WAITING_SECONDS = 70.0
#: 4.3C1: ίδια ταυτότητα από άλλη IP πάνω από τόσες φορές μέσα στο παράθυρο =
#: πιθανός κλωνοποιημένος υπολογιστής. Μία προειδοποίηση ανά 5 λεπτά ανά Client.
DUPLICATE_REPLACEMENTS = 3
DUPLICATE_WINDOW_SECONDS = 60.0
DUPLICATE_WARN_SECONDS = 300.0
SEND_TIMEOUT_SECONDS = 1.0
#: 5C3: «Νέα ταυτότητα στο <IP>» περιμένει τόσο την επόμενη σύνδεση από αυτή την IP.
NEW_IDENTITY_WAIT_SECONDS = 600.0


class AudioBroadcaster:
    def __init__(self, *, max_clients: int = MAX_CLIENTS,
                 queue_blocks: int = MAX_CLIENT_PENDING_BLOCKS,
                 on_event: Callable[[str], None] | None = None,
                 heartbeat_timeout: float = HEARTBEAT_TIMEOUT_SECONDS,
                 on_change_request: Callable[[str, str, str], dict | None] | None = None):
        if heartbeat_timeout <= 0:
            raise ValueError("heartbeat_timeout πρέπει να είναι θετικό")
        self.heartbeat_timeout = heartbeat_timeout
        if max_clients < 1 or queue_blocks < 1:
            raise ValueError("max_clients και queue_blocks πρέπει να είναι θετικά")
        self.max_clients = max_clients
        self.queue_blocks = queue_blocks
        self.on_event = on_event or (lambda message: None)
        #: 5C2: (client_id, αίθουσα, όνομα) → απάντηση προς τον Client ({state, room, name}).
        self.on_change_request = on_change_request
        self._lock = threading.Lock()
        self._sessions: dict[str, _ClientSession] = {}
        self._offline: dict[str, tuple[str, float]] = {}
        self._selected_rooms: frozenset[str] | None = None
        self._selected_clients: frozenset[str] | None = None
        self._sequence = 0
        self._closed = False
        self.dropped = 0
        self._full: dict[str, tuple[str, str, float, float]] = {}   # id -> room, name, seen, logged
        self._replacements: dict[str, list[tuple[float, str, str]]] = {}
        self._duplicates: dict[str, tuple[str, tuple[str, ...], float]] = {}
        #: (client_id, IP) → όνομα Windows από το HELLO (για «IP · όνομα» στην ίδια ταυτότητα).
        self._hosts: dict[tuple[str, str], str] = {}
        #: 5C3: (client_id, IP) → (frame «Νέα ταυτότητα», λήξη)
        self._identity_commands: dict[tuple[str, str], tuple[bytes, float]] = {}
        self.clock: Callable[[], float] = time.monotonic
        #: Α1: τελευταία λίστα ήχων (MESSAGE_SOUNDS)· πηγαίνει και σε κάθε νέα σύνδεση.
        self._sounds_frame: bytes | None = None
        #: Σενάρια: (client_id, αίθουσα) → μηνύματα για κάθε νέα σύνδεση (director.scenario_media,
        #: director.scenario_runner).
        self.join_hooks: list[Callable[[str, str], list[bytes]]] = []
        #: (αίθουσα, μηνύματα των join_hooks) **μετά** την αποδοχή μιας σύνδεσης, όταν τα
        #: μηνύματα μπήκαν πράγματι στην ουρά της· όχι για σύνδεση που απορρίφθηκε.
        self.join_queued_hooks: list[Callable[[str, list[bytes]], None]] = []
        self._volume_frame: bytes | None = None
        #: Επιβεβαίωση ακρόασης: (client_id, αίθουσα, όνομα, id αιτήματος) όταν ένας Client
        #: πατήσει «Ναι» (director.confirm.ConfirmRequests).
        self.on_account = None
        self.account_disconnect = None
        self.on_confirm: Callable[[str, str, str, str], None] | None = None

    @property
    def client_count(self) -> int:
        with self._lock:
            return len(self._sessions)

    def clients_snapshot(self) -> list[tuple[str, str]]:
        with self._lock:
            return sorted((key, item.room) for key, item in self._sessions.items())

    def status_snapshot(self) -> list[tuple[str, str, bool, float]]:
        """UUID, αίθουσα, online/offline, δευτερόλεπτα από τελευταία επικοινωνία."""
        now = time.monotonic()
        with self._lock:
            result = [(key, item.room, True, max(0.0, now - item.last_heartbeat))
                      for key, item in self._sessions.items()]
            result.extend((key, room, False, max(0.0, now - last))
                          for key, (room, last) in self._offline.items()
                          if key not in self._sessions)
        return sorted(result)

    def _record_heartbeat(self, session: "_ClientSession", instant: float) -> None:
        with self._lock:
            if self._sessions.get(session.client_id) is session:
                session.last_heartbeat = instant

    def set_targets(self, *, rooms: set[str] | None = None,
                    client_ids: set[str] | None = None) -> None:
        """None/None σημαίνει όλους. Κενά σύνολα σημαίνουν κανέναν."""
        if rooms is not None:
            from shared.identity import ROOM_PATTERN
            if any(not isinstance(r, str) or not ROOM_PATTERN.fullmatch(r) or r.strip() != r for r in rooms):
                raise ValueError("Μη έγκυρη αίθουσα")
        if client_ids is not None:
            from uuid import UUID
            for client_id in client_ids:
                if not isinstance(client_id, str) or str(UUID(client_id)) != client_id:
                    raise ValueError("Μη έγκυρο αναγνωριστικό Client")
        with self._lock:
            self._selected_rooms = None if rooms is None else frozenset(rooms)
            self._selected_clients = None if client_ids is None else frozenset(client_ids)
            for session in self._sessions.values():
                session.set_selected(self._is_selected(session))

    def _is_selected(self, session: "_ClientSession") -> bool:
        rooms, ids = self._selected_rooms, self._selected_clients
        return ((rooms is None and ids is None)
                or (rooms is not None and session.room in rooms)
                or (ids is not None and session.client_id in ids))

    def has_room(self, client_id: str) -> bool:
        """Χωράει ο Client; Ίδιο UUID με ενεργή σύνδεση πάντα χωράει (αντικατάσταση)."""
        with self._lock:
            return (not self._closed and (client_id in self._sessions
                                          or len(self._sessions) < self.max_clients))

    def note_full(self, client_id: str, room: str, name: str = "") -> bool:
        """Καταγράφει Client που απορρίφθηκε λόγω ορίου· True αν πρέπει να γραφτεί log."""
        now = self.clock()
        with self._lock:
            previous = self._full.get(client_id)
            log = previous is None or now - previous[3] >= FULL_LOG_SECONDS
            self._full[client_id] = (room, name, now, now if log else previous[3])
            if len(self._full) > 256:
                del self._full[min(self._full, key=lambda key: self._full[key][2])]
        return log

    def full_waiting(self) -> list[tuple[str, str, str]]:
        """Clients που περιμένουν θέση (UUID, αίθουσα, όνομα), για status/GUI."""
        now = self.clock()
        with self._lock:
            self._full = {key: value for key, value in self._full.items()
                          if now - value[2] < FULL_WAITING_SECONDS}
            return sorted((key, value[0], value[1]) for key, value in self._full.items())

    def duplicate_identities(self) -> list[tuple[str, str, tuple[str, ...]]]:
        """Ταυτότητες που χρησιμοποιούν δύο υπολογιστές (UUID, αίθουσα, IP), για status/GUI."""
        now = self.clock()
        with self._lock:
            self._duplicates = {key: value for key, value in self._duplicates.items()
                                if now - value[2] < DUPLICATE_WARN_SECONDS}
            return sorted((key, value[0], value[1]) for key, value in self._duplicates.items())

    def host_for(self, client_id: str, ip: str) -> str:
        """Όνομα Windows που δήλωσε η σύνδεση από ``ip`` ("" για παλιό Client)."""
        with self._lock:
            return self._hosts.get((client_id, ip), "")

    def client_names(self) -> dict[str, str]:
        """Όνομα υπολογιστή ανά UUID για τους συνδεδεμένους (για τις ειδοποιήσεις GUI)."""
        with self._lock:
            return {key: item.name for key, item in self._sessions.items() if item.name}

    def _note_replacement(self, client_id: str, room: str, old_ip: str,
                          new_ip: str) -> str | None:
        """Μέσα στο lock. Επιστρέφει προειδοποίηση όταν δύο IP «κλέβουν» τη σύνδεση."""
        now = self.clock()
        history = [item for item in self._replacements.get(client_id, [])
                   if now - item[0] < DUPLICATE_WINDOW_SECONDS]
        history.append((now, old_ip, new_ip))
        self._replacements[client_id] = history
        if len(self._replacements) > 256:
            del self._replacements[min(self._replacements,
                                       key=lambda key: self._replacements[key][-1][0])]
        if len(history) <= DUPLICATE_REPLACEMENTS:
            return None
        addresses = tuple(sorted({ip for _, a, b in history for ip in (a, b)}))
        previous = self._duplicates.get(client_id)
        self._duplicates[client_id] = (room, addresses, now)
        if previous is not None and now - previous[2] < DUPLICATE_WARN_SECONDS:
            self._duplicates[client_id] = (room, addresses, previous[2])
            return None
        shown = ", ".join(address_label(ip, self._hosts.get((client_id, ip), ""))
                          for ip in addresses)
        return (f"[Manager] ΠΡΟΣΟΧΗ: η ταυτότητα {client_id} ({room}) χρησιμοποιείται "
                f"από δύο υπολογιστές ({shown})· πιθανώς κλωνοποιημένος "
                f"δίσκος. Στον έναν: «Νέα ταυτότητα στο <IP>» (Αίθουσες, ⋮) "
                f"ή new-identity {client_id} <IP>, και νέα έγκριση.")

    def add_client(self, connection: socket.socket, client_id: str, room: str,
                   address: object = "local", *, name: str | None = None,
                   change_status: dict | None = None, host: str = "") -> bool:
        """Αναλαμβάνει το socket. Διπλό UUID αντικαθιστά την προηγούμενη σύνδεση."""
        validate_identity(client_id, room)
        # Σενάρια: μηνύματα που χρειάζεται κάθε νέα σύνδεση (κατάλογος αίθουσας, σενάριο που
        # τρέχει τώρα). Υπολογίζονται εκτός κλειδαριάς: οι συναρτήσεις ρωτούν τον broadcaster.
        join_frames = []
        for hook in tuple(self.join_hooks):
            try:
                join_frames.extend(hook(client_id, room))
            except Exception as exc:  # noqa: BLE001 — η σύνδεση δεν αποτυγχάνει γι' αυτό
                self.on_event(f"[Manager] Σφάλμα σύνδεσης {client_id}: {exc}")
        with self._lock:
            existing = self._sessions.get(client_id)
            if self._closed or (existing is None and len(self._sessions) >= self.max_clients):
                connection.close()
                return False
            session = _ClientSession(client_id, room, connection, address,
                                     self.queue_blocks, self._remove_client,
                                     self._record_heartbeat, self.heartbeat_timeout,
                                     on_change_request=self._change_request,
                                     on_confirm=self._confirm_answer, on_account=self._account_request)
            session.selected = self._is_selected(session)
            if name is not None:
                session.name = name
                session.enqueue(encode_client_settings(room, name))
            if change_status is not None:
                # 5C2: σε κάθε σύνδεση ο Client μαθαίνει τι έγινε με το αίτημά του.
                session.enqueue(encode_change_status(**change_status))
            if self._sounds_frame is not None:
                session.enqueue(self._sounds_frame)
            if self._volume_frame is not None:
                session.enqueue(self._volume_frame)
            for frame in join_frames:
                session.enqueue(frame)
            self._sessions[client_id] = session
            if host and _ip(address) is not None:
                self._hosts[(client_id, _ip(address))] = host
                if len(self._hosts) > 512:
                    del self._hosts[next(iter(self._hosts))]
            command = self._take_identity_command(client_id, _ip(address))
            if command is not None:
                session.enqueue(command)
            self._offline.pop(client_id, None)
            self._full.pop(client_id, None)
            warning = None
            if existing is not None:
                old_ip, new_ip = _ip(existing.address), _ip(address)
                if old_ip is not None and new_ip is not None and old_ip != new_ip:
                    warning = self._note_replacement(client_id, room, old_ip, new_ip)
        if warning is not None:
            self.on_event(warning)
        if existing is not None:
            existing.stop()
        try:
            connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            connection.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
            connection.settimeout(SEND_TIMEOUT_SECONDS)
            session.start()
        except OSError:
            self._remove_client(session)
            return False
        self.on_event(f"[Manager] {client_id} ({room}) συνδέθηκε — σύνολο {self.client_count}")
        for hook in tuple(self.join_queued_hooks):
            try:
                hook(room, join_frames)
            except Exception as exc:  # noqa: BLE001
                self.on_event(f"[Manager] Σφάλμα σύνδεσης {client_id}: {exc}")
        return True

    def publish(self, pcm: bytes, timestamp_us: int) -> tuple[int, int] | None:
        """Μόνο επιλεγμένοι λαμβάνουν PCM· οι άλλοι λαμβάνουν keepalive από το sender.

        Επιστρέφει (αύξων αριθμός, πλήθος επιλεγμένων Clients) για τις μετρήσεις 4.4.
        """
        with self._lock:
            if self._closed:
                return None
            seq = self._sequence
            self._sequence = (seq + 1) & 0xFFFFFFFF
            sessions = tuple(self._sessions.values())
            # Μετάβαση και enqueue γίνονται με ένα lock: δεν περνά PCM μετά το STOP.
            voice = encode_frame(pcm, seq, timestamp_us)
            selected = 0
            for session in sessions:
                session.set_selected(self._is_selected(session))
                if session.selected:
                    selected += 1
                    if session.enqueue(voice):
                        self.dropped += 1
        return seq, selected

    def update_client_info(self, client_id: str, room: str, name: str) -> None:
        """Apply Manager-owned room immediately and queue Client metadata update."""
        frame = encode_client_settings(room, name)
        with self._lock:
            session = self._sessions.get(client_id)
            if session is None:
                return
            # FIFO preserves settings relative to PCM; routing changes now.
            session.room = room
            session.name = name
            session.set_selected(self._is_selected(session))
            session.enqueue(frame)

    def send_change_status(self, client_id: str, status: dict) -> bool:
        """5C2: απόφαση για αίτημα αλλαγής προς τον Client, αν είναι συνδεδεμένος."""
        frame = encode_change_status(**status)
        with self._lock:
            session = self._sessions.get(client_id)
            if session is None:
                return False
            session.enqueue(frame)
        return True

    def send_new_identity(self, client_id: str, ip: str, room: str, name: str,
                          token: str) -> bool:
        """5C3: «Νέα ταυτότητα» μόνο στη σύνδεση από ``ip``. True αν στάλθηκε τώρα·
        αλλιώς στέλνεται όταν συνδεθεί ξανά αυτή η IP (έως 10 λεπτά)."""
        frame = encode_new_identity(room, name, token)
        now = self.clock()
        with self._lock:
            # Η μπάρα «Ίδια ταυτότητα…» σβήνει: η ενέργεια έγινε.
            self._duplicates.pop(client_id, None)
            self._replacements.pop(client_id, None)
            session = self._sessions.get(client_id)
            if session is not None and _ip(session.address) == ip:
                session.enqueue(frame)
                sent = True
            else:
                self._identity_commands[(client_id, ip)] = (frame,
                                                            now + NEW_IDENTITY_WAIT_SECONDS)
                sent = False
        self.on_event(f"[Manager] Νέα ταυτότητα στο {ip} ({client_id[:8]}): "
                      + ("στάλθηκε" if sent else "στέλνεται στην επόμενη σύνδεση"))
        return sent

    def _take_identity_command(self, client_id: str, ip: str | None) -> bytes | None:
        """Μέσα στο lock: εκκρεμής «Νέα ταυτότητα» για αυτή τη σύνδεση."""
        now = self.clock()
        self._identity_commands = {key: value for key, value in self._identity_commands.items()
                                   if value[1] > now}
        if ip is None:
            return None
        item = self._identity_commands.pop((client_id, ip), None)
        return None if item is None else item[0]

    def _change_request(self, session: "_ClientSession", room: str, name: str) -> None:
        """Από το νήμα ανάγνωσης του Client: αίτημα αλλαγής αίθουσας/ονόματος (v8)."""
        with self._lock:
            if self._sessions.get(session.client_id) is not session:
                return
        if self.on_change_request is None:
            return
        try:
            status = self.on_change_request(session.client_id, room, name)
        except ValueError as exc:
            self.on_event(f"[Manager] Αίτημα αλλαγής {session.client_id} δεν έγινε δεκτό: {exc}")
            return
        if status is not None:
            session.enqueue(encode_change_status(**status))

    def _account_request(self, session, data):
        with self._lock:
            if self._sessions.get(session.client_id) is not session:
                return
        if self.on_account is not None:
            self.on_account(session.client_id, session.room, session.name, data, session.enqueue)

    def _confirm_answer(self, session: "_ClientSession", ident: str) -> None:
        """Από το νήμα ανάγνωσης του Client: «Ναι» στην επιβεβαίωση ακρόασης."""
        with self._lock:
            if self._sessions.get(session.client_id) is not session:
                return
            room, name = session.room, session.name
        handler = self.on_confirm
        if handler is None:
            return
        try:
            handler(session.client_id, room, name, ident)
        except Exception as exc:  # noqa: BLE001 — η σύνδεση του Client δεν κόβεται γι' αυτό
            self.on_event(f"[Manager] Επιβεβαίωση από {session.client_id[:8]}: {exc}")

    def request_update_check(self, client_ids=None) -> int:
        """Φάση 5B2: «κάνε CHECK ενημέρωσης τώρα» (None = όλοι). Επιστρέφει πόσοι το πήραν."""
        frame = encode_control(MESSAGE_UPDATE_CHECK)
        with self._lock:
            sessions = [s for cid, s in self._sessions.items()
                        if client_ids is None or cid in client_ids]
            for session in sessions:
                session.enqueue(frame)
        return len(sessions)

    def set_sounds(self, frame: bytes) -> int:
        """Α1: νέα λίστα ήχων σε όλους τους συνδεδεμένους και στις επόμενες συνδέσεις."""
        with self._lock:
            self._sounds_frame = frame
            sessions = list(self._sessions.values())
            for session in sessions:
                session.enqueue(frame)
        return len(sessions)

    def clear_sounds(self) -> None:
        """Α1: ο Manager σταμάτησε να διανέμει (π.χ. έγινε Εφεδρικός)."""
        with self._lock:
            self._sounds_frame = None

    def set_volume(self, frame: bytes) -> int:
        """Ένταση ανακοινώσεων σε όλους τους συνδεδεμένους και στις επόμενες συνδέσεις."""
        with self._lock:
            self._volume_frame = frame
            sessions = list(self._sessions.values())
            for session in sessions:
                session.enqueue(frame)
        return len(sessions)

    def clear_volume(self) -> None:
        with self._lock:
            self._volume_frame = None

    def send_selected(self, frame: bytes) -> int:
        """Α2: μήνυμα (ήχος έναρξης/λήξης) μόνο στους επιλεγμένους, στη σειρά των PCM."""
        with self._lock:
            if self._closed:
                return 0
            count = 0
            for session in self._sessions.values():
                session.set_selected(self._is_selected(session))
                if session.selected:
                    session.enqueue(frame)
                    count += 1
        return count

    def send_to(self, client_ids, frame: bytes) -> int:
        """Σενάρια: ένα μήνυμα ελέγχου σε συγκεκριμένους συνδεδεμένους Clients."""
        return len(self.send_to_ids(client_ids, frame))

    def send_to_ids(self, client_ids, frame: bytes) -> list[tuple[str, str]]:
        """Όπως το ``send_to``, αλλά επιστρέφει (client_id, αίθουσα) όσων **μπήκε πράγματι**
        στην ουρά τους (όχι όσων ήταν στο στιγμιότυπο λίγο πριν: μπορεί να αποσυνδέθηκαν)."""
        with self._lock:
            if self._closed:
                return []
            sessions = [(cid, self._sessions[cid]) for cid in client_ids
                        if cid in self._sessions]
            for _cid, session in sessions:
                session.enqueue(frame)
        return [(cid, session.room) for cid, session in sessions]

    def resend_sounds(self, client_ids) -> int:
        """Α1: ξανά η λίστα ήχων σε όσους δεν ανέφεραν ότι έχουν τους τρέχοντες ήχους."""
        with self._lock:
            frame = self._sounds_frame
            sessions = [self._sessions[cid] for cid in client_ids if cid in self._sessions]
            if frame is not None:
                for session in sessions:
                    session.enqueue(frame)
        return len(sessions) if frame is not None else 0

    def disconnect_client(self, client_id: str) -> None:
        """Drop an authenticated Client immediately on registry revocation."""
        with self._lock:
            session = self._sessions.get(client_id)
        if session is not None:
            self._remove_client(session)

    def forget_client(self, client_id: str) -> None:
        """Ο Client δεν είναι πια εγκεκριμένος (ανάκληση, εισαγωγή μητρώου): αποσύνδεση και
        αφαίρεση από τους «εκτός σύνδεσης», ώστε η αίθουσά του να μη μένει στην κεντρική οθόνη."""
        self.disconnect_client(client_id)
        with self._lock:
            self._offline.pop(client_id, None)

    def close(self) -> None:
        with self._lock:
            self._closed = True
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for session in sessions:
            session.stop()
        for session in sessions:
            session.join(timeout=2)

    def _remove_client(self, session: "_ClientSession") -> None:
        with self._lock:
            if self._sessions.get(session.client_id) is not session:
                return
            del self._sessions[session.client_id]
            self._offline[session.client_id] = (session.room, session.last_heartbeat)
            if len(self._offline) > 128:
                oldest = min(self._offline, key=lambda key: self._offline[key][1])
                del self._offline[oldest]
        session.stop()
        if self.account_disconnect is not None:
            self.account_disconnect(session.client_id)
        self.on_event(f"[Manager] {session.client_id} αποσυνδέθηκε — σύνολο {self.client_count}")


class _FrameQueue:
    """FIFO ουρά αποστολής ενός Client: όταν γεμίσει πετιέται το **παλαιότερο PCM**, ποτέ
    μήνυμα ελέγχου (Σενάρια, docs/scenarios.md §5.1: ένα χαμένο «run»/«stop» θα άφηνε την
    αίθουσα εκτός συγχρονισμού). Η σειρά PCM/ελέγχου διατηρείται."""

    MAX_CONTROL = 1024

    def __init__(self, maxsize: int):
        self.maxsize = maxsize
        self._items: collections.deque[bytes] = collections.deque()
        self._pcm = 0
        self._ready = threading.Condition()

    @staticmethod
    def is_control(frame: bytes) -> bool:
        return len(frame) >= 4 and frame[:2] == b"SI" and frame[3] != MESSAGE_PCM

    def put(self, frame: bytes) -> bool:
        """Επιστρέφει True αν πετάχτηκε PCM για να χωρέσει."""
        dropped = False
        with self._ready:
            if self.is_control(frame):
                if len(self._items) - self._pcm >= self.MAX_CONTROL:
                    for index, item in enumerate(self._items):
                        if self.is_control(item):
                            del self._items[index]
                            break
            else:
                if self._pcm >= self.maxsize:
                    for index, item in enumerate(self._items):
                        if not self.is_control(item):
                            del self._items[index]
                            self._pcm -= 1
                            dropped = True
                            break
                self._pcm += 1
            self._items.append(frame)
            self._ready.notify()
        return dropped

    def get(self, timeout: float) -> bytes:
        with self._ready:
            if not self._items and (timeout <= 0 or
                                    not self._ready.wait_for(lambda: self._items, timeout)):
                raise queue.Empty
            frame = self._items.popleft()
            if not self.is_control(frame):
                self._pcm -= 1
            return frame

    def get_nowait(self) -> bytes:
        return self.get(0)

    def empty(self) -> bool:
        return self.qsize() == 0

    def qsize(self) -> int:
        with self._ready:
            return len(self._items)

    @property
    def queue(self) -> list[bytes]:
        with self._ready:
            return list(self._items)


def _ip(address: object) -> str | None:
    if isinstance(address, tuple) and address and isinstance(address[0], str):
        return address[0]
    return None


class _ClientSession:
    def __init__(self, client_id: str, room: str, connection: socket.socket,
                 address: object, queue_blocks: int,
                 on_disconnect: Callable[["_ClientSession"], None],
                 on_heartbeat: Callable[["_ClientSession", float], None] | None = None,
                 heartbeat_timeout: float = HEARTBEAT_TIMEOUT_SECONDS,
                 on_change_request: Callable[["_ClientSession", str, str], None] | None = None,
                 on_confirm: Callable[["_ClientSession", str], None] | None = None, on_account=None):
        self.client_id = client_id
        self.on_change_request = on_change_request
        self.on_confirm = on_confirm
        self.on_account = on_account
        self.room = room
        self.name = ""
        self.connection = connection
        self.address = address
        self.pending = _FrameQueue(queue_blocks)
        self.on_disconnect = on_disconnect
        self.on_heartbeat = on_heartbeat or (lambda session, at: None)
        self.heartbeat_timeout = heartbeat_timeout
        self.last_heartbeat = time.monotonic()
        self.selected = True
        self.bytes_sent = 0
        self.stopped = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True,
                                       name=f"audio-client-{client_id[:8]}")
        self.reader = threading.Thread(target=self._read_heartbeat, daemon=True,
                                       name=f"heartbeat-client-{client_id[:8]}")

    def start(self) -> None:
        self.thread.start()
        self.reader.start()

    def enqueue(self, frame: bytes) -> bool:
        if self.stopped.is_set():
            return False
        return self.pending.put(frame)

    def set_selected(self, selected: bool) -> None:
        """Οριοθετεί μία ανακοίνωση στην ίδια FIFO ουρά με τα PCM."""
        if self.selected and not selected:
            self.enqueue(encode_control(MESSAGE_STREAM_STOP))
        self.selected = selected

    def stop(self) -> None:
        self.stopped.set()
        try:
            self.connection.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.connection.close()

    def join(self, *, timeout: float) -> None:
        for thread in (self.thread, self.reader):
            if thread.ident is not None and threading.current_thread() is not thread:
                thread.join(timeout)

    def _read_heartbeat(self) -> None:
        try:
            heartbeat_receiver(self.connection, self.stopped,
                               lambda at: self.on_heartbeat(self, at),
                               timeout=self.heartbeat_timeout,
                               on_change_request=None if self.on_change_request is None
                               else lambda room, name: self.on_change_request(self, room, name),
                               on_confirm=None if self.on_confirm is None
                               else lambda ident: self.on_confirm(self, ident),
                               on_account=None if self.on_account is None
                               else lambda data: self.on_account(self, data))
        except (OSError, EOFError, ValueError, TimeoutError):
            pass
        finally:
            self.on_disconnect(self)

    def _run(self) -> None:
        # KEEPALIVE σε όποιον δεν έλαβε τίποτα για 0,5 s, επιλεγμένο ή όχι: αν
        # σταματήσει η λήψη μικροφώνου του Director, οι επιλεγμένοι Clients δεν
        # αποσυνδέονται άδικα στα 3 s ενώ το δίκτυο είναι υγιές.
        last_sent = time.monotonic()
        try:
            while not self.stopped.is_set():
                try:
                    frame = self.pending.get(timeout=0.1)
                except queue.Empty:
                    if time.monotonic() - last_sent < KEEPALIVE_INTERVAL_SECONDS:
                        continue
                    frame = encode_control(MESSAGE_KEEPALIVE)
                self.connection.sendall(frame)
                last_sent = time.monotonic()
                self.bytes_sent += len(frame)
        except OSError:
            pass
        finally:
            self.on_disconnect(self)


def deliver(broadcaster, client_ids, frame: bytes) -> list[tuple[str, str]]:
    """(client_id, αίθουσα) όσων πήραν το ``frame``. Για αντικείμενα χωρίς ``send_to_ids``
    (π.χ. ψεύτικα στα tests/demos): ``send_to`` και αίθουσες από το ``clients_snapshot``."""
    client_ids = list(client_ids)
    if broadcaster is None:
        return []
    method = getattr(broadcaster, "send_to_ids", None)
    if method is not None:
        return list(method(client_ids, frame))
    if not hasattr(broadcaster, "send_to"):
        return []
    broadcaster.send_to(client_ids, frame)
    rooms = dict(broadcaster.clients_snapshot())
    return [(cid, rooms[cid]) for cid in client_ids if cid in rooms]
