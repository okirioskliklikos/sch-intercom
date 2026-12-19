"""Κρυπτογραφημένο αρχείο της σελίδας «Μηνύματα» (docs/anafores.md §5, §7).

Όλα τα δεδομένα των Μηνυμάτων (εκπαιδευτικοί, μαθητές, Αναφορές, Συζητήσεις, Έγγραφα)
θα μπαίνουν σε ένα αρχείο ``messages.sicm`` στον φάκελο του Manager, κρυπτογραφημένο
με κλειδί από τον κωδικό της σελίδας:

- PBKDF2-HMAC-SHA256 με 310.000 επαναλήψεις και τυχαίο salt 16 bytes → κλειδί 32 bytes,
- AES-256-GCM με τυχαίο nonce 12 bytes σε κάθε αποθήκευση· η κεφαλίδα (μορφή, έκδοση,
  παράμετροι KDF) είναι associated data, άρα αλλοίωσή της αποτυγχάνει όπως και του
  περιεχομένου.

Ίδια κρυπτογραφία με το ``.data`` του sch-apps. Δύο κλειδώματα (απόφαση χρήστη 9/12/2026):

1. **Υπηρεσία:** το κλειδί φυλάγεται σε αυτόν τον υπολογιστή (``messages.key``, DPAPI
   CurrentUser στα Windows), ώστε μετά από επανεκκίνηση ο Manager να ανοίγει το αρχείο
   χωρίς κωδικό και να εξυπηρετεί τους εκπαιδευτικούς (:meth:`MessagesStore.auto_unlock`).
2. **Σελίδα:** το GUI ζητά ξανά τον κωδικό μετά από 4 λεπτά αδράνειας ή με το λουκέτο
   (:meth:`MessagesStore.check_password`, ``director/qt_messages.py``).

Το αρχείο δεν μπαίνει στο backup (``.sicb``)· μεταφέρεται με αντιγραφή. Αν χαθεί ο
κωδικός, τα δεδομένα δεν ανακτώνται.

Στο Linux (μόνο ανάπτυξη) το ``messages.key`` είναι το κλειδί σε αρχείο 0600.
"""
from __future__ import annotations

import base64
import json
import os
import threading
from pathlib import Path
import secrets
from datetime import datetime

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

FILE_NAME = "messages.sicm"
KEY_NAME = "messages.key"
FORMAT = "sch-intercom-messages"
VERSION = 1
ITERATIONS = 310_000
SALT_BYTES = 16
NONCE_BYTES = 12
#: Κωδικός σελίδας: τουλάχιστον 8 χαρακτήρες (απόφαση χρήστη 18/12/2026).
MIN_PASSWORD = 8
TEXT_SHORT = f"Ο κωδικός θέλει τουλάχιστον {MIN_PASSWORD} χαρακτήρες."
TEXT_MISMATCH = "Οι δύο κωδικοί δεν είναι ίδιοι."
TEXT_WRONG = "Λάθος κωδικός"
TEXT_DAMAGED = "Το αρχείο Μηνυμάτων είναι κατεστραμμένο"
KEY_BYTES = 32


class MessagesError(Exception):
    """Το αρχείο λείπει, είναι κατεστραμμένο ή ο κωδικός είναι λάθος."""


class WrongPassword(MessagesError):
    pass


def password_problem(password: str, repeat: str | None = None) -> str | None:
    """Κείμενο λάθους για νέο κωδικό σελίδας, ή None αν είναι αποδεκτός."""
    if len(password) < MIN_PASSWORD:
        return TEXT_SHORT
    if repeat is not None and password != repeat:
        return TEXT_MISMATCH
    return None


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(text) -> bytes:
    if not isinstance(text, str):
        raise ValueError("not base64 text")
    return base64.b64decode(text.encode("ascii"), validate=True)


def derive_key(password: str, salt: bytes, iterations: int = ITERATIONS) -> bytes:
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=iterations)
    return kdf.derive(password.encode("utf-8"))


def _header(salt: bytes, iterations: int) -> dict:
    return {"format": FORMAT, "version": VERSION,
            "kdf": {"name": "PBKDF2-SHA256", "iterations": iterations, "salt": _b64(salt)},
            "cipher": "AES-256-GCM"}


def _aad(header: dict) -> bytes:
    return json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")


def empty_data() -> dict:
    """Περιεχόμενο νέου αρχείου. Τα επόμενα PR προσθέτουν ενότητες (εκπαιδευτικοί κ.λπ.)."""
    return {"version": VERSION, "password_changed": datetime.now().isoformat(timespec="seconds")}


#: DPAPI για το ``messages.key`` (Windows)· μεταβλητή ώστε να ελέγχεται και στο Linux.
_WINDOWS = os.name == "nt"


def _protect(secret: bytes) -> bytes:
    if _WINDOWS:
        from shared.device_identity import _dpapi
        return _dpapi(secret, unprotect=False)
    return secret


def _unprotect(stored: bytes) -> bytes:
    if _WINDOWS:
        from shared.device_identity import _dpapi
        return _dpapi(stored, unprotect=True)
    return stored


def _write_atomic(path: Path, content: bytes, *, private: bool = False) -> None:
    temp = path.with_name(path.name + ".tmp")
    temp.unlink(missing_ok=True)
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600 if private else 0o644)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def _locked(method):
    from functools import wraps
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with self.transaction:
            return method(self, *args, **kwargs)
    return wrapped


class MessagesStore:
    """Το ``messages.sicm`` και το κλειδί που θυμάται αυτός ο υπολογιστής."""

    def __init__(self, folder: Path):
        self.transaction = threading.RLock()
        self.folder = Path(folder)
        self.path = self.folder / FILE_NAME
        self.key_path = self.folder / KEY_NAME
        self._key: bytes | None = None
        self._header: dict | None = None

    # --- κατάσταση -----------------------------------------------------------
    def exists(self) -> bool:
        return self.path.is_file()

    @property
    def unlocked(self) -> bool:
        """Η υπηρεσία έχει το κλειδί στη μνήμη (όχι η σελίδα του GUI)."""
        return self._key is not None

    # --- ανάγνωση/εγγραφή ----------------------------------------------------
    def _read(self) -> tuple[dict, bytes, bytes, bytes]:
        """Κεφαλίδα, salt, nonce, κρυπτογράφημα· ελέγχει τη μορφή πριν από κάθε χρήση.

        Κάθε πρόβλημα του αρχείου γίνεται :class:`MessagesError`, ώστε τα Μηνύματα να
        μένουν κλειδωμένα και ο Manager να ξεκινά κανονικά (κατεστραμμένο αρχείο)."""
        try:
            outer = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise MessagesError("Δεν υπάρχει αρχείο Μηνυμάτων") from exc
        except (OSError, ValueError) as exc:
            raise MessagesError(TEXT_DAMAGED) from exc
        try:
            header = outer["header"]
            if not isinstance(header, dict) or header.get("format") != FORMAT \
                    or header.get("version") != VERSION:
                raise MessagesError("Άγνωστη μορφή αρχείου Μηνυμάτων")
            kdf = header.get("kdf")
            if not isinstance(kdf, dict) or kdf.get("name") != "PBKDF2-SHA256" \
                    or type(kdf.get("iterations")) is not int \
                    or not 100_000 <= kdf["iterations"] <= 10_000_000 \
                    or header.get("cipher") != "AES-256-GCM":
                raise MessagesError("Άγνωστη μορφή αρχείου Μηνυμάτων")
            salt = _unb64(kdf.get("salt"))
            nonce = _unb64(outer["nonce"])
            data = _unb64(outer["data"])
        except MessagesError:
            raise
        except (ValueError, KeyError, TypeError) as exc:
            raise MessagesError(TEXT_DAMAGED) from exc
        if len(salt) < 8 or len(nonce) != NONCE_BYTES or len(data) < 16:
            raise MessagesError(TEXT_DAMAGED)
        return header, salt, nonce, data

    def _decrypt(self, key: bytes) -> tuple[dict, dict]:
        if not isinstance(key, bytes) or len(key) != KEY_BYTES:
            raise MessagesError("Το κλειδί Μηνυμάτων είναι κατεστραμμένο")
        header, _salt, nonce, data = self._read()
        try:
            plain = AESGCM(key).decrypt(nonce, data, _aad(header))
        except InvalidTag as exc:
            raise WrongPassword(TEXT_WRONG) from exc
        try:
            content = json.loads(plain.decode("utf-8"))
        except ValueError as exc:
            raise MessagesError(TEXT_DAMAGED) from exc
        if not isinstance(content, dict):
            raise MessagesError(TEXT_DAMAGED)
        return header, content

    def _key_for(self, password: str) -> tuple[bytes, dict]:
        header, salt, _nonce, _data = self._read()
        return derive_key(password, salt, header["kdf"]["iterations"]), header

    def _write(self, key: bytes, header: dict, content: dict) -> None:
        nonce = secrets.token_bytes(NONCE_BYTES)
        data = AESGCM(key).encrypt(nonce, json.dumps(content, ensure_ascii=False)
                                   .encode("utf-8"), _aad(header))
        body = json.dumps({"header": header, "nonce": _b64(nonce), "data": _b64(data)},
                          indent=1).encode("utf-8")
        self.folder.mkdir(parents=True, exist_ok=True)
        _write_atomic(self.path, body)

    def _remember(self, key: bytes) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        _write_atomic(self.key_path, _protect(key), private=True)

    # --- ενέργειες -----------------------------------------------------------
    @_locked
    def create(self, password: str) -> None:
        """Πρώτη ενεργοποίηση: νέο αρχείο με τον κωδικό· η υπηρεσία μένει ανοιχτή."""
        problem = password_problem(password)
        if problem:
            raise MessagesError(problem)
        if self.exists():
            raise MessagesError("Υπάρχει ήδη αρχείο Μηνυμάτων")
        salt = secrets.token_bytes(SALT_BYTES)
        header = _header(salt, ITERATIONS)
        key = derive_key(password, salt)
        self._write(key, header, empty_data())
        try:
            self._remember(key)
        except BaseException:
            # Χωρίς αποθηκευμένο κλειδί δεν μένει μισό αρχείο: η ενεργοποίηση αποτυγχάνει όλη.
            self.path.unlink(missing_ok=True)
            raise
        self._key, self._header = key, header

    def check_password(self, password: str) -> bool:
        """Σωστός κωδικός σελίδας; (ξεκλείδωμα σελίδας, απενεργοποίηση, διαγραφή)."""
        try:
            key, _old = self._key_for(password)
            self._decrypt(key)
        except WrongPassword:
            return False
        return True

    @_locked
    def unlock(self, password: str) -> None:
        """Ανοίγει την υπηρεσία με τον κωδικό και θυμάται το κλειδί (επανενεργοποίηση)."""
        key, header = self._key_for(password)
        self._decrypt(key)
        self._remember(key)
        self._key, self._header = key, header

    @_locked
    def auto_unlock(self) -> bool:
        """Στην εκκίνηση: ανοίγει με το κλειδί που θυμάται αυτός ο υπολογιστής."""
        if not (self.exists() and self.key_path.is_file()):
            return False
        try:
            key = _unprotect(self.key_path.read_bytes())
            header, _content = self._decrypt(key)
        except Exception:  # noqa: BLE001 - κομμένο κλειδί/DPAPI/αρχείο: κλειδωμένα, όχι crash
            return False
        self._key, self._header = key, header
        return True

    @_locked
    def forget(self) -> None:
        """Απενεργοποίηση: η υπηρεσία κλείνει και το κλειδί σβήνεται· τα δεδομένα μένουν."""
        self._key = self._header = None
        self._chat_people = {}
        self.key_path.unlink(missing_ok=True)

    @_locked
    def load(self) -> dict:
        if self._key is None:
            raise MessagesError("Τα Μηνύματα είναι κλειδωμένα")
        _old, content = self._decrypt(self._key)
        if getattr(self, "chat_service", None):
            from director.chats import roster
            self._chat_people = roster(content)
            self._chat_roles = repr(content.get("teacher_roles"))
        return content

    @_locked
    def save(self, content: dict) -> None:
        if self._key is None or self._header is None:
            raise MessagesError("Τα Μηνύματα είναι κλειδωμένα")
        service = getattr(self, "chat_service", None)
        if service and content.get("chats", {}).get("conversations") and hasattr(self, "_chat_people"):
            from director.chats import reconcile, roster
            reconcile(content["chats"], self._chat_people, roster(content), service.a.clock())
        self._write(self._key, self._header, content)
        if service and not service.a.closed:
            from director.chats import roster
            previous = getattr(self,"_chat_people",{})
            self._chat_people = roster(content)
            roles = repr(content.get("teacher_roles"))
            roles_changed = getattr(self,"_chat_roles",roles) != roles
            self._chat_roles = roles
            def membership(teachers):
                return [(p.id,p.full_name,p.section,p.roles,p.active) for p in teachers.values()]
            if roles_changed or membership(previous) != membership(self._chat_people):
                service.changed()

    @_locked
    def change_password(self, old: str, new: str) -> None:
        """Νέο salt και κλειδί· ξαναγράφει το αρχείο και το κλειδί του υπολογιστή."""
        problem = password_problem(new)
        if problem:
            raise MessagesError(problem)
        key, _old = self._key_for(old)
        _old, content = self._decrypt(key)
        content["password_changed"] = datetime.now().isoformat(timespec="seconds")
        salt = secrets.token_bytes(SALT_BYTES)
        header = _header(salt, ITERATIONS)
        new_key = derive_key(new, salt)
        protected = _protect(new_key)      # αν αποτύχει (DPAPI), δεν έχει αλλάξει τίποτα
        try:
            previous = self.path.read_bytes()
        except OSError as exc:
            raise MessagesError(TEXT_DAMAGED) from exc
        self._write(new_key, header, content)
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            _write_atomic(self.key_path, protected, private=True)
        except BaseException as exc:
            # Επαναφορά: το αρχείο ξαναπαίρνει τον παλιό κωδικό (το κλειδί δεν άλλαξε,
            # η εγγραφή του είναι ατομική), άρα αρχείο, κλειδί και μνήμη μένουν συνεπή.
            try:
                _write_atomic(self.path, previous)
            except BaseException:
                # Δεν έγινε ούτε επαναφορά: ισχύει ο νέος κωδικός· η μνήμη τον ακολουθεί,
                # ώστε η υπηρεσία να συνεχίζει. Το κλειδί του υπολογιστή μένει παλιό, άρα
                # στην επόμενη εκκίνηση η σελίδα ζητά τον (νέο) κωδικό.
                self._key, self._header = new_key, header
                raise MessagesError(
                    "Ο κωδικός άλλαξε, αλλά το κλειδί αυτού του υπολογιστή δεν "
                    "αποθηκεύτηκε. Μετά την επανεκκίνηση ανοίξτε με τον νέο κωδικό.") from exc
            raise
        self._key, self._header = new_key, header

    def password_changed(self) -> datetime | None:
        """Πότε άλλαξε τελευταία ο κωδικός (κάρτα «Κωδικός σελίδας»)."""
        try:
            value = self.load().get("password_changed")
            return datetime.fromisoformat(value) if isinstance(value, str) else None
        except (MessagesError, ValueError):
            return None


def transactional(method):
    from functools import wraps
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with self.store.transaction:
            return method(self, *args, **kwargs)
    return wrapped
