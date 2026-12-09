"""Πρωτόκολλο ενημερώσεων Client (Φάση 5B2, docs/phase5.md §5.3· v2 από το 5B2c).

Ξεχωριστή θύρα TCP 50560 με mTLS (ίδια διαπιστευτήρια Client με τον ήχο). Ανεξάρτητο από
το CONNECTION_PROTOCOL του ήχου, ώστε να ενημερώνεται και Client με παλιό πρωτόκολλο ήχου.

Κάθε μήνυμα: 4 bytes μήκος (big endian) + κανονικό JSON (UTF-8, ταξινομημένα κλειδιά).
Μετά από ``manifest`` και ``data`` ακολουθούν ακριβώς τα bytes που δηλώνουν.

    C → M  check         v, client_id, app, updater, protocol, failed
    M → C  offer         version, size (όλα τα αρχεία), sha256 (του manifest.json)  |  none
    C → M  get-manifest  version
    M → C  manifest      size, sig_size + manifest.json + manifest.sig
    C → M  get-file      version, path, offset, progress
    M → C  data          path, offset, size + bytes    |  busy retry  |  error reason
    C → M  report        state, version, detail, progress
    M → C  ok

v2 (5B2c): ο Client κατεβάζει μόνο τα αρχεία του manifest που δεν έχει ήδη (ίδιο SHA-256
στην έκδοση που τρέχει)· τα υπόλοιπα τα αντιγράφει τοπικά. Το v1 (λήψη όλου του .sicu)
αφαιρέθηκε: δεν υπήρξε εγκατάσταση με αυτό.
"""
from __future__ import annotations

import json
import random
import re
import struct

from shared.version import parse_version

UPDATE_PORT = 50560
UPDATE_PROTOCOL = 2
MAX_MESSAGE = 4096
#: manifest.json έως 20000 αρχεία (§5.1) χωρά άνετα.
MAX_MANIFEST_BYTES = 8 * 1024 * 1024
MAX_SIGNATURE_BYTES = 512
#: Bytes ανά «data»: ο Client ζητά το επόμενο κομμάτι μόνο όταν δεν παίζει ανακοίνωση.
CHUNK_BYTES = 256 * 1024
#: Χρονικό όριο αδράνειας σύνδεσης (§5.3).
IDLE_TIMEOUT = 30.0
MAX_DOWNLOADS = 5
BUSY_RETRY = 30
BUSY_JITTER = 10
#: Καταστάσεις που αναφέρει ο Client (REPORT) και κρατά ο Manager (updates-status.json).
STATES = ("current", "available", "downloading", "waiting", "ready", "installing",
          "installed", "failed")
_HASH = re.compile(r"^[0-9a-f]{64}$")


class UpdateProtocolError(ValueError):
    """Άκυρο μήνυμα ενημέρωσης· η σύνδεση κλείνει."""


def busy_retry() -> int:
    """30 ± 10 s, ώστε οι Clients που περιμένουν να μην ξαναέρθουν όλοι μαζί."""
    return BUSY_RETRY + random.randint(-BUSY_JITTER, BUSY_JITTER)


def _encode(message: dict) -> bytes:
    return json.dumps(message, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def send_message(stream, message: dict, payload: bytes = b"") -> None:
    encoded = _encode(message)
    if len(encoded) > MAX_MESSAGE:
        raise UpdateProtocolError("Πολύ μεγάλο μήνυμα ενημέρωσης")
    stream.sendall(struct.pack("!I", len(encoded)) + encoded + payload)


def read_exact(stream, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        block = stream.recv(min(size - len(data), 1024 * 1024))
        if not block:
            raise EOFError("Η σύνδεση ενημέρωσης έκλεισε")
        data.extend(block)
    return bytes(data)


def read_message(stream) -> dict:
    length = struct.unpack("!I", read_exact(stream, 4))[0]
    if not 1 <= length <= MAX_MESSAGE:
        raise UpdateProtocolError("Άκυρο μήκος μηνύματος ενημέρωσης")
    try:
        message = json.loads(read_exact(stream, length).decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise UpdateProtocolError("Άκυρο JSON ενημέρωσης") from exc
    if not isinstance(message, dict) or not isinstance(message.get("type"), str):
        raise UpdateProtocolError("Άκυρο μήνυμα ενημέρωσης")
    return message


# -- έλεγχος πεδίων ---------------------------------------------------------------
def _version(value) -> str:
    try:
        parse_version(value)
    except ValueError as exc:
        raise UpdateProtocolError(str(exc)) from exc
    return value


def _int(value, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise UpdateProtocolError("Άκυρος αριθμός σε μήνυμα ενημέρωσης")
    return value


def _text(value, limit: int) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise UpdateProtocolError("Άκυρο κείμενο σε μήνυμα ενημέρωσης")
    return value


def check_message(client_id: str, app: str, *, updater: int, protocol: int,
                  failed=()) -> dict:
    return {"type": "check", "v": UPDATE_PROTOCOL, "client_id": client_id, "app": app,
            "updater": updater, "protocol": protocol, "failed": list(failed)[:20]}


def parse_check(message: dict) -> dict:
    if message.get("type") != "check":
        raise UpdateProtocolError("Αναμενόταν check")
    if message.get("v") != UPDATE_PROTOCOL:
        raise UpdateProtocolError(f"Παλιός μηχανισμός ενημέρωσης (v{message.get('v')})")
    failed = message.get("failed", [])
    if not isinstance(failed, list) or len(failed) > 20:
        raise UpdateProtocolError("Άκυρη λίστα failed")
    return {"client_id": _text(message.get("client_id"), 64),
            "app": _version(message.get("app")),
            "updater": _int(message.get("updater"), 0, 1000),
            "protocol": _int(message.get("protocol"), 0, 1000),
            "failed": [_version(item) for item in failed]}


def parse_offer(message: dict) -> dict | None:
    if message.get("type") == "none":
        return None
    if message.get("type") != "offer":
        raise UpdateProtocolError("Αναμενόταν offer ή none")
    digest = message.get("sha256")
    if not isinstance(digest, str) or not _HASH.fullmatch(digest):
        raise UpdateProtocolError("Άκυρο SHA-256 στο offer")
    from shared.package import MAX_UNPACKED_BYTES
    return {"version": _version(message.get("version")),
            "size": _int(message.get("size"), 0, MAX_UNPACKED_BYTES), "sha256": digest}


def parse_get_manifest(message: dict) -> dict:
    if message.get("type") != "get-manifest":
        raise UpdateProtocolError("Αναμενόταν get-manifest")
    return {"version": _version(message.get("version"))}


def parse_get_file(message: dict) -> dict:
    if message.get("type") != "get-file":
        raise UpdateProtocolError("Αναμενόταν get-file")
    from shared.package import MAX_UNPACKED_BYTES, PackageError, safe_path
    try:
        path = safe_path(message.get("path"))
    except PackageError as exc:
        raise UpdateProtocolError(str(exc)) from exc
    progress = message.get("progress")
    return {"version": _version(message.get("version")), "path": path,
            "offset": _int(message.get("offset"), 0, MAX_UNPACKED_BYTES),
            "progress": None if progress is None else _int(progress, 0, 100)}


def report_message(state: str, version: str | None, detail: str = "",
                   progress: int | None = None) -> dict:
    message = {"type": "report", "state": state, "version": version,
               "detail": detail[:300]}
    if progress is not None:
        message["progress"] = progress
    return message


def parse_report(message: dict) -> dict:
    if message.get("type") != "report":
        raise UpdateProtocolError("Αναμενόταν report")
    state = message.get("state")
    if state not in STATES:
        raise UpdateProtocolError("Άγνωστη κατάσταση ενημέρωσης")
    version = message.get("version")
    progress = message.get("progress")
    return {"state": state, "version": None if version is None else _version(version),
            "detail": _text(message.get("detail", ""), 300),
            "progress": None if progress is None else _int(progress, 0, 100)}


# -- ήχοι ανακοινώσεων (Ζωντανή ανακοίνωση Α1) ------------------------------------------
# Ίδια θύρα και mTLS με τις ενημερώσεις, αλλά πρώτο μήνυμα «sounds» αντί για «check»:
#
#     C → M  sounds       v, client_id, have (SHA-256 που έχει ήδη, μαζί οι προκαθορισμένοι)
#     M → C  sounds-ok
#     C → M  get-sound    sha256, offset
#     M → C  sound-data   sha256, offset, size + bytes  |  busy retry  |  error reason
#     C → M  sounds-have  have
#     M → C  ok
SOUNDS_PROTOCOL = 1
SOUND_CHUNK_BYTES = 256 * 1024
MAX_HAVE = 20


def _have(value) -> list[str]:
    from shared.default_sounds import is_hash
    if not isinstance(value, list) or len(value) > MAX_HAVE or \
            any(not is_hash(item) for item in value):
        raise UpdateProtocolError("Άκυρη λίστα ήχων")
    return sorted(set(value))


def sounds_message(client_id: str, have) -> dict:
    return {"type": "sounds", "v": SOUNDS_PROTOCOL, "client_id": client_id,
            "have": sorted(set(have))[:MAX_HAVE]}


def parse_sounds(message: dict) -> dict:
    if message.get("type") != "sounds":
        raise UpdateProtocolError("Αναμενόταν sounds")
    if message.get("v") != SOUNDS_PROTOCOL:
        raise UpdateProtocolError(f"Άγνωστη έκδοση ήχων (v{message.get('v')})")
    return {"client_id": _text(message.get("client_id"), 64), "have": _have(message.get("have"))}


def parse_sounds_have(message: dict) -> list[str]:
    if message.get("type") != "sounds-have":
        raise UpdateProtocolError("Αναμενόταν sounds-have")
    return _have(message.get("have"))


def parse_get_sound(message: dict) -> dict:
    from shared.default_sounds import MAX_BYTES, is_hash
    if message.get("type") != "get-sound" or not is_hash(message.get("sha256")):
        raise UpdateProtocolError("Άκυρο get-sound")
    return {"sha256": message["sha256"], "offset": _int(message.get("offset"), 0, MAX_BYTES)}


# -- Σενάρια (docs/scenarios.md §4): κατάλογος και αρχεία στην ίδια θύρα -------------------------
#     C → M  scenarios        v, client_id, rev (ό,τι έχει ή "")
#     M → C  scenarios-ok     rev, size + κατάλογος (JSON)
#     C → M  get-media        sha256, offset
#     M → C  media-data       sha256, offset, size + bytes  |  busy retry  |  error reason
#     C → M  scenarios-have   rev, size + λίστα SHA-256 (JSON)
#     M → C  ok
SCENARIOS_PROTOCOL = 1
MAX_CATALOG_BYTES = 4 * 1024 * 1024
MAX_HAVE_BYTES = 1024 * 1024
MAX_MEDIA_BYTES = 64 * 1024 * 1024


def _rev(value, *, empty: bool = False) -> str:
    if empty and value == "":
        return ""
    if not isinstance(value, str) or not _HASH.fullmatch(value):
        raise UpdateProtocolError("Άκυρο rev σεναρίων")
    return value


def scenarios_message(client_id: str, rev: str) -> dict:
    return {"type": "scenarios", "v": SCENARIOS_PROTOCOL, "client_id": client_id, "rev": rev}


def parse_scenarios(message: dict) -> dict:
    if message.get("type") != "scenarios":
        raise UpdateProtocolError("Αναμενόταν scenarios")
    if message.get("v") != SCENARIOS_PROTOCOL:
        raise UpdateProtocolError(f"Άγνωστη έκδοση σεναρίων (v{message.get('v')})")
    return {"client_id": _text(message.get("client_id"), 64),
            "rev": _rev(message.get("rev"), empty=True)}


def parse_scenarios_ok(message: dict) -> dict:
    if message.get("type") != "scenarios-ok":
        raise UpdateProtocolError(message.get("reason") or "Ο Manager δεν έστειλε σενάρια")
    return {"rev": _rev(message.get("rev")),
            "size": _int(message.get("size"), 1, MAX_CATALOG_BYTES)}


def parse_get_media(message: dict) -> dict:
    if message.get("type") != "get-media" or not isinstance(message.get("sha256"), str) \
            or not _HASH.fullmatch(message["sha256"]):
        raise UpdateProtocolError("Άκυρο get-media")
    return {"sha256": message["sha256"], "offset": _int(message.get("offset"), 0, MAX_MEDIA_BYTES)}


def parse_scenarios_have(message: dict) -> dict:
    if message.get("type") != "scenarios-have":
        raise UpdateProtocolError("Αναμενόταν scenarios-have")
    return {"rev": _rev(message.get("rev"), empty=True),
            "size": _int(message.get("size"), 2, MAX_HAVE_BYTES)}


def decode_have(data: bytes) -> list[str]:
    try:
        items = json.loads(data.decode("ascii"))
    except (UnicodeError, ValueError) as exc:
        raise UpdateProtocolError("Άκυρη λίστα αρχείων") from exc
    if not isinstance(items, list) or any(not isinstance(i, str) or not _HASH.fullmatch(i)
                                          for i in items):
        raise UpdateProtocolError("Άκυρη λίστα αρχείων")
    return sorted(set(items))
