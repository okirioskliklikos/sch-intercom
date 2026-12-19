"""Πρωτόκολλο PCM και ελέγχου Director → Client, μόνο για έμπιστο LAN.

20-byte header: magic SI (2) | audio version (1) | type (1) |
length (4) | sequence (4) | Director monotonic timestamp µs (8).
Type 0 = PCM (640 bytes), 1 = KEEPALIVE, 2 = STREAM_STOP (χωρίς payload),
3 = CLIENT_SETTINGS, 4 = UPDATE_CHECK (Φάση 5B2: «κάνε CHECK ενημέρωσης τώρα»),
5 = CHANGE_STATUS, 6 = NEW_IDENTITY, 7 = SOUNDS (Ζωντανή ανακοίνωση Α1: λίστα ήχων),
8 = CHIME (Α2: «παίξε τοπικά τον ήχο έναρξης/λήξης»).
Από τη Φάση 5B2 ο Client δέχεται και αγνοεί άγνωστα μικρά μηνύματα ελέγχου, ώστε
νέα μηνύματα να μη χρειάζονται αλλαγή πρωτοκόλλου.
Η έκδοση σύνδεσης ελέγχεται χωριστά στο shared.identity.
"""

import select
import json
from array import array
import socket
import struct
import time
from typing import NamedTuple

SAMPLE_RATE = 16_000
CHANNELS = 1
DTYPE = "int16"
BLOCK_MS = 20
BLOCK_SAMPLES = SAMPLE_RATE * BLOCK_MS // 1000
BLOCK_BYTES = BLOCK_SAMPLES * CHANNELS * 2
DEFAULT_PORT = 50555
MAX_FRAME_BYTES = 4096
PROTOCOL_MAGIC = b"SI"
PROTOCOL_VERSION = 1
MESSAGE_PCM = 0
MESSAGE_KEEPALIVE = 1
MESSAGE_STREAM_STOP = 2
MESSAGE_CLIENT_SETTINGS = 3
MESSAGE_UPDATE_CHECK = 4
#: 5C2 (πρωτόκολλο σύνδεσης v8): κατάσταση αιτήματος αλλαγής, JSON (shared.change_request).
MESSAGE_CHANGE_STATUS = 5
#: 5C3 (πρωτόκολλο σύνδεσης v9): «νέα ταυτότητα» από τον Director, JSON {room, name, token}.
MESSAGE_NEW_IDENTITY = 6
#: Α1 (χωρίς αλλαγή πρωτοκόλλου σύνδεσης): ποιοι ήχοι έναρξης/λήξης/συναγερμού ισχύουν,
#: JSON {ρόλος: {sha256, size}} (shared.default_sounds). Παλιότερος Client το αγνοεί.
MESSAGE_SOUNDS = 7
#: Α2 (χωρίς αλλαγή πρωτοκόλλου σύνδεσης): «παίξε τοπικά τον ήχο», JSON {role, sha256}.
#: Πηγαίνει μόνο στους επιλεγμένους, στην ίδια FIFO ουρά με τα PCM και το STREAM_STOP.
MESSAGE_CHIME = 8
#: Α4 (χωρίς αλλαγή πρωτοκόλλου σύνδεσης): κείμενο ανακοίνωσης σε κομμάτια ≤ MAX_SETTINGS_BYTES
#: (shared.announcement_text), πριν από τον ήχο έναρξης, μόνο στους επιλεγμένους.
MESSAGE_TEXT = 9
#: Ένταση ανακοινώσεων (χωρίς αλλαγή πρωτοκόλλου σύνδεσης): JSON {volume} από τις Ρυθμίσεις →
#: Ήχοι του Manager (shared.announcement_volume). Σε κάθε σύνδεση και σε κάθε αλλαγή.
#: Παλιότερος Client το αγνοεί.
MESSAGE_ANNOUNCEMENT_VOLUME = 10
#: Σενάρια (docs/scenarios.md §4): JSON {rev} — ο κατάλογος σεναρίων της αίθουσας· ο Client τον
#: κατεβάζει με τα αρχεία του στη θύρα 50560 όταν δεν τον έχει.
MESSAGE_SCENARIOS = 11
#: Σενάρια (§5.1): JSON {op, run, …} — run/pause/duck/stop, στην ίδια FIFO ουρά με τα PCM.
MESSAGE_SCENARIO = 12
#: Επιβεβαίωση ακρόασης (docs/anafores.md §7.1): JSON {op: ask|done, id, …} (shared.confirm).
#: Χωρίς αλλαγή πρωτοκόλλου σύνδεσης· παλιότερος Client το αγνοεί.
MESSAGE_CONFIRM = 13
MESSAGE_ACCOUNT = 14
MESSAGE_CHAT = 15
SCENARIO_OPS = ("run", "pause", "duck", "stop", "idle")
CHIME_ROLES = ("start", "end")
MAX_SETTINGS_BYTES = 512
_HEADER = struct.Struct("!2sBBIIQ")
HEADER_BYTES = _HEADER.size


class Frame(NamedTuple):
    seq: int
    timestamp_us: int
    pcm: bytes


class ControlMessage(NamedTuple):
    kind: int
    payload: bytes = b""


def _buffered(connection) -> bool:
    """Με TLS, δεδομένα μπορεί να περιμένουν ήδη αποκρυπτογραφημένα στο SSL
    buffer ενώ το socket δεν είναι readable· τότε δεν περιμένουμε στο select."""
    pending = getattr(connection, "pending", None)
    return pending is not None and pending() > 0


def read_exact(connection: socket.socket, count: int, *,
               deadline: float | None = None) -> bytes:
    """Διαβάζει ακριβώς count bytes ή εγείρει EOFError/timeout.

    Με deadline γίνεται select() πριν από κάθε recv, χωρίς αλλαγή του socket
    timeout (χρησιμοποιείται και από το ανεξάρτητο νήμα heartbeat).
    Τμηματικά/άκυρα μηνύματα δεν ανανεώνουν τεχνητά το timeout.
    """
    data = bytearray()
    while len(data) < count:
        if deadline is not None and not _buffered(connection):
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([connection], [], [], remaining)[0]:
                raise socket.timeout("Δεν ελήφθη πλήρες έγκυρο μήνυμα")
        piece = connection.recv(count - len(data))
        if not piece:
            raise EOFError("Η σύνδεση τερματίστηκε")
        data.extend(piece)
    return bytes(data)


def encode_frame(pcm: bytes, seq: int, timestamp_us: int) -> bytes:
    """Επιστρέφει επικεφαλίδα + PCM για ένα block."""
    if len(pcm) != BLOCK_BYTES:
        raise ValueError(f"Αναμενόταν block {BLOCK_BYTES} bytes, βρέθηκαν {len(pcm)}")
    header = _HEADER.pack(PROTOCOL_MAGIC, PROTOCOL_VERSION, MESSAGE_PCM,
                          len(pcm), seq & 0xFFFFFFFF, timestamp_us)
    return header + pcm


def encode_control(kind: int) -> bytes:
    """Μόνο τα γνωστά μηνύματα ελέγχου χωρίς payload."""
    if kind not in (MESSAGE_KEEPALIVE, MESSAGE_STREAM_STOP, MESSAGE_UPDATE_CHECK):
        raise ValueError("Άγνωστος τύπος μηνύματος ελέγχου")
    return _HEADER.pack(PROTOCOL_MAGIC, PROTOCOL_VERSION, kind, 0, 0, 0)


def encode_client_settings(room: str, name: str) -> bytes:
    """Authenticated Manager assignment on the existing TLS audio channel."""
    from shared.identity import validate_identity, ROOM_PATTERN
    if not isinstance(room, str) or not ROOM_PATTERN.fullmatch(room) or room.strip() != room:
        raise ValueError("Invalid room")
    if not isinstance(name, str) or not (0 <= len(name) <= 64) or name.strip() != name:
        raise ValueError("Invalid computer name")
    if any(ord(ch) < 32 for ch in name):
        raise ValueError("Invalid computer name")
    payload = json.dumps({"room": room, "name": name},
                         ensure_ascii=False, sort_keys=True).encode("utf-8")
    if len(payload) > MAX_SETTINGS_BYTES:
        raise ValueError("Settings payload too large")
    return _HEADER.pack(PROTOCOL_MAGIC, PROTOCOL_VERSION,
                        MESSAGE_CLIENT_SETTINGS, len(payload), 0, 0) + payload


def decode_client_settings(payload: bytes) -> dict:
    if len(payload) > MAX_SETTINGS_BYTES:
        raise ValueError("Settings too large")
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Invalid Client settings") from exc
    if not isinstance(data, dict) or set(data) != {"room", "name"}:
        raise ValueError("Invalid Client settings keys")
    # The canonical encoder also enforces both field limits.
    encode_client_settings(data["room"], data["name"])
    return data


def encode_change_status(state: str, room: str = "", name: str = "") -> bytes:
    """Director → Client: τι έγινε με το αίτημα αλλαγής αίθουσας/ονόματος (5C2)."""
    from shared.change_request import encode_status
    payload = encode_status(state, room, name)
    return _HEADER.pack(PROTOCOL_MAGIC, PROTOCOL_VERSION,
                        MESSAGE_CHANGE_STATUS, len(payload), 0, 0) + payload


def encode_new_identity(room: str, name: str, token: str) -> bytes:
    """Director → Client (5C3): φτιάξε νέα ταυτότητα και ζήτα εγγραφή με αυτά τα στοιχεία.

    Στέλνεται μόνο στη σύνδεση μίας IP· το ``token`` επιστρέφει στο αίτημα εγγραφής, ώστε
    ο Manager να το εγκρίνει χωρίς κωδικό (phase5.md §6.6).
    """
    payload = json.dumps({"room": room, "name": name, "token": token},
                         ensure_ascii=False, sort_keys=True).encode("utf-8")
    decode_new_identity(payload)
    return _HEADER.pack(PROTOCOL_MAGIC, PROTOCOL_VERSION,
                        MESSAGE_NEW_IDENTITY, len(payload), 0, 0) + payload


def decode_new_identity(payload: bytes) -> dict:
    if len(payload) > MAX_SETTINGS_BYTES:
        raise ValueError("New identity payload too large")
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Invalid new identity message") from exc
    if not isinstance(data, dict) or set(data) != {"room", "name", "token"}:
        raise ValueError("Invalid new identity keys")
    from shared.change_request import check_name, check_room
    check_room(data["room"])
    check_name(data["name"])
    token = data["token"]
    if not isinstance(token, str) or len(token) != 32 or \
            any(ch not in "0123456789abcdef" for ch in token):
        raise ValueError("Invalid new identity token")
    return data


def encode_sounds(manifest: dict) -> bytes:
    """Director → Client (Α1): η τρέχουσα λίστα ήχων· τα αρχεία ζητούνται στη θύρα 50560."""
    from shared.default_sounds import check_manifest
    payload = json.dumps(check_manifest(manifest), sort_keys=True,
                         separators=(",", ":")).encode("ascii")
    if len(payload) > MAX_SETTINGS_BYTES:
        raise ValueError("Sounds payload too large")
    return _HEADER.pack(PROTOCOL_MAGIC, PROTOCOL_VERSION,
                        MESSAGE_SOUNDS, len(payload), 0, 0) + payload


def decode_sounds(payload: bytes) -> dict:
    if len(payload) > MAX_SETTINGS_BYTES:
        raise ValueError("Sounds payload too large")
    try:
        data = json.loads(payload.decode("ascii"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Invalid sounds message") from exc
    from shared.default_sounds import check_manifest
    return check_manifest(data)


def encode_announcement_volume(volume: int) -> bytes:
    """Director → Client: η ένταση των ανακοινώσεων (% της εξόδου Windows)."""
    from shared.announcement_volume import encode_payload
    payload = encode_payload(volume)
    return _HEADER.pack(PROTOCOL_MAGIC, PROTOCOL_VERSION,
                        MESSAGE_ANNOUNCEMENT_VOLUME, len(payload), 0, 0) + payload


def decode_announcement_volume(payload: bytes) -> int:
    if len(payload) > MAX_SETTINGS_BYTES:
        raise ValueError("Volume payload too large")
    from shared.announcement_volume import decode_payload
    return decode_payload(payload)


def encode_chat(op, **fields):
    from shared.chat import encode, decode_message
    payload = encode(dict(op=op, **fields))
    decode_message(payload)
    return _HEADER.pack(PROTOCOL_MAGIC, PROTOCOL_VERSION, MESSAGE_CHAT, len(payload), 0, 0) + payload


def encode_account(op: str, **fields) -> bytes:
    from shared.account import encode_message
    payload = encode_message(op, **fields)
    return _HEADER.pack(PROTOCOL_MAGIC, PROTOCOL_VERSION, MESSAGE_ACCOUNT, len(payload), 0, 0) + payload


def encode_confirm(op: str, ident: str, **fields) -> bytes:
    """Director → Client: ερώτηση επιβεβαίωσης ακρόασης ή «απαντήθηκε» (shared.confirm)."""
    from shared.confirm import encode_message
    payload = encode_message(op, ident, **fields)
    return _HEADER.pack(PROTOCOL_MAGIC, PROTOCOL_VERSION,
                        MESSAGE_CONFIRM, len(payload), 0, 0) + payload


def decode_confirm(payload: bytes) -> dict:
    from shared.confirm import decode_message
    return decode_message(payload)


def encode_chime(role: str, sha256: str) -> bytes:
    """Director → Client (Α2): παίξε τώρα τον ήχο έναρξης ή (μόλις τελειώσει η φωνή) λήξης."""
    payload = json.dumps({"role": role, "sha256": sha256}, sort_keys=True,
                         separators=(",", ":")).encode("ascii")
    decode_chime(payload)
    return _HEADER.pack(PROTOCOL_MAGIC, PROTOCOL_VERSION,
                        MESSAGE_CHIME, len(payload), 0, 0) + payload


def encode_text_frames(text: str, mode: str, ident: str | None = None) -> list[bytes]:
    """Director → Client (Α4): το κείμενο της ανακοίνωσης σε frames MESSAGE_TEXT."""
    from shared.announcement_text import encode_parts
    return [_HEADER.pack(PROTOCOL_MAGIC, PROTOCOL_VERSION, MESSAGE_TEXT, len(payload), 0, 0)
            + payload for payload in encode_parts(text, mode, ident)]


def decode_chime(payload: bytes) -> dict:
    if len(payload) > MAX_SETTINGS_BYTES:
        raise ValueError("Chime payload too large")
    try:
        data = json.loads(payload.decode("ascii"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Invalid chime message") from exc
    from shared.default_sounds import is_hash
    if not isinstance(data, dict) or set(data) != {"role", "sha256"} \
            or data["role"] not in CHIME_ROLES or not is_hash(data["sha256"]):
        raise ValueError("Invalid chime message")
    return data


def _control_frame(kind: int, payload: bytes) -> bytes:
    if len(payload) > MAX_SETTINGS_BYTES:
        raise ValueError("Control payload too large")
    return _HEADER.pack(PROTOCOL_MAGIC, PROTOCOL_VERSION, kind, len(payload), 0, 0) + payload


def _json_payload(payload: bytes) -> dict:
    if len(payload) > MAX_SETTINGS_BYTES:
        raise ValueError("Control payload too large")
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise ValueError("Invalid control message") from exc
    if not isinstance(data, dict):
        raise ValueError("Invalid control message")
    return data


def encode_scenarios(rev: str) -> bytes:
    """Manager → Client: ο τρέχων κατάλογος σεναρίων της αίθουσας (SHA-256)."""
    payload = json.dumps({"rev": rev}, separators=(",", ":")).encode("ascii")
    decode_scenarios(payload)
    return _control_frame(MESSAGE_SCENARIOS, payload)


def decode_scenarios(payload: bytes) -> str:
    data = _json_payload(payload)
    from shared.default_sounds import is_hash
    if set(data) != {"rev"} or not is_hash(data["rev"]):
        raise ValueError("Invalid scenarios message")
    return data["rev"]


def _check_scenario_message(data: dict) -> dict:
    from shared.default_sounds import is_hash
    op = data.get("op")
    if op == "idle":
        # Στη σύνδεση, όταν δεν τρέχει σενάριο για την αίθουσα: ο Client τελειώνει ό,τι έμεινε
        # ανοιχτό (π.χ. περίμενε «Συνέχεια» και χάθηκε η λήξη όσο ήταν αποσυνδεδεμένος).
        # Παλιότεροι Clients το αγνοούν (άκυρη εντολή).
        if set(data) != {"op"}:
            raise ValueError("Invalid scenario message")
        return data
    if op not in SCENARIO_OPS or not isinstance(data.get("run"), str) \
            or not 1 <= len(data["run"]) <= 32:
        raise ValueError("Invalid scenario message")
    allowed = {"run": {"op", "run", "sid", "srev", "seg", "at", "name"},
               "pause": {"op", "run", "seg", "at"},
               "duck": {"op", "run", "gain"},
               "stop": {"op", "run", "why"}}[op]
    if not set(data) <= allowed:
        raise ValueError("Invalid scenario message")
    if op in ("run", "pause"):
        for key in ("seg", "at"):
            value = data.get(key)
            if type(value) is not int or not 0 <= value <= 10 ** 9:
                raise ValueError("Invalid scenario position")
    if op == "run":
        if not isinstance(data.get("sid"), str) or len(data["sid"]) != 16 \
                or not is_hash(data.get("srev")):
            raise ValueError("Invalid scenario run")
        if "name" in data and (not isinstance(data["name"], str) or len(data["name"]) > 80):
            raise ValueError("Invalid scenario name")
    if op == "duck" and (type(data.get("gain")) is not int or not 0 <= data["gain"] <= 100):
        raise ValueError("Invalid scenario gain")
    if op == "stop" and data.get("why") not in ("stopped", "done"):
        raise ValueError("Invalid scenario stop")
    return data


def encode_scenario(**fields) -> bytes:
    """Manager → Client: εντολή εκτέλεσης σεναρίου (docs/scenarios.md §5.1)."""
    payload = json.dumps(_check_scenario_message(fields), ensure_ascii=False,
                         sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(payload) > MAX_SETTINGS_BYTES and "name" in fields:
        fields = dict(fields, name=fields["name"][:20])
        payload = json.dumps(fields, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":")).encode("utf-8")
    return _control_frame(MESSAGE_SCENARIO, payload)


def decode_scenario(payload: bytes) -> dict:
    return _check_scenario_message(_json_payload(payload))


def send_frame(connection: socket.socket, pcm: bytes, seq: int = 0,
               timestamp_us: int = 0) -> None:
    connection.sendall(encode_frame(pcm, seq, timestamp_us))


def receive_message(connection: socket.socket, *,
                    deadline: float | None = None) -> Frame | ControlMessage:
    """Ένα πλήρες PCM ή μήνυμα ελέγχου (και άγνωστο μικρό). Άκυρο μήνυμα απορρίπτεται."""
    magic, version, kind, length, seq, timestamp_us = _HEADER.unpack(
        read_exact(connection, HEADER_BYTES, deadline=deadline))
    if magic != PROTOCOL_MAGIC:
        raise ValueError("Άγνωστο πρωτόκολλο· Manager και Client πρέπει να έχουν την ίδια έκδοση")
    if version != PROTOCOL_VERSION:
        raise ValueError(f"Μη υποστηριζόμενη έκδοση πρωτοκόλλου: {version}")
    if kind == MESSAGE_PCM:
        if length != BLOCK_BYTES or length > MAX_FRAME_BYTES:
            raise ValueError(f"Μη έγκυρο μήκος block ήχου: {length}")
        return Frame(seq, timestamp_us, read_exact(connection, length, deadline=deadline))
    if kind == MESSAGE_CLIENT_SETTINGS:
        if length > MAX_SETTINGS_BYTES or seq != 0 or timestamp_us != 0:
            raise ValueError("Invalid settings control frame")
        payload = read_exact(connection, length, deadline=deadline)
        decode_client_settings(payload)
        return ControlMessage(kind, payload)
    if kind in (MESSAGE_KEEPALIVE, MESSAGE_STREAM_STOP, MESSAGE_UPDATE_CHECK):
        if length != 0 or seq != 0 or timestamp_us != 0:
            raise ValueError("Μη έγκυρο μήνυμα ελέγχου")
        return ControlMessage(kind)
    if kind == MESSAGE_CHAT:
        from shared.chat import MAX_PAYLOAD
        if not 0 < length <= MAX_PAYLOAD or seq or timestamp_us:
            raise ValueError("Μέγεθος συζήτησης")
        return ControlMessage(kind, read_exact(connection, length, deadline=deadline))
    if kind == MESSAGE_ACCOUNT:
        from shared.account import MAX_PAYLOAD
        if not 1 <= length <= MAX_PAYLOAD or seq != 0 or timestamp_us != 0:
            raise ValueError("Μη έγκυρο μέγεθος λογαριασμού")
        return ControlMessage(kind, read_exact(connection, length, deadline=deadline))
    # Νεότερο μήνυμα ελέγχου που δεν γνωρίζει αυτή η έκδοση: διαβάζεται και αγνοείται
    # από τον καλούντα. Μεγάλο ή με seq/timestamp δεν είναι μήνυμα ελέγχου: σφάλμα.
    if length > MAX_SETTINGS_BYTES or seq != 0 or timestamp_us != 0:
        raise ValueError(f"Άγνωστος τύπος μηνύματος: {kind}")
    return ControlMessage(kind, read_exact(connection, length, deadline=deadline))


def receive_frame(connection: socket.socket) -> Frame:
    """Συμβατό helper για δοκιμές καθαρής ροής PCM."""
    message = receive_message(connection)
    if not isinstance(message, Frame):
        raise ValueError("Αναμενόταν PCM frame")
    return message


def apply_gain_ramp(pcm: bytes, start_gain: float, end_gain: float) -> bytes:
    """Γραμμική αλλαγή έντασης σε block int16 (fade-in/fade-out χωρίς «κλικ»).

    Το πρώτο δείγμα παίρνει start_gain και το τελευταίο end_gain. Με σταθερό
    gain 1.0 επιστρέφεται το ίδιο block χωρίς αντιγραφή.
    """
    if start_gain >= 1.0 and end_gain >= 1.0:
        return pcm
    samples = array("h")
    samples.frombytes(pcm)
    count = len(samples)
    if count == 0:
        return pcm
    step = (end_gain - start_gain) / (count - 1) if count > 1 else 0.0
    for i in range(count):
        gain = start_gain + step * i
        samples[i] = int(samples[i] * max(0.0, min(1.0, gain)))
    return samples.tobytes()
