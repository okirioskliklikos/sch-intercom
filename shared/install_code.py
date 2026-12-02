"""Κωδικός εγκατάστασης (απόφαση χρήστη 2/12/2026): ο Client εμπιστεύεται τον Manager και ο
Manager εγκρίνει τον Client με έναν κωδικό που αλλάζει όποτε θέλει ο διαχειριστής.

Ο κωδικός είναι 12 χαρακτήρες (60 bit) από 32 σύμβολα χωρίς I, O, 0, 1, και γράφεται
``XXXX-XXXX-XXXX``. Από αυτόν και ένα τυχαίο salt βγαίνει κλειδί K με PBKDF2-HMAC-SHA256
(υπάρχει έτοιμο και στο .NET, άρα και στον έλεγχο του εγκαταστάτη με PowerShell).

Η απόδειξη δένεται με το αποτύπωμα SHA-256 του πιστοποιητικού TLS του Manager και με δύο
τυχαίους αριθμούς (ένας από κάθε πλευρά):

* ο Manager αποδεικνύει πρώτος (``manager_proof``)· ο Client ελέγχει ότι ταιριάζει με το
  πιστοποιητικό που είδε στη σύνδεση. Ένας ψεύτικος Manager έχει άλλο πιστοποιητικό, άρα
  δεν μπορεί να ξαναχρησιμοποιήσει την απόδειξη του αληθινού.
* μόνο τότε ο Client αποδεικνύει κι αυτός (``client_proof`` για τον έλεγχο του εγκαταστάτη,
  ``enroll_proof`` για την εγγραφή, δεμένη και με το υπογεγραμμένο αίτημα).

Ο κωδικός δεν ταξιδεύει ποτέ στο δίκτυο. Όποιος καταγράψει μια απάντηση του Manager θα
έπρεπε να δοκιμάσει 2^60 κωδικούς με PBKDF2 για να τον βρει.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import tempfile
import threading
import time

#: 32 σύμβολα (5 bit το καθένα)· χωρίς I, O, 0, 1 που μπερδεύονται.
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
LENGTH = 12
GROUP = 4
ITERATIONS = 200_000
SALT_BYTES = 16
NONCE_BYTES = 32
FILE_NAME = "install-code.json"
FILE_VERSION = 1

LABEL_MANAGER = b"SICM-manager"
LABEL_CHECK = b"SICM-check"
LABEL_ENROLL = b"SICM-enroll"


class InstallCodeError(ValueError):
    pass


def generate_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(LENGTH))


def normalize(text: str) -> str:
    """Δέχεται πεζά, κενά και παύλες· επιστρέφει τους 12 χαρακτήρες ή ``InstallCodeError``."""
    if not isinstance(text, str):
        raise InstallCodeError("Μη έγκυρος κωδικός εγκατάστασης")
    value = "".join(ch for ch in text.upper() if ch not in " -\t\r\n")
    if len(value) != LENGTH or any(ch not in ALPHABET for ch in value):
        raise InstallCodeError("Ο κωδικός εγκατάστασης έχει 12 χαρακτήρες, π.χ. K7QF-M2XP-9ARD")
    return value


def format_code(code: str) -> str:
    value = normalize(code)
    return "-".join(value[i:i + GROUP] for i in range(0, LENGTH, GROUP))


def derive_key(code: str, salt: bytes, iterations: int = ITERATIONS) -> bytes:
    if not 10_000 <= int(iterations) <= 10_000_000 or len(salt) < 8:
        raise InstallCodeError("Μη έγκυρες παράμετροι κωδικού")
    return hashlib.pbkdf2_hmac("sha256", normalize(code).encode("ascii"), salt,
                               int(iterations), 32)


def fingerprint(cert_der: bytes) -> bytes:
    return hashlib.sha256(cert_der).digest()


def _mac(key: bytes, label: bytes, *parts: bytes) -> bytes:
    return hmac.new(key, label + b"".join(parts), hashlib.sha256).digest()


def manager_proof(key: bytes, cert_fp: bytes, client_nonce: bytes, manager_nonce: bytes) -> bytes:
    return _mac(key, LABEL_MANAGER, cert_fp, client_nonce, manager_nonce)


def client_proof(key: bytes, cert_fp: bytes, client_nonce: bytes, manager_nonce: bytes) -> bytes:
    return _mac(key, LABEL_CHECK, cert_fp, client_nonce, manager_nonce)


def enroll_proof(key: bytes, cert_fp: bytes, client_nonce: bytes, manager_nonce: bytes,
                 request_digest: bytes) -> bytes:
    return _mac(key, LABEL_ENROLL, cert_fp, client_nonce, manager_nonce, request_digest)


def equal(a: bytes, b: bytes) -> bool:
    return hmac.compare_digest(a, b)


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def unb64(text, size: int | None = None) -> bytes:
    try:
        data = base64.b64decode(text, validate=True)
    except (ValueError, TypeError) as exc:
        raise InstallCodeError("Μη έγκυρα δεδομένα κωδικού") from exc
    if size is not None and len(data) != size:
        raise InstallCodeError("Μη έγκυρα δεδομένα κωδικού")
    return data


# --------------------------------------------------------------------- αποθήκευση (Manager)
def store_path(registry_file: Path) -> Path:
    return Path(registry_file).with_name(FILE_NAME)


def _protect(data: bytes) -> bytes:
    if os.name == "nt":
        from shared.device_identity import _dpapi
        return _dpapi(data, unprotect=False)
    return data


def _unprotect(data: bytes) -> bytes:
    if os.name == "nt":
        from shared.device_identity import _dpapi
        return _dpapi(data, unprotect=True)
    return data


def state_data(state: dict) -> dict:
    """Ελέγχει την κατάσταση του ``export_state`` (π.χ. από backup)· ``InstallCodeError``."""
    try:
        last_use = state.get("last_use")
        if last_use is not None and not isinstance(last_use, dict):
            raise ValueError("last_use")
        data = {"code": normalize(state["code"]), "salt": unb64(state["salt"]),
                "iterations": int(state["iterations"]), "created": float(state["created"]),
                "uses": int(state.get("uses", 0)), "last_use": last_use}
        if len(data["salt"]) < 8 or not 10_000 <= data["iterations"] <= 10_000_000:
            raise ValueError("παράμετροι")
        return data
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise InstallCodeError("Μη έγκυρος κωδικός εγκατάστασης στο backup") from exc


def file_bytes(data: dict) -> bytes:
    """Το ``install-code.json`` γι' αυτόν τον υπολογιστή (DPAPI στα Windows)."""
    payload = {"version": FILE_VERSION,
               "code": b64(_protect(data["code"].encode("ascii"))),
               "salt": b64(data["salt"]), "iterations": data["iterations"],
               "created": data["created"], "uses": data["uses"],
               "last_use": data["last_use"]}
    return json.dumps(payload, ensure_ascii=False, indent=1).encode("utf-8")


class InstallCodeStore:
    """Ο κωδικός του Manager στο ``install-code.json`` δίπλα στο μητρώο.

    Στα Windows ο κωδικός φυλάγεται με DPAPI (όπως το κλειδί TLS)· στο Linux (ανάπτυξη)
    σε αρχείο 0600. Το K υπολογίζεται μία φορά και κρατιέται στη μνήμη. Μετρά πόσες φορές
    χρησιμοποιήθηκε και την τελευταία χρήση, για την κάρτα «Κωδικός εγκατάστασης».
    """

    def __init__(self, path: Path, *, clock=time.time, iterations: int = ITERATIONS):
        self.path = Path(path)
        self.clock = clock
        self._iterations = iterations
        self._lock = threading.RLock()
        self._data: dict | None = None
        self._key: bytes | None = None

    # ------------------------------------------------------------ αρχείο
    def _read(self) -> dict | None:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            raise InstallCodeError(f"Δεν διαβάζεται το {self.path.name}: {exc}") from exc
        try:
            if raw.get("version") != FILE_VERSION:
                raise ValueError("άγνωστη μορφή")
            code = normalize(_unprotect(unb64(raw["code"])).decode("ascii"))
            salt = unb64(raw["salt"])
            data = {"code": code, "salt": salt, "iterations": int(raw["iterations"]),
                    "created": float(raw["created"]), "uses": int(raw.get("uses", 0)),
                    "last_use": raw.get("last_use")}
            if data["last_use"] is not None and not isinstance(data["last_use"], dict):
                raise ValueError("last_use")
            return data
        except (KeyError, TypeError, ValueError, OSError, UnicodeError) as exc:
            raise InstallCodeError(
                f"Ο κωδικός εγκατάστασης δεν ανοίγει ({exc}). Δημιουργήστε νέο κωδικό.") from exc

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=self.path.name + ".", dir=self.path.parent)
        try:
            if os.name != "nt":
                os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(file_bytes(data))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _fresh(self, code: str | None = None) -> dict:
        return {"code": normalize(code) if code else generate_code(),
                "salt": secrets.token_bytes(SALT_BYTES), "iterations": self._iterations,
                "created": self.clock(), "uses": 0, "last_use": None}

    def _ensure(self) -> dict:
        """Καλείται με κρατημένο lock· φτιάχνει κωδικό την πρώτη φορά."""
        if self._data is None:
            data = self._read()
            if data is None:
                data = self._fresh()
                self._write(data)
            self._data = data
            self._key = None
        return self._data

    # ------------------------------------------------------------ χρήση
    def params(self) -> tuple[bytes, bytes, int]:
        """(K, salt, iterations) για το πρωτόκολλο."""
        with self._lock:
            data = self._ensure()
            if self._key is None:
                self._key = derive_key(data["code"], data["salt"], data["iterations"])
            return self._key, data["salt"], data["iterations"]

    def code(self) -> str:
        with self._lock:
            return format_code(self._ensure()["code"])

    def info(self) -> dict:
        """Για την κάρτα: κωδικός, από πότε ισχύει, χρήσεις και τελευταία χρήση."""
        with self._lock:
            data = self._ensure()
            return {"code": format_code(data["code"]), "created": data["created"],
                    "uses": data["uses"], "last_use": dict(data["last_use"] or {}) or None}

    def regenerate(self, code: str | None = None) -> str:
        """Νέος κωδικός (ο παλιός παύει αμέσως)· ``code`` μόνο για δοκιμές/επαναφορά."""
        with self._lock:
            data = self._fresh(code)
            self._write(data)
            self._data, self._key = data, None
            return format_code(data["code"])

    def record_use(self, room: str, name: str) -> None:
        with self._lock:
            data = self._ensure()
            data["uses"] += 1
            data["last_use"] = {"at": self.clock(), "room": room, "name": name}
            try:
                self._write(data)
            except OSError:
                pass  # η μέτρηση δεν σταματά την έγκριση

    # ------------------------------------------------------------ backup
    def export_state(self) -> dict:
        """Ο κωδικός ακρυπτογράφητος, μόνο για το κρυπτογραφημένο payload του backup."""
        with self._lock:
            data = self._ensure()
            return {"code": data["code"], "salt": b64(data["salt"]),
                    "iterations": data["iterations"], "created": data["created"],
                    "uses": data["uses"], "last_use": data["last_use"]}

    def import_state(self, state: dict) -> None:
        with self._lock:
            data = state_data(state)
            self._write(data)
            self._data, self._key = data, None
