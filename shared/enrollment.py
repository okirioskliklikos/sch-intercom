"""Εγγραφή Client με τον κωδικό εγκατάστασης (απόφαση χρήστη 2/12/2026, πρωτόκολλο v3).

Η θύρα εγγραφής (TLS, χωριστή από τη θύρα ήχου) δεν κρατά πια εκκρεμή αιτήματα ούτε
εξαψήφιους κωδικούς. Δύο τρόποι έγκρισης, και οι δύο αυτόματοι:

* **κωδικός εγκατάστασης** (``shared.install_code``): ο Client δεν έχει ακόμη το
  πιστοποιητικό του Manager, οπότε η TLS σύνδεση δεν ελέγχεται. Ο Manager αποδεικνύει
  πρώτος ότι ξέρει τον κωδικό, δεμένα με το αποτύπωμα του πιστοποιητικού που έδειξε στη
  σύνδεση· μόνο τότε ο Client αποδεικνύει κι αυτός (``check`` για τον έλεγχο του
  εγκαταστάτη ή ``enroll`` μαζί με το υπογεγραμμένο αίτημα). Με επιτυχία ο Client κρατά
  το πιστοποιητικό του Manager (pin) και ο Manager τον εγκρίνει αμέσως.
* **σύσταση** (κλώνος ή «Νέα ταυτότητα στο <IP>»): ο Client έχει ήδη το πιστοποιητικό
  (κανονική TLS επαλήθευση) και η παλιά, εγκεκριμένη ταυτότητα υπογράφει το νέο αίτημα.

Κάθε αυτόματη έγκριση καταγράφεται (``on_approved``) για τις κάρτες «Εγκρίθηκε αυτόματα».
Μόνο ο Κύριος σε εξυπηρέτηση έχει ανοιχτή αυτή τη θύρα (``director/serving.py``).
"""
from __future__ import annotations

import base64
from collections import deque
import hashlib
import json
from pathlib import Path
import secrets
import socket
import ssl
import struct
import threading
import time
import uuid

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from shared import install_code as ic
from shared.client_registry import canonical
from shared.identity import validate_identity
from shared.transport_security import (DEFAULT_SERVER_NAME, MINIMUM_TLS_VERSION, client_context,
                                       connect_tls, server_context)

ENROLL_PORT = 50559
PROTOCOL = 3  # v3: κωδικός εγκατάστασης και αυτόματη έγκριση (χωρίς εκκρεμή αιτήματα)
MAX_MESSAGE = 8192
MAX_CONNECTIONS = 16  # ταυτόχρονες συνδέσεις στη θύρα εγγραφής
MAX_ATTEMPTS_PER_MINUTE = 8  # συνδέσεις ανά IP το λεπτό
#: Λάθος αποδείξεις κωδικού σε όλη τη θύρα το λεπτό· μετά «busy» μέχρι να περάσει το λεπτό.
MAX_WRONG_PER_MINUTE = 10
NETWORK_TIMEOUT = 8
MAX_HOSTNAME = 64
#: 5C3: αίτημα με σύσταση της παλιάς ταυτότητας (phase5.md §6.6, §6.7).
SPONSOR_CLONE = "clone"   # ο Client κατάλαβε μόνος του ότι είναι αντίγραφο (4.3C1)
SPONSOR_RESET = "reset"   # «Νέα ταυτότητα στο <IP>» από τον Manager (με token)
SPONSOR_KINDS = (SPONSOR_CLONE, SPONSOR_RESET)
#: Τρόπος αυτόματης έγκρισης (για τις κάρτες «Εγκρίθηκε αυτόματα»).
VIA_CODE = "code"
VIA_KINDS = (VIA_CODE, *SPONSOR_KINDS)

TEXT_WRONG = "Ο κωδικός δεν έγινε δεκτός."
TEXT_BUSY = "Πολλές λάθος προσπάθειες. Δοκιμάστε ξανά σε ένα λεπτό."


class EnrollmentError(ValueError):
    pass


class WrongCodeError(EnrollmentError):
    """Λάθος κωδικός εγκατάστασης (ή ψεύτικος Manager, που δεν ξέρει τον κωδικό)."""

    def __init__(self, message: str = TEXT_WRONG):
        super().__init__(message)


class BusyError(EnrollmentError):
    """Ο Manager δεν δέχεται για λίγο προσπάθειες (πολλές λάθος στο τελευταίο λεπτό)."""

    def __init__(self, message: str = TEXT_BUSY):
        super().__init__(message)


def send_message(stream, message: dict) -> None:
    encoded = canonical(message)
    if len(encoded) > MAX_MESSAGE:
        raise EnrollmentError("Enrollment message too large")
    stream.sendall(struct.pack("!I", len(encoded)) + encoded)


def _exact(stream, size: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < size:
        block = stream.recv(size - len(chunks))
        if not block:
            raise EOFError("Enrollment connection closed")
        chunks.extend(block)
    return bytes(chunks)


def read_message(stream) -> dict:
    length = struct.unpack("!I", _exact(stream, 4))[0]
    if not 1 <= length <= MAX_MESSAGE:
        raise EnrollmentError("Invalid enrollment message length")
    try:
        message = json.loads(_exact(stream, length).decode("utf-8"))
    except (ValueError, UnicodeError) as exc:
        raise EnrollmentError("Invalid enrollment JSON") from exc
    if not isinstance(message, dict):
        raise EnrollmentError("Invalid enrollment message")
    return message


def _name(value: str) -> str:
    if not isinstance(value, str) or not (1 <= len(value) <= 64):
        raise EnrollmentError("Invalid computer name")
    if value != value.strip() or any(ord(ch) < 32 for ch in value):
        raise EnrollmentError("Invalid computer name")
    return value


def _hostname(value) -> str:
    """Όνομα Windows του υπολογιστή (μόνο για εμφάνιση στον Manager)· κενό επιτρέπεται."""
    if not isinstance(value, str) or len(value) > MAX_HOSTNAME or value != value.strip() \
            or any(ord(ch) < 32 for ch in value):
        raise EnrollmentError("Invalid hostname")
    return value


def local_hostname() -> str:
    return "".join(ch for ch in socket.gethostname() if ord(ch) >= 32).strip()[:MAX_HOSTNAME]


REQUEST_FIELDS = {"type", "version", "request_id", "client_id", "room", "name", "hostname",
                  "cert_pem", "client_nonce"}


def _unsigned_request(request: dict) -> dict:
    if not isinstance(request, dict) or set(request) - {"sponsor"} != REQUEST_FIELDS | {"proof"}:
        raise EnrollmentError("Invalid enrollment fields")
    if request["type"] != "enroll" or type(request["version"]) is not int or \
            request["version"] != PROTOCOL:
        raise EnrollmentError("Unsupported enrollment version")
    try:
        if str(uuid.UUID(request["request_id"])) != request["request_id"]:
            raise ValueError
        validate_identity(request["client_id"], request["room"])
        _name(request["name"])
        _hostname(request["hostname"])
        nonce = base64.b64decode(request["client_nonce"], validate=True)
        cert = x509.load_pem_x509_certificate(request["cert_pem"].encode("ascii"))
        signature = base64.b64decode(request["proof"], validate=True)
        if len(nonce) != 32 or len(signature) > 256:
            raise ValueError
        subject = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        if len(subject) != 1 or subject[0].value != request["client_id"]:
            raise ValueError
        if not isinstance(cert.public_key(), ec.EllipticCurvePublicKey):
            raise ValueError
        unsigned = {k: request[k] for k in REQUEST_FIELDS}
        cert.public_key().verify(signature, canonical(unsigned), ec.ECDSA(hashes.SHA256()))
        # Η απόδειξη κατοχής δεν αρκεί αν το πιστοποιητικό δεν υπογράφηκε με το ίδιο κλειδί.
        cert.public_key().verify(cert.signature, cert.tbs_certificate_bytes,
                                 ec.ECDSA(cert.signature_hash_algorithm))
        return unsigned
    except (ValueError, KeyError, TypeError, InvalidSignature) as exc:
        raise EnrollmentError("Invalid Client identity or key-possession proof") from exc


def _private_key(encrypted_key: bytes, password: bytes):
    key = serialization.load_pem_private_key(encrypted_key, password=password)
    if not isinstance(key, ec.EllipticCurvePrivateKey):
        raise EnrollmentError("Expected ECDSA Client key")
    return key


def make_request(client_id: str, room: str, name: str, cert: bytes,
                 encrypted_key: bytes, password: bytes, *, hostname: str | None = None) -> dict:
    validate_identity(client_id, room)
    _name(name)
    unsigned = {
        "type": "enroll", "version": PROTOCOL,
        "request_id": str(uuid.uuid4()), "client_id": client_id, "room": room,
        "name": name, "hostname": _hostname(local_hostname() if hostname is None else hostname),
        "cert_pem": cert.decode("ascii"),
        "client_nonce": base64.b64encode(secrets.token_bytes(32)).decode("ascii")}
    key = _private_key(encrypted_key, password)
    return {**unsigned, "proof": base64.b64encode(
        key.sign(canonical(unsigned), ec.ECDSA(hashes.SHA256()))).decode("ascii")}


def request_digest(request: dict) -> bytes:
    """SHA-256 του υπογεγραμμένου αιτήματος· δένει την απόδειξη κωδικού με αυτό το αίτημα."""
    return hashlib.sha256(canonical(request)).digest()


def _sponsor_payload(unsigned: dict, kind: str, origin: str, token: str) -> bytes:
    return canonical({"type": "sponsor", "kind": kind, "origin": origin, "token": token,
                      "request": unsigned})


def make_sponsor(request: dict, kind: str, origin: str, token: str,
                 encrypted_key: bytes, password: bytes) -> dict:
    """5C3: προσθέτει στο αίτημα τη σύσταση της παλιάς ταυτότητας ``origin``.

    Υπογράφεται με το παλιό κλειδί πάνω στο νέο αίτημα· δεν δίνει περισσότερη
    εμπιστοσύνη από όση έχει ήδη όποιος κρατά αυτό το κλειδί (phase5.md §6.7).
    """
    if kind not in SPONSOR_KINDS:
        raise EnrollmentError("Unknown sponsor kind")
    unsigned = {k: v for k, v in request.items() if k not in ("proof", "sponsor")}
    key = _private_key(encrypted_key, password)
    proof = key.sign(_sponsor_payload(unsigned, kind, origin, token), ec.ECDSA(hashes.SHA256()))
    return {**request, "sponsor": {"kind": kind, "origin": origin, "token": token,
                                   "proof": base64.b64encode(proof).decode("ascii")}}


def check_sponsor(request: dict, unsigned: dict, origin_cert_pem: str) -> dict:
    """Ελέγχει μορφή και υπογραφή της σύστασης· επιστρέφει {kind, origin, token}."""
    sponsor = request.get("sponsor")
    try:
        if not isinstance(sponsor, dict) or set(sponsor) != {"kind", "origin", "token", "proof"}:
            raise ValueError
        kind, origin, token = sponsor["kind"], sponsor["origin"], sponsor["token"]
        if kind not in SPONSOR_KINDS or not isinstance(token, str) or len(token) > 64:
            raise ValueError
        if str(uuid.UUID(origin)) != origin or origin == unsigned["client_id"]:
            raise ValueError
        cert = x509.load_pem_x509_certificate(origin_cert_pem.encode("ascii"))
        signature = base64.b64decode(sponsor["proof"], validate=True)
        cert.public_key().verify(signature, _sponsor_payload(unsigned, kind, origin, token),
                                 ec.ECDSA(hashes.SHA256()))
    except (ValueError, KeyError, TypeError, AttributeError, InvalidSignature) as exc:
        raise EnrollmentError("Invalid sponsor") from exc
    return {"kind": kind, "origin": origin, "token": token}


# ======================================================================== Manager
class WrongCodeLimiter:
    """Όριο λάθος αποδείξεων σε όλη τη θύρα (όχι ανά IP: οι επιτιθέμενοι αλλάζουν IP)."""

    def __init__(self, limit: int = MAX_WRONG_PER_MINUTE, clock=time.monotonic):
        self.limit = limit
        self.clock = clock
        self._wrong: deque[float] = deque()
        self._lock = threading.Lock()

    def _trim(self, now: float) -> None:
        while self._wrong and now - self._wrong[0] >= 60:
            self._wrong.popleft()

    def blocked(self) -> bool:
        with self._lock:
            self._trim(self.clock())
            return len(self._wrong) >= self.limit

    def wrong(self) -> None:
        with self._lock:
            now = self.clock()
            self._trim(now)
            self._wrong.append(now)


class EnrollmentServer:
    """Θύρα εγγραφής: έλεγχος κωδικού εγκατάστασης και αυτόματη έγκριση.

    ``trust`` δίνει ``registry`` (``approved_entry``), ``approve(...)`` και προαιρετικά
    ``sponsor_entry(kind, origin, token)``. ``codes`` είναι το ``InstallCodeStore``.
    ``on_approved(record)`` καλείται μετά από κάθε αυτόματη έγκριση με
    {via, client_id, room, name, hostname, ip, origin?, origin_room?, origin_name?}.
    """

    def __init__(self, certfile: Path, keyfile: Path, trust, codes, *,
                 host: str = "0.0.0.0", port: int = ENROLL_PORT, log=print,
                 on_approved=None, limiter: WrongCodeLimiter | None = None):
        self.host, self.port = host, port
        self.trust = trust
        self.codes = codes
        self.log = log
        self.on_approved = on_approved
        self.limiter = limiter or WrongCodeLimiter()
        self.certfile, self.keyfile = Path(certfile), Path(keyfile)
        self.context = server_context(certfile, keyfile)
        self.cert_fp = ic.fingerprint(ssl.PEM_cert_to_DER_cert(
            self.certfile.read_text(encoding="ascii")))
        self._lock = threading.RLock()
        self._listener = None
        self._thread = None
        self._stop = threading.Event()
        self._slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self._attempts: dict[str, deque[float]] = {}
        #: Γιατί δεν άνοιξε η θύρα στο ``open`` (π.χ. κατειλημμένη), αλλιώς None.
        self.start_error: str | None = None

    # ------------------------------------------------------------ θύρα εγγραφής
    def start(self):
        with self._lock:
            if self._listener is not None:
                return
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                listener.bind((self.host, self.port))
                self.port = listener.getsockname()[1]
                listener.listen(MAX_CONNECTIONS)
                listener.settimeout(0.2)
            except BaseException:
                listener.close()
                raise
            self._stop.clear()
            self._listener = listener
            self._thread = threading.Thread(target=self._serve, daemon=True,
                                             name="enroll-listener")
            self._thread.start()
            self.log(f"[Εγγραφή] Ενεργή TLS θύρα {self.port} (κωδικός εγκατάστασης).")

    def open(self) -> bool:
        """Ανοίγει τη θύρα· αποτυχία (π.χ. κατειλημμένη) δεν σταματά τον Manager."""
        try:
            self.start()
        except OSError as exc:
            self.start_error = exc.strerror or str(exc)
            self.log(f"[Εγγραφή] Η θύρα εγγραφής {self.port} δεν άνοιξε: {self.start_error}")
            return False
        self.start_error = None
        return True

    @property
    def is_open(self) -> bool:
        with self._lock:
            return self._listener is not None

    def stop(self):
        with self._lock:
            self._stop.set()
            listener, self._listener = self._listener, None
            thread, self._thread = self._thread, None
            if listener is not None:
                listener.close()
        if thread is not None and threading.current_thread() is not thread:
            thread.join(timeout=1)
        self.log("[Εγγραφή] Η λειτουργία εγγραφής σταμάτησε.")

    def _serve(self):
        while not self._stop.is_set():
            with self._lock:
                listener = self._listener
            if listener is None:
                return
            try:
                raw, address = listener.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            with self._lock:
                now = time.monotonic()
                attempts = self._attempts.setdefault(address[0], deque())
                while attempts and now - attempts[0] >= 60:
                    attempts.popleft()
                limited = len(attempts) >= MAX_ATTEMPTS_PER_MINUTE
                if not limited:
                    attempts.append(now)
                if len(self._attempts) > 256:
                    self._attempts = {ip: q for ip, q in self._attempts.items()
                                      if q and now - q[-1] < 60}
            if limited or not self._slots.acquire(False):
                raw.close()
                continue
            threading.Thread(target=self._handle, args=(raw, address),
                             daemon=True).start()

    # ------------------------------------------------------------ πρωτόκολλο
    def _handle(self, raw, address):
        ip = address[0]
        try:
            with raw:
                raw.settimeout(NETWORK_TIMEOUT)
                with self.context.wrap_socket(raw, server_side=True) as stream:
                    message = read_message(stream)
                    kind = message.get("type")
                    if kind == "hello":
                        self._code_session(stream, message, ip)
                    elif kind == "sponsored":
                        self._sponsored(stream, message, ip)
                    else:
                        raise EnrollmentError("Unknown enrollment message")
        except (OSError, ssl.SSLError, EOFError, EnrollmentError, ValueError) as exc:
            self.log(f"[Εγγραφή] Απόρριψη {ip}: {exc}")
        finally:
            self._slots.release()

    def _code_session(self, stream, hello: dict, ip: str) -> None:
        if set(hello) != {"type", "version", "client_nonce"} or hello["version"] != PROTOCOL:
            send_message(stream, {"type": "rejected", "reason": "version"})
            raise EnrollmentError("Unsupported enrollment version")
        client_nonce = ic.unb64(hello["client_nonce"], ic.NONCE_BYTES)
        if self.limiter.blocked():
            send_message(stream, {"type": "rejected", "reason": "busy"})
            raise EnrollmentError("Too many wrong install codes; waiting")
        key, salt, iterations = self.codes.params()
        manager_nonce = secrets.token_bytes(ic.NONCE_BYTES)
        send_message(stream, {
            "type": "manager", "salt": ic.b64(salt), "iterations": iterations,
            "manager_nonce": ic.b64(manager_nonce),
            "proof": ic.b64(ic.manager_proof(key, self.cert_fp, client_nonce, manager_nonce))})
        message = read_message(stream)
        args = (key, self.cert_fp, client_nonce, manager_nonce)
        if message.get("type") == "check" and set(message) == {"type", "proof"}:
            if not ic.equal(ic.unb64(message["proof"], 32), ic.client_proof(*args)):
                self._wrong(stream, ip)
            send_message(stream, {"type": "ok"})
            self.log(f"[Εγγραφή] Σωστός κωδικός εγκατάστασης από {ip} (έλεγχος).")
            return
        if message.get("type") != "enroll" or set(message) != {"type", "request", "proof"}:
            raise EnrollmentError("Unexpected enrollment message")
        request = message["request"]
        unsigned = _unsigned_request(request)
        expected = ic.enroll_proof(*args, request_digest(request))
        if not ic.equal(ic.unb64(message["proof"], 32), expected):
            self._wrong(stream, ip)
        record = self._approve(unsigned, ip, via=VIA_CODE)
        self.codes.record_use(record["room"], record["name"])
        send_message(stream, {"type": "approved", "room": record["room"],
                              "name": record["name"]})

    def _wrong(self, stream, ip: str) -> None:
        self.limiter.wrong()
        send_message(stream, {"type": "rejected", "reason": "code"})
        raise EnrollmentError(f"Λάθος κωδικός εγκατάστασης από {ip}")

    def _sponsored(self, stream, message: dict, ip: str) -> None:
        if set(message) != {"type", "request"}:
            raise EnrollmentError("Invalid sponsored message")
        request = message["request"]
        unsigned = _unsigned_request(request)
        sponsor = request.get("sponsor")
        try:
            kind, origin = sponsor["kind"], sponsor["origin"]
            lookup = getattr(self.trust, "sponsor_entry", None)
            entry = (lookup(kind, origin, sponsor.get("token", "")) if lookup is not None
                     else self.trust.registry.approved_entry(origin))
            if entry is None:
                raise EnrollmentError("Sponsor is not an approved Client")
            check_sponsor(request, unsigned, entry["cert_pem"])
        except (EnrollmentError, KeyError, TypeError, ValueError) as exc:
            send_message(stream, {"type": "rejected", "reason": "sponsor"})
            raise EnrollmentError(f"Η σύσταση δεν έγινε δεκτή ({exc})") from exc
        record = self._approve(unsigned, ip, via=kind, origin=origin,
                               origin_room=entry["room"], origin_name=entry.get("name") or "")
        send_message(stream, {"type": "approved", "room": record["room"],
                              "name": record["name"]})

    def _approve(self, unsigned: dict, ip: str, *, via: str, origin: str | None = None,
                 origin_room: str = "", origin_name: str = "") -> dict:
        client_id = unsigned["client_id"]
        with self._lock:
            if self._stop.is_set():
                raise EnrollmentError("Registration closed")
            if self.trust.registry.approved_entry(client_id):
                raise EnrollmentError("Client already approved")
            self.trust.approve(client_id, unsigned["room"], unsigned["cert_pem"].encode("ascii"),
                               name=unsigned["name"], origin=origin,
                               hostname=unsigned["hostname"])
        record = {"via": via, "client_id": client_id, "room": unsigned["room"],
                  "name": unsigned["name"], "hostname": unsigned["hostname"], "ip": ip}
        if origin is not None:
            record.update(origin=origin, origin_room=origin_room, origin_name=origin_name)
        how = {VIA_CODE: "κωδικός εγκατάστασης", SPONSOR_CLONE: "κλώνος",
               SPONSOR_RESET: "νέα ταυτότητα"}[via]
        self.log(f"[Εγγραφή] Εγκρίθηκε αυτόματα ({how}): {unsigned['room']} · "
                 f"{unsigned['name']} ({unsigned['hostname'] or '—'}, {ip})")
        if self.on_approved is not None:
            try:
                self.on_approved(record)
            except Exception as exc:  # η καταγραφή δεν ακυρώνει την έγκριση
                self.log(f"[Εγγραφή] Δεν καταγράφηκε η έγκριση: {exc}")
        return record


# ======================================================================== Client
def _unverified_context() -> ssl.SSLContext:
    """Πρώτη επαφή: ο Client δεν έχει ακόμη το πιστοποιητικό του Manager.

    Η TLS σύνδεση δεν αυθεντικοποιείται εδώ· αυτό το κάνει η απόδειξη του Manager, που
    είναι δεμένη με το αποτύπωμα του πιστοποιητικού που είδαμε σε αυτή τη σύνδεση.
    """
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = MINIMUM_TLS_VERSION
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


class _CodeSession:
    """Μία σύνδεση κωδικού: hello → απόδειξη Manager (ελέγχεται) → απόδειξη Client."""

    def __init__(self, host: str, port: int, code: str, server_name: str):
        self.code = ic.normalize(code)
        self.raw = socket.create_connection((host, port), timeout=NETWORK_TIMEOUT)
        try:
            self.conn = connect_tls(self.raw, _unverified_context(), server_name)
            self.conn.settimeout(NETWORK_TIMEOUT)
            self.cert_der = self.conn.getpeercert(binary_form=True)
            if not self.cert_der:
                raise EnrollmentError("Ο Manager δεν έδειξε πιστοποιητικό")
            self.cert_fp = ic.fingerprint(self.cert_der)
            self.client_nonce = secrets.token_bytes(ic.NONCE_BYTES)
            send_message(self.conn, {"type": "hello", "version": PROTOCOL,
                                     "client_nonce": ic.b64(self.client_nonce)})
            reply = read_message(self.conn)
            _raise_rejected(reply)
            if reply.get("type") != "manager" or set(reply) != {
                    "type", "salt", "iterations", "manager_nonce", "proof"}:
                raise EnrollmentError("Unexpected enrollment reply")
            self.manager_nonce = ic.unb64(reply["manager_nonce"], ic.NONCE_BYTES)
            try:
                key = ic.derive_key(self.code, ic.unb64(reply["salt"]), reply["iterations"])
            except (TypeError, ValueError) as exc:
                raise EnrollmentError("Invalid install code parameters") from exc
            expected = ic.manager_proof(key, self.cert_fp, self.client_nonce, self.manager_nonce)
            if not ic.equal(ic.unb64(reply["proof"], 32), expected):
                # Λάθος κωδικός ή ψεύτικος Manager: δεν στέλνουμε τίποτα δικό μας.
                raise WrongCodeError()
            self.key = key
        except BaseException:
            if hasattr(self, "conn"):
                self.close()
            else:
                self.raw.close()
            raise

    @property
    def args(self) -> tuple:
        return self.key, self.cert_fp, self.client_nonce, self.manager_nonce

    def cert_pem(self) -> str:
        return ssl.DER_cert_to_PEM_cert(self.cert_der)

    def finish(self, message: dict, expected: str) -> dict:
        try:
            send_message(self.conn, message)
            reply = read_message(self.conn)
            _raise_rejected(reply)
            if reply.get("type") != expected:
                raise EnrollmentError("Unexpected enrollment reply")
            return reply
        finally:
            self.close()

    def close(self) -> None:
        try:
            self.conn.close()
        except OSError:
            pass
        self.raw.close()


def _raise_rejected(reply: dict) -> None:
    if reply.get("type") != "rejected":
        return
    reason = reply.get("reason")
    if reason == "code":
        raise WrongCodeError()
    if reason == "busy":
        raise BusyError()
    if reason == "sponsor":
        raise EnrollmentError("Ο Manager δεν δέχτηκε τη σύσταση της παλιάς ταυτότητας")
    if reason == "version":
        raise EnrollmentError("Ο Manager έχει άλλη έκδοση πρωτοκόλλου εγγραφής")
    raise EnrollmentError("Η εγγραφή απορρίφθηκε")


def check_install_code(host: str, port: int, code: str, *,
                       server_name: str = DEFAULT_SERVER_NAME) -> dict:
    """Έλεγχος κωδικού (εγκαταστάτης, «Επανεγγραφή»): {cert_pem, fingerprint}."""
    session = _CodeSession(host, port, code, server_name)
    session.finish({"type": "check", "proof": ic.b64(ic.client_proof(*session.args))}, "ok")
    return {"cert_pem": session.cert_pem(), "fingerprint": session.cert_fp.hex()}


def enroll_with_code(host: str, port: int, code: str, request: dict, *,
                     server_name: str = DEFAULT_SERVER_NAME) -> dict:
    """Εγγραφή με κωδικό: {cert_pem, fingerprint, room, name}· εγκρίνεται αμέσως."""
    session = _CodeSession(host, port, code, server_name)
    proof = ic.enroll_proof(*session.args, request_digest(request))
    reply = session.finish({"type": "enroll", "request": request, "proof": ic.b64(proof)},
                           "approved")
    return {"cert_pem": session.cert_pem(), "fingerprint": session.cert_fp.hex(),
            "room": reply.get("room") or request["room"],
            "name": reply.get("name") or request["name"]}


def enroll_sponsored(host: str, port: int, cafile: Path, request: dict, *,
                     server_name: str = DEFAULT_SERVER_NAME) -> dict:
    """Κλώνος / «Νέα ταυτότητα»: αίτημα με σύσταση, με έλεγχο του γνωστού Manager."""
    if "sponsor" not in request:
        raise EnrollmentError("Sponsored request without sponsor")
    raw = socket.create_connection((host, port), timeout=NETWORK_TIMEOUT)
    try:
        with connect_tls(raw, client_context(cafile), server_name) as conn:
            conn.settimeout(NETWORK_TIMEOUT)
            send_message(conn, {"type": "sponsored", "request": request})
            reply = read_message(conn)
            _raise_rejected(reply)
            if reply.get("type") != "approved":
                raise EnrollmentError("Unexpected enrollment reply")
            return {"room": reply.get("room") or request["room"],
                    "name": reply.get("name") or request["name"]}
    finally:
        raw.close()
