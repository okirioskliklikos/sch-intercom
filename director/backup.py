"""School Intercom 4.2C — encrypted portable Manager backups.

The .sicb file contains only ciphertext after an authenticated public header.
No key material or passphrase is printed, and no plaintext staging is placed
outside the Manager's protected data directory.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
import getpass
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import sys
import time
import unicodedata
import uuid

from cryptography import x509
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from shared.client_registry import canonical, digest, relation as registry_relation, verify_document
from shared.device_identity import _write_secret
from shared.manager_key import (PASS_SUFFIX, password_path as key_password_path,
                                plaintext_pem as plaintext_key_pem, protect as protect_key)

MAGIC = b"SIBK"
#: Επέκταση αρχείων backup (απόφαση χρήστη 23/11/2026· το .sib το χρησιμοποιεί το Sibelius).
EXTENSION = ".sicb"
FORMAT = 1
#: Σενάρια (9/12/2026): τα αρχεία των σεναρίων (MP3, εικόνες) μπαίνουν στο backup.
MAX_FILE = 256 * 1024 * 1024
MAX_HEADER = 4096
KDF_N = 1 << 17
INTERRUPTED = 130  # κωδικός εξόδου μετά από Ctrl+C/διακοπή (όπως τα shells)
ERROR_SECRET = "Λάθος κωδικός ή αλλοιωμένο αρχείο. Ελέγξτε και τη γλώσσα του πληκτρολογίου."


def _app_version() -> str:
    try:
        return version("school-intercom")
    except PackageNotFoundError:
        return "0.1.0"  # pyproject.toml when running directly from source


FILES = {
    "last_seen": "clients-last-seen.json",
    "director_id": "director.id",
    "gui_settings": "director-gui.json",
    # Σειρά αιθουσών (10/12/2026): παλιό backup χωρίς ενότητα = αυτόματη σειρά.
    "room_order": "room-order.json",
}
JSON_SECTIONS = {"last_seen", "gui_settings", "room_order"}
#: Δ: ενότητα παλιών backup (εκκρεμή αιτήματα του εξαψήφιου κωδικού)· αγνοείται σιωπηλά.
LEGACY_SECTIONS = {"enrollment_pending"}
LAST_BACKUP = "last-backup.json"
LAST_RESTORE = "last-restore.json"
SECTION_NAMES = frozenset({"tls_identity", "client_registry", *FILES, "media_manifest",
                           "updates_manifest", "sounds", "logs", "install_code",
                           "scenarios"})
#: 5B3: ρύθμιση ενημερώσεων Client (auto, τρέχον/προηγούμενο πακέτο). Τα .sicu ΔΕΝ μπαίνουν
#: στο κρυπτογραφημένο backup (16 MiB όριο)· προαιρετικό αντίγραφο στον φάκελο «<όνομα>-updates».
UPDATES_LABELS = ("current", "previous")
UPDATE_ENTRY_KEYS = {"version", "file", "size", "sha256", "min_updater",
                     "connection_protocol", "created_at", "imported_at"}


class BackupError(ValueError):
    def __init__(self, message: str, status: int = 2):
        super().__init__(message)
        self.status = status


class BackupLocked(BackupError):
    def __init__(self):
        super().__init__("Ο Manager τρέχει. Κλείστε τον πρώτα.", 4)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _un64(text: str) -> bytes:
    return base64.b64decode(text, validate=True)


def _json(data: bytes) -> dict:
    value = json.loads(data)
    if not isinstance(value, dict):
        raise ValueError("Expected JSON object")
    return value


PASSWORD_MIN = 8   # O kirios Kliklikos 23/11/2026: 8 αντί για 12


def _password(value: str, *, strict: bool = True) -> bytes:
    value = unicodedata.normalize("NFC", value)
    if strict and len(value) < PASSWORD_MIN:
        raise BackupError(f"Ο κωδικός χρειάζεται τουλάχιστον {PASSWORD_MIN} χαρακτήρες.")
    return value.encode("utf-8")


def _key(password: bytes, salt: bytes, n: int, p: int = 1) -> bytes:
    return Scrypt(salt=salt, length=32, n=n, r=8, p=p).derive(password)


def _pair(cert: bytes, secret: bytes) -> str:
    certificate = x509.load_pem_x509_certificate(cert)
    key = serialization.load_pem_private_key(secret, password=None)
    public_a = certificate.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    public_b = key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    if public_a != public_b:
        raise BackupError("Το ιδιωτικό κλειδί δεν ταιριάζει με το πιστοποιητικό.")
    return certificate.fingerprint(hashes.SHA256()).hex(":").upper()


def _paths(registry_file: Path, tls_cert: Path, tls_key: Path) -> dict[str, dict[str, Path]]:
    base = registry_file.parent
    return {
        "tls_identity": {"cert.pem": tls_cert, "key.pem": tls_key},
        "client_registry": {"clients-registry.json": registry_file},
        **{name: {filename: base / filename} for name, filename in FILES.items()},
    }


def _read_sections(registry_file: Path, tls_cert: Path, tls_key: Path) -> tuple[dict, dict]:
    sections = {}
    for name, paths in _paths(registry_file, tls_cert, tls_key).items():
        if name in ("tls_identity", "client_registry") or all(p.exists() for p in paths.values()):
            raw = {}
            for filename, path in paths.items():
                raw[filename] = path.read_bytes()
                if name in JSON_SECTIONS:
                    try:
                        _json(raw[filename])
                    except ValueError:
                        # Μία επανάληψη: ο Manager μπορεί να γράφει το αρχείο εκείνη τη στιγμή.
                        time.sleep(0.2)
                        raw[filename] = path.read_bytes()
                        _json(raw[filename])
            if name == "tls_identity":
                # 4.2C2: στον δίσκο κρυπτογραφημένο (DPAPI)· στο payload ξεκλείδωτο, γιατί
                # το DPAPI δεν μεταφέρεται. Το payload είναι ήδη κρυπτογραφημένο (AES-GCM).
                raw["key.pem"] = plaintext_key_pem(tls_key)
            sections[name] = {"schema": 1, "files": {k: _b64(v) for k, v in raw.items()}}
    cert = _un64(sections["tls_identity"]["files"]["cert.pem"])
    secret = _un64(sections["tls_identity"]["files"]["key.pem"])
    fingerprint = _pair(cert, secret)
    doc = _json(_un64(sections["client_registry"]["files"]["clients-registry.json"]))
    registry = verify_document(doc, cert)
    return sections, {
        "fingerprint": fingerprint, "registry": registry,
        "registry_hash": digest(registry),
    }


def _media_entries(media_dir: Path) -> list[dict]:
    entries = []
    if not media_dir.is_dir():
        return entries
    for path in sorted(media_dir.iterdir()):
        if path.is_symlink() or not path.is_file() or path.suffix.lower() != ".mp3":
            continue
        content = path.read_bytes()
        entries.append({"name": path.name, "size": len(content),
                        "sha256": hashlib.sha256(content).hexdigest(), "role": None})
    return entries


def _updates_config(base: Path) -> dict | None:
    """Η ρύθμιση ενημερώσεων του Manager, ή None αν δεν έχει γίνει ποτέ εισαγωγή πακέτου."""
    from director.updates import CONFIG_FILE, updates_dir
    path = updates_dir(base) / CONFIG_FILE
    if not path.exists():
        return None
    config = _json(path.read_bytes())
    return {"auto": bool(config.get("auto", True)),
            **{label: config.get(label) for label in UPDATES_LABELS}}


def update_packages(section: dict | None) -> list[dict]:
    """Τα πακέτα (τρέχον πρώτα) που αναφέρει η ενότητα «updates_manifest»."""
    if not section:
        return []
    return [section["config"][label] for label in UPDATES_LABELS
            if section["config"].get(label)]


def updates_copy_dir(path: Path) -> Path:
    path = Path(path)
    return path.with_name(path.stem + "-updates")


def _valid_update_entry(entry) -> bool:
    return (isinstance(entry, dict) and UPDATE_ENTRY_KEYS <= set(entry)
            and isinstance(entry["version"], str) and isinstance(entry["file"], str)
            and Path(entry["file"]).name == entry["file"] and entry["file"].endswith(".sicu")
            and isinstance(entry["sha256"], str) and len(entry["sha256"]) == 64
            and type(entry["size"]) is int and entry["size"] > 0)


def _sounds_section(base: Path) -> dict | None:
    """Α1: οι δικοί μας ήχοι ανακοινώσεων (≤2 MB ο καθένας) μέσα στο κρυπτογραφημένο backup,
    και η ένταση ανακοινώσεων («volume» στο sounds.json). Χωρίς δικό μας ήχο και με
    προκαθορισμένη ένταση δεν γράφεται ενότητα (επαναφορά = προκαθορισμένα)."""
    from director.sounds import SoundStore, sounds_dir
    store = SoundStore(sounds_dir(base))
    config = store.config()
    files = {}
    for role, entry in sorted(config["sounds"].items()):
        path = store.folder / entry["file"]
        try:
            data = path.read_bytes()
        except OSError:
            del config["sounds"][role]      # λείπει: στην επαναφορά παίζει ο προκαθορισμένος
            continue
        if hashlib.sha256(data).hexdigest() != entry["sha256"]:
            del config["sounds"][role]
            continue
        files[entry["file"]] = _b64(data)
    if not config["sounds"] and "volume" not in config:
        return None
    return {"schema": 1, "config": config, "files": files}


def _scenarios_section(base: Path) -> dict | None:
    """Σενάρια (docs/scenarios.md §10): scenarios.json και τα αρχεία τους. Χωρίς σενάρια και
    χωρίς εξαιρέσεις δεν γράφεται ενότητα."""
    from director.scenarios import ScenarioStore, scenarios_dir
    store = ScenarioStore(scenarios_dir(base))
    doc = store.doc()
    if not doc["scenarios"] and not doc["exceptions"]:
        return None
    files = store.backup_files()
    present = {name.split(".")[0] for name in files}
    doc["files"] = {sha: entry for sha, entry in doc["files"].items() if sha in present}
    return {"schema": 1, "config": doc, "files": {name: _b64(data) for name, data in files.items()}}


def _valid_scenarios(section: dict) -> bool:
    from director.scenarios import check_doc
    from shared.scenario import ScenarioError
    config, files = section.get("config"), section.get("files")
    if not isinstance(config, dict) or not isinstance(files, dict):
        return False
    try:
        doc = check_doc(config)
    except ScenarioError:
        return False
    expected = {f"{sha}.{entry['ext']}": sha for sha, entry in doc["files"].items()}
    if set(files) != set(expected):
        return False
    for name, encoded in files.items():
        try:
            data = _un64(encoded)
        except (ValueError, TypeError):
            return False
        if hashlib.sha256(data).hexdigest() != expected[name]:
            return False
    return True


def _logs_section(base: Path) -> dict | None:
    """Α4: οι Καταγραφές (logs/announcements.jsonl). Χωρίς αρχείο δεν γράφεται ενότητα."""
    from director.announcement_log import FILE, log_path
    try:
        data = log_path(base).read_bytes()
    except OSError:
        return None
    if not data:
        return None
    return {"schema": 1, "files": {FILE: _b64(data)}}


def _valid_logs(section: dict) -> bool:
    from director.announcement_log import FILE
    files = section.get("files")
    if not isinstance(files, dict) or set(files) != {FILE}:
        return False
    try:
        _un64(files[FILE]).decode("utf-8")
    except (ValueError, TypeError, UnicodeError):
        return False
    return True


def _valid_sounds(section: dict) -> bool:
    from director.sounds import valid_entry
    from shared.default_sounds import ROLES
    config, files = section.get("config"), section.get("files")
    if not isinstance(config, dict) or not isinstance(config.get("sounds"), dict) \
            or not isinstance(files, dict):
        return False
    if "volume" in config:
        from shared.announcement_volume import valid
        if not valid(config["volume"]):
            return False
    entries = config["sounds"]
    if any(role not in ROLES or not valid_entry(entry) for role, entry in entries.items()):
        return False
    if set(files) != {entry["file"] for entry in entries.values()}:
        return False
    for entry in entries.values():
        try:
            data = _un64(files[entry["file"]])
        except (ValueError, TypeError):
            return False
        if len(data) != entry["size"] or hashlib.sha256(data).hexdigest() != entry["sha256"]:
            return False
    return True


def _validate_contents(contents: dict) -> tuple[dict, dict, list[str]]:
    manifest = contents["manifest"]
    sections = contents["sections"]
    if not isinstance(manifest, dict) or not isinstance(sections, dict):
        raise BackupError("Μη έγκυρο περιεχόμενο backup.")
    if manifest.get("backup_format", 0) > FORMAT:
        raise BackupError("Το backup δημιουργήθηκε από νεότερη έκδοση. Αναβαθμίστε πρώτα τον Manager.")
    if manifest.get("backup_format") != FORMAT:
        raise BackupError("Μη υποστηριζόμενη μορφή backup.")
    if not isinstance(manifest.get("sections"), dict):
        raise BackupError("Μη έγκυρο manifest.")
    for mandatory in ("tls_identity", "client_registry"):
        if mandatory not in sections:
            raise BackupError("Το backup δεν περιέχει υποχρεωτική ενότητα: " + mandatory)
    warnings = []
    validated = {}
    for name, section in sections.items():
        if name in LEGACY_SECTIONS:
            continue
        if name not in SECTION_NAMES:
            warnings.append("Αγνοήθηκε: " + name)
            continue
        if not isinstance(section, dict) or type(section.get("schema")) is not int:
            raise BackupError("Μη έγκυρη ενότητα backup.")
        if section["schema"] != 1:
            if name in ("tls_identity", "client_registry"):
                raise BackupError("Μη υποστηριζόμενη υποχρεωτική ενότητα.")
            warnings.append("Αγνοήθηκε: " + name)
            continue
        if name not in manifest["sections"] or not isinstance(manifest["sections"][name], dict):
            raise BackupError("Λείπει hash ενότητας.")
        if hashlib.sha256(canonical(section)).hexdigest() != manifest["sections"][name]["sha256"]:
            raise BackupError("Ασυμφωνία ακεραιότητας ενότητας.")
        if name == "media_manifest":
            entries = section.get("files", [])
            if not isinstance(entries, list) or any(
                    not isinstance(e, dict) or not isinstance(e.get("name"), str)
                    or Path(e["name"]).name != e["name"] or e["name"] in (".", "..")
                    or not isinstance(e.get("sha256"), str)
                    or len(e["sha256"]) != 64
                    or type(e.get("size")) is not int or e["size"] < 0
                    for e in entries):
                raise BackupError("Μη έγκυρο manifest MP3.")
        elif name == "sounds":
            if not _valid_sounds(section):
                raise BackupError("Μη έγκυρη ενότητα ήχων.")
        elif name == "scenarios":
            if not _valid_scenarios(section):
                raise BackupError("Μη έγκυρη ενότητα σεναρίων.")
        elif name == "logs":
            if not _valid_logs(section):
                raise BackupError("Μη έγκυρη ενότητα καταγραφών.")
        elif name == "install_code":
            from shared.install_code import InstallCodeError, state_data
            try:
                state_data(section.get("state") if isinstance(section.get("state"), dict) else {})
            except InstallCodeError as exc:
                raise BackupError("Μη έγκυρη ενότητα κωδικού εγκατάστασης.") from exc
        elif name == "updates_manifest":
            config = section.get("config")
            if (not isinstance(config, dict) or not isinstance(config.get("auto"), bool)
                    or any(config.get(label) is not None
                           and not _valid_update_entry(config.get(label))
                           for label in UPDATES_LABELS)):
                raise BackupError("Μη έγκυρη ενότητα ενημερώσεων.")
        else:
            if not isinstance(section.get("files"), dict):
                raise BackupError("Μη έγκυρα αρχεία ενότητας.")
            required_files = _paths(Path("clients-registry.json"),
                                    Path("cert.pem"), Path("key.pem"))[name]
            if set(section["files"]) != set(required_files):
                raise BackupError("Μη έγκυρα ονόματα αρχείων ενότητας.")
        validated[name] = section
    cert = _un64(validated["tls_identity"]["files"]["cert.pem"])
    secret = _un64(validated["tls_identity"]["files"]["key.pem"])
    fingerprint = _pair(cert, secret)
    doc = _json(_un64(validated["client_registry"]["files"]["clients-registry.json"]))
    registry = verify_document(doc, cert)
    if (manifest["tls_fingerprint"] != fingerprint
            or manifest["school_id"] != registry["school_id"]
            or manifest["registry_hash"] != digest(registry)
            or manifest["registry_version"] != registry["registry_version"]):
        raise BackupError("Το manifest δεν συμφωνεί με την ταυτότητα ή το μητρώο.")
    for name in JSON_SECTIONS.intersection(validated):
        for encoded in validated[name]["files"].values():
            _json(_un64(encoded))
    return manifest, validated, warnings


def _write_exclusive(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def _replace_with_retry(source: Path, target: Path) -> None:
    for attempt in range(3):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == 2:
                raise
            time.sleep(0.5)


def create(out: Path, password: str, *, registry_file: Path, tls_cert: Path,
           tls_key: Path, media_dir: Path, media_copy: str = "no",
           updates_copy: str = "no", kdf_n: int = KDF_N) -> tuple[Path, list[str]]:
    secret = _password(password)
    sections, info = _read_sections(registry_file, tls_cert, tls_key)
    media = _media_entries(media_dir)
    if media:
        sections["media_manifest"] = {
            "schema": 1, "folder": str(media_dir), "files": media}
    updates = _updates_config(registry_file.parent)
    if updates is not None:
        sections["updates_manifest"] = {"schema": 1, "config": updates}
    sounds = _sounds_section(registry_file.parent)
    if sounds is not None:
        sections["sounds"] = sounds
    logs = _logs_section(registry_file.parent)
    if logs is not None:
        sections["logs"] = logs
    scenarios = _scenarios_section(registry_file.parent)
    if scenarios is not None:
        sections["scenarios"] = scenarios
    # Δ: ο κωδικός εγκατάστασης ακρυπτογράφητος μόνο μέσα στο κρυπτογραφημένο payload
    # (το DPAPI δεν μεταφέρεται σε άλλο υπολογιστή).
    from shared.install_code import InstallCodeStore, store_path as install_code_path
    if install_code_path(registry_file).exists():
        sections["install_code"] = {
            "schema": 1, "state": InstallCodeStore(install_code_path(registry_file)).export_state()}
    created = _now()
    manifest = {
        "backup_format": FORMAT, "created_at": created, "app_version": _app_version(),
        "source_computer": socket.gethostname(), "school_id": info["registry"]["school_id"],
        "registry_version": info["registry"]["registry_version"],
        "registry_hash": info["registry_hash"], "tls_fingerprint": info["fingerprint"],
        "sections": {name: {"schema": sec["schema"],
                            "sha256": hashlib.sha256(canonical(sec)).hexdigest()}
                     for name, sec in sections.items()},
    }
    payload = canonical({"manifest": manifest, "sections": sections})
    salt, nonce = os.urandom(16), os.urandom(12)
    header = canonical({
        "format": FORMAT, "created_at": created, "app_version": _app_version(),
        "kdf": {"name": "scrypt", "n": kdf_n, "r": 8, "p": 1, "salt": _b64(salt)},
        "cipher": {"name": "AES-256-GCM", "nonce": _b64(nonce)},
    })
    prefix = MAGIC + struct.pack(">I", len(header)) + header
    encrypted = prefix + AESGCM(_key(secret, salt, kdf_n)).encrypt(nonce, payload, prefix)
    if len(encrypted) > MAX_FILE:
        raise BackupError("Το backup υπερβαίνει τα 256 MiB.")
    out = Path(out)
    if out.is_dir() or not out.suffix:
        out = out / ("sch-intercom-backup-" + datetime.now().strftime("%Y%m%d-%H%M") + EXTENSION)
    if out.exists() or out.with_name(out.name + ".tmp").exists():
        raise BackupError("Το backup υπάρχει ήδη· δεν αντικαθίσταται.")
    warnings = []
    try:
        if out.resolve().is_relative_to(registry_file.parent.resolve()):
            warnings.append("Το backup είναι στον ίδιο δίσκο με τα δεδομένα. Προτιμήστε USB ή άλλο υπολογιστή.")
    except ValueError:
        pass
    out.parent.mkdir(parents=True, exist_ok=True)
    temp = out.with_name(out.name + ".tmp")
    try:
        _write_exclusive(temp, encrypted)
        _replace_with_retry(temp, out)
    finally:
        temp.unlink(missing_ok=True)
    if media:
        warnings.append(f"Ο φάκελος MP3 έχει {len(media)} αρχεία που δεν μπαίνουν στο κρυπτογραφημένο backup.")
        if media_copy == "yes":
            target_dir = out.with_suffix("").with_name(out.stem + "-media")
            target_dir.mkdir(exist_ok=False)
            for entry in media:
                destination = target_dir / entry["name"]
                shutil.copyfile(media_dir / entry["name"], destination)
                if hashlib.sha256(destination.read_bytes()).hexdigest() != entry["sha256"]:
                    raise BackupError("Αποτυχία επαλήθευσης αντιγράφου MP3.")
    packages = update_packages(sections.get("updates_manifest"))
    if packages and updates_copy == "yes":
        from director.updates import updates_dir
        source_dir, target_dir = updates_dir(registry_file.parent), updates_copy_dir(out)
        target_dir.mkdir(exist_ok=False)
        missing = []
        for entry in packages:
            source = source_dir / entry["file"]
            if not source.is_file():
                missing.append(entry["version"])
                continue
            destination = target_dir / entry["file"]
            shutil.copyfile(source, destination)
            if _file_sha256(destination) != entry["sha256"]:
                raise BackupError("Αποτυχία επαλήθευσης αντιγράφου πακέτου ενημέρωσης.")
        if missing:
            warnings.append("Λείπει το αρχείο του πακέτου " + ", ".join(missing)
                            + "· δεν αντιγράφηκε.")
    from shared.client_registry import _atomic_write
    last = registry_file.parent / LAST_BACKUP
    _atomic_write(last, canonical({"time": created, "file_name": out.name,
                                   "registry_version": manifest["registry_version"],
                                   "registry_hash": manifest["registry_hash"]}))
    return out, warnings


def _file_sha256(path: Path) -> str:
    digest_ = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest_.update(chunk)
    return digest_.hexdigest()


def _updates_diff(section: dict | None, base: Path, copy_dir: Path) -> dict:
    """Ποια πακέτα του backup λείπουν εδώ και αν υπάρχουν στον φάκελο «-updates»."""
    from director.updates import updates_dir
    folder = updates_dir(base)
    packages = update_packages(section)
    missing = [e for e in packages if not _package_present(folder / e["file"], e)]
    return {"versions": [e["version"] for e in packages],
            "current": (section["config"].get("current") or {}).get("version") if section
            else None,
            "missing": [e["version"] for e in missing],
            "copy_available": [e["version"] for e in missing
                               if _package_present(copy_dir / e["file"], e)]}


def _package_present(path: Path, entry: dict) -> bool:
    try:
        return path.stat().st_size == entry["size"]
    except OSError:
        return False


def _read_backup(path: Path, password: str | None = None) -> tuple[dict, dict | None]:
    if path.stat().st_size > MAX_FILE:
        raise BackupError("Το backup υπερβαίνει τα 16 MiB.")
    raw = path.read_bytes()
    if len(raw) < 8 or raw[:4] != MAGIC:
        raise BackupError("Μη έγκυρη μορφή αρχείου.")
    size = struct.unpack(">I", raw[4:8])[0]
    if size > MAX_HEADER or len(raw) < 8 + size + 16:
        raise BackupError("Μη έγκυρη κεφαλίδα backup.")
    try:
        header = _json(raw[8:8 + size])
        if header.get("format", 0) > FORMAT:
            raise BackupError("Το backup δημιουργήθηκε από νεότερη έκδοση. Αναβαθμίστε πρώτα τον Manager.")
        if header["format"] != FORMAT:
            raise BackupError("Μη υποστηριζόμενη μορφή backup.")
        cfg, cipher = header["kdf"], header["cipher"]
        n, rr, pp = cfg["n"], cfg["r"], cfg["p"]
        if (cfg["name"] != "scrypt" or type(n) is not int or n < 1 << 15
                or n > 1 << 20 or n & (n - 1) or rr != 8
                or type(pp) is not int or not 1 <= pp <= 4
                or cipher["name"] != "AES-256-GCM"):
            raise BackupError("Μη αποδεκτές παράμετροι κρυπτογράφησης.")
        salt, nonce = _un64(cfg["salt"]), _un64(cipher["nonce"])
        if len(salt) != 16 or len(nonce) != 12:
            raise BackupError("Μη έγκυρες παράμετροι κρυπτογράφησης.")
    except (KeyError, ValueError, TypeError) as exc:
        if isinstance(exc, BackupError):
            raise
        raise BackupError("Μη έγκυρη κεφαλίδα backup.") from exc
    if password is None:
        return header, None
    try:
        decrypted = AESGCM(_key(_password(password, strict=False), salt, n, pp)).decrypt(
            nonce, raw[8 + size:], raw[:8 + size])
    except (InvalidTag, ValueError):
        raise BackupError(ERROR_SECRET, 3) from None
    try:
        return header, _json(decrypted)
    except (ValueError, UnicodeError) as exc:
        raise BackupError("Μη έγκυρο περιεχόμενο backup.") from exc


def _summary(manifest: dict, sections: dict, warnings: list[str]) -> dict:
    registry = _json(_un64(sections["client_registry"]["files"]["clients-registry.json"]))["registry"]
    return {"created_at": manifest["created_at"],
            "source_computer": manifest["source_computer"],
            "registry_version": manifest["registry_version"],
            "clients": len(registry["clients"]),
            "approved": sum(1 for c in registry["clients"] if c.get("status") == "approved"),
            "install_code": "install_code" in sections,
            "tls_fingerprint": manifest["tls_fingerprint"],
            "sections": sorted(sections),
            "mp3": len(sections.get("media_manifest", {}).get("files", [])),
            "updates": [e["version"] for e in update_packages(sections.get("updates_manifest"))],
            "sounds": sorted(sections.get("sounds", {}).get("config", {}).get("sounds", {})),
            "logs": _logs_count(sections.get("logs")),
            "scenarios": len(sections.get("scenarios", {}).get("config", {}).get("scenarios", [])),
            "warnings": warnings}


def _logs_count(section: dict | None) -> int:
    if not section:
        return 0
    data = _un64(next(iter(section["files"].values()))).decode("utf-8")
    return sum(1 for line in data.splitlines() if line.strip())


def inspect(path: Path, password: str | None = None) -> dict:
    header, contents = _read_backup(Path(path), password)
    if contents is None:
        return {"header": header}
    manifest, sections, warnings = _validate_contents(contents)
    return {"header": header, "summary": _summary(manifest, sections, warnings)}


@contextmanager
def manager_lock(base: Path):
    """Advisory cross-process lock: lifetime covers Manager runtime or entire restore."""
    base = Path(base)
    base.mkdir(parents=True, exist_ok=True)
    path = base / "manager.lock"
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            if os.name == "nt":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                if os.fstat(fd).st_size == 0:
                    os.write(fd, b"0")
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise BackupLocked() from exc
        yield
    finally:
        if os.name == "nt":
            try:
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        os.close(fd)


def ensure_no_interrupted_restore(base: Path) -> None:
    if (Path(base) / "restore-journal.json").exists():
        raise BackupError("Η επαναφορά διακόπηκε. Τρέξτε python -m director.backup rollback.")


def _media_diff(section: dict | None, media_dir: Path) -> dict[str, list[str]]:
    if not section:
        return {"missing": [], "different": [], "extra": []}
    expected = {e["name"]: e for e in section["files"]}
    actual = {p.name: p for p in media_dir.glob("*.mp3")} if media_dir.is_dir() else {}
    missing, different = [], []
    for name, entry in expected.items():
        if name not in actual:
            missing.append(name)
        elif hashlib.sha256(actual[name].read_bytes()).hexdigest() != entry["sha256"]:
            different.append(name)
    return {"missing": missing, "different": different,
            "extra": sorted(set(actual) - set(expected))}


def _journal_path(base: Path) -> Path:
    return base / "restore-journal.json"


PRE_RESTORE_NOTICE = ("Ο φάκελος {path} περιέχει τα προηγούμενα αρχεία, μαζί με το προηγούμενο "
                      "ιδιωτικό κλειδί. Σβήστε τον αφού βεβαιωθείτε ότι όλα λειτουργούν.")


def _remove_orphans(base: Path) -> None:
    """Σβήνει staging που δεν ανήκει σε journal (διακοπή πριν από την πρώτη μετακίνηση).

    Καλείται μόνο με το κλείδωμα του Manager και χωρίς journal, άρα κανένα restore
    δεν τα χρησιμοποιεί. Το staging μπορεί να περιέχει ακρυπτογράφητο κλειδί.
    """
    for orphan in base.glob(".restore-staging-*"):
        shutil.rmtree(orphan, ignore_errors=True)
    for orphan in base.glob("pre-restore-*"):
        _remove_empty_tree(orphan)
    (base / "restore-journal.json.tmp").unlink(missing_ok=True)


def _remove_empty_tree(path: Path) -> None:
    """Σβήνει τον φάκελο μόνο αν δεν περιέχει κανένα αρχείο."""
    if path.is_dir() and not any(p.is_file() for p in path.rglob("*")):
        shutil.rmtree(path, ignore_errors=True)


def rollback(base: Path) -> bool:
    """Επαναφέρει την κατάσταση πριν από διακοπτόμενο restore. Ασφαλές σε επανάληψη."""
    base = Path(base)
    path = _journal_path(base)
    if not path.exists():
        _remove_orphans(base)
        return False
    try:
        journal = _json(path.read_bytes())
        moves = journal["moves"]
    except (ValueError, KeyError, TypeError):
        # Το journal γράφεται ατομικά πριν από την πρώτη μετακίνηση· άκυρο journal
        # σημαίνει ότι δεν έγινε καμία μετακίνηση. Μένει μόνο ο καθαρισμός.
        path.unlink()
        _remove_orphans(base)
        return True
    for item in reversed(moves):
        target = Path(item["target"])
        previous = Path(item["previous"])
        if item["had_previous"]:
            if previous.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                _replace_with_retry(previous, target)
        elif target.exists():
            target.unlink()
    path.unlink()
    if journal.get("staging"):
        shutil.rmtree(journal["staging"], ignore_errors=True)
    _remove_orphans(base)
    return True


def restore(path: Path, password: str, *, registry_file: Path, tls_cert: Path,
            tls_key: Path, media_dir: Path, replace_identity: bool = False,
            accept_older: bool = False, restore_media: bool = False,
            restore_updates: bool = False, update_trusted_keys=None,
            fail_after: int | None = None) -> dict:
    base = registry_file.parent
    with manager_lock(base):
        ensure_no_interrupted_restore(base)
        _remove_orphans(base)
        _, data = _read_backup(Path(path), password)
        manifest, sections, warnings = _validate_contents(data)
        locations = _paths(registry_file, tls_cert, tls_key)
        identity, relation, _local = compare_with_local(manifest, sections,
                                                        registry_file=registry_file,
                                                        tls_cert=tls_cert)
        if identity == "different" and not replace_identity:
            raise BackupError(
                "Αυτός ο υπολογιστής έχει άλλη ταυτότητα Manager. Χρειάζεται --replace-identity.", 5)
        if relation in ("older", "conflict") and not accept_older:
            raise BackupError("Παλαιότερο ή ασύμβατο μητρώο· χρειάζεται --accept-older.", 5)
        suffix = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8]
        staging = base / (".restore-staging-" + suffix)
        previous_dir = base / ("pre-restore-" + suffix)
        staging.mkdir(parents=True, exist_ok=False)
        previous_dir.mkdir(parents=True, exist_ok=False)
        moves = []
        operations = 0

        def step() -> None:
            # Μόνο για tests/scripts: τεχνητή διακοπή (σαν kill) μετά από N μετακινήσεις.
            nonlocal operations
            operations += 1
            if fail_after is not None and operations >= fail_after:
                raise KeyboardInterrupt("Injected restore interruption")

        try:
            for name, sec in sections.items():
                if name not in locations:
                    continue
                files = [(filename, locations[name][filename], _un64(encoded))
                         for filename, encoded in sec["files"].items()]
                if name == "tls_identity":
                    # 4.2C2: το κλειδί ξανακλειδώνεται για ΑΥΤΟΝ τον υπολογιστή/χρήστη
                    # (νέος κωδικός, DPAPI στα Windows)· ξεκλείδωτο δεν γράφεται ούτε στο staging.
                    plain = dict((f, c) for f, _, c in files)["key.pem"]
                    encrypted, stored = protect_key(plain)
                    files = [(f, t, encrypted if f == "key.pem" else c) for f, t, c in files]
                    files.append(("key.pem" + PASS_SUFFIX, key_password_path(tls_key), stored))
                for filename, target, content in files:
                    stage = staging / name / filename
                    _write_exclusive(stage, content)
                    prior = previous_dir / name / filename
                    moves.append({"target": str(target.resolve()), "stage": str(stage.resolve()),
                                  "previous": str(prior.resolve()),
                                  "had_previous": target.exists()})
            # Missing optional sections reset to defaults by removing their old files.
            for name in FILES:
                if name not in sections:
                    for filename, target in locations[name].items():
                        moves.append({"target": str(target.resolve()), "stage": None,
                                      "previous": str((previous_dir / name / filename).resolve()),
                                      "had_previous": target.exists()})
            # 5B3: η ρύθμιση ενημερώσεων γράφεται από την ενότητα· παλιό backup χωρίς
            # ενότητα = προεπιλογή (καμία εισαγωγή). Τα .sicu μένουν· σβήνονται στην επόμενη
            # εισαγωγή όσα δεν είναι τρέχον/προηγούμενο. Η κατάσταση ανά Client δεν μεταφέρεται.
            from director.updates import CONFIG_FILE, default_config, updates_dir
            updates_target = updates_dir(base) / CONFIG_FILE
            updates_stage = staging / "updates" / CONFIG_FILE
            config = default_config()
            if sections.get("updates_manifest"):
                config.update(sections["updates_manifest"]["config"])
            if sections.get("updates_manifest") or updates_target.exists():
                _write_exclusive(updates_stage, canonical(config))
                moves.append({"target": str(updates_target.resolve()),
                              "stage": str(updates_stage.resolve()),
                              "previous": str((previous_dir / "updates" / CONFIG_FILE).resolve()),
                              "had_previous": updates_target.exists()})
            # Α1: ήχοι ανακοινώσεων. Backup χωρίς ενότητα = προκαθορισμένοι (το sounds.json
            # φεύγει)· τα αρχεία που δεν αναφέρονται πια σβήνονται στην επόμενη εκκίνηση.
            from director.sounds import CONFIG_FILE as SOUNDS_CONFIG, sounds_dir
            sounds_target = sounds_dir(base)
            sound_files = {}
            if sections.get("sounds"):
                sound_files = {name: _un64(encoded)
                               for name, encoded in sections["sounds"]["files"].items()}
                sound_files[SOUNDS_CONFIG] = canonical(sections["sounds"]["config"])
            elif (sounds_target / SOUNDS_CONFIG).exists():
                sound_files[SOUNDS_CONFIG] = None
            for filename, content in sorted(sound_files.items()):
                target = sounds_target / filename
                stage = None
                if content is not None:
                    stage = staging / "sounds" / filename
                    _write_exclusive(stage, content)
                moves.append({"target": str(target.resolve()),
                              "stage": None if stage is None else str(stage.resolve()),
                              "previous": str((previous_dir / "sounds" / filename).resolve()),
                              "had_previous": target.exists()})
            # Α4: Καταγραφές. Backup χωρίς ενότητα = καμία καταγραφή (το αρχείο φεύγει).
            from director.announcement_log import FILE as LOG_FILE, log_path
            log_target = log_path(base)
            log_stage = None
            if sections.get("logs"):
                log_stage = staging / "logs" / LOG_FILE
                _write_exclusive(log_stage, _un64(sections["logs"]["files"][LOG_FILE]))
            if log_stage is not None or log_target.exists():
                moves.append({"target": str(log_target.resolve()),
                              "stage": None if log_stage is None else str(log_stage.resolve()),
                              "previous": str((previous_dir / "logs" / LOG_FILE).resolve()),
                              "had_previous": log_target.exists()})
            # Σενάρια: scenarios.json + αρχεία. Backup χωρίς ενότητα = κενή βιβλιοθήκη (το
            # scenarios.json φεύγει· τα αρχεία που δεν αναφέρονται σβήνονται στην επόμενη αλλαγή).
            from director.scenarios import CONFIG_FILE as SCEN_CONFIG, FILES_DIR as SCEN_FILES, \
                scenarios_dir
            scen_target = scenarios_dir(base)
            scen_files = {}
            if sections.get("scenarios"):
                scen_files = {f"{SCEN_FILES}/{name}": _un64(encoded)
                              for name, encoded in sections["scenarios"]["files"].items()}
                scen_files[SCEN_CONFIG] = json.dumps(
                    sections["scenarios"]["config"], ensure_ascii=False, indent=2,
                    sort_keys=True).encode("utf-8")
            elif (scen_target / SCEN_CONFIG).exists():
                scen_files[SCEN_CONFIG] = None
            for relative, content in sorted(scen_files.items()):
                target = scen_target / relative
                if content is not None and target.is_file() and relative != SCEN_CONFIG:
                    continue        # ίδιο όνομα = ίδιο SHA-256: υπάρχει ήδη
                stage = None
                if content is not None:
                    stage = staging / "scenarios" / relative
                    _write_exclusive(stage, content)
                moves.append({"target": str(target.resolve()),
                              "stage": None if stage is None else str(stage.resolve()),
                              "previous": str((previous_dir / "scenarios" / relative).resolve()),
                              "had_previous": target.exists()})
            # Δ: κωδικός εγκατάστασης, κρυπτογραφημένος για ΑΥΤΟΝ τον υπολογιστή (DPAPI).
            # Παλιό backup χωρίς ενότητα: το αρχείο φεύγει και ο Manager φτιάχνει νέο κωδικό.
            from shared.install_code import file_bytes, state_data, store_path as install_code_path
            code_target = install_code_path(registry_file)
            code_stage = None
            if sections.get("install_code"):
                code_stage = staging / "install_code" / code_target.name
                _write_exclusive(code_stage, file_bytes(state_data(sections["install_code"]["state"])))
            if code_stage is not None or code_target.exists():
                moves.append({"target": str(code_target.resolve()),
                              "stage": None if code_stage is None else str(code_stage.resolve()),
                              "previous": str((previous_dir / "install_code" / code_target.name).resolve()),
                              "had_previous": code_target.exists()})
            # 4.2D1: τοπικός ρόλος ΔΕΝ μεταφέρεται στο backup. Με κάθε restore,
            # ο νέος υπολογιστής γίνεται Εφεδρικός χωρίς εξυπηρέτηση.
            # Συμμετέχει στο ίδιο journal, ώστε το rollback να επαναφέρει την
            # προηγούμενη κατάσταση ή την απουσία manager-state.json.
            from director.manager_state import ManagerState, STATE_FILE, save as save_manager_state
            state_target = base / STATE_FILE
            state_stage = staging / "manager_state" / STATE_FILE
            save_manager_state(state_stage, ManagerState(
                role="backup", serving=False, notice="restored_as_backup"))
            moves.append({
                "target": str(state_target.resolve()),
                "stage": str(state_stage.resolve()),
                "previous": str((previous_dir / "manager_state" / STATE_FILE).resolve()),
                "had_previous": state_target.exists(),
            })
            journal = {"staging": str(staging.resolve()), "moves": moves}
            # Ατομικά: είτε υπάρχει πλήρες journal είτε κανένα (πριν από κάθε μετακίνηση).
            journal_tmp = base / "restore-journal.json.tmp"
            _write_exclusive(journal_tmp, canonical(journal))
            _replace_with_retry(journal_tmp, _journal_path(base))
        except BaseException:
            # Καμία μετακίνηση δεν έγινε: σβήνουμε το staging (περιέχει το κλειδί).
            shutil.rmtree(staging, ignore_errors=True)
            _remove_empty_tree(previous_dir)
            (base / "restore-journal.json.tmp").unlink(missing_ok=True)
            raise
        try:
            for item in moves:
                target, prior = Path(item["target"]), Path(item["previous"])
                if item["had_previous"]:
                    prior.parent.mkdir(parents=True, exist_ok=True)
                    _replace_with_retry(target, prior)
                    step()
                if item["stage"] is not None:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    _replace_with_retry(Path(item["stage"]), target)
                    step()
        except Exception:
            # Κανονικό σφάλμα: αυτόματη επιστροφή. Σε kill/διακοπή (BaseException)
            # το journal μένει και ο Manager αρνείται να ξεκινήσει μέχρι το rollback.
            rollback(base)
            raise
        _journal_path(base).unlink()
        shutil.rmtree(staging, ignore_errors=True)
        _remove_empty_tree(previous_dir)
        if previous_dir.exists():
            warnings.append(PRE_RESTORE_NOTICE.format(path=previous_dir))
        copied = []
        if restore_media and sections.get("media_manifest"):
            source = Path(path).with_name(Path(path).stem + "-media")
            for entry in sections["media_manifest"]["files"]:
                name = entry["name"]
                if Path(name).name != name:
                    continue
                target = media_dir / name
                original = source / name
                if not target.exists() and original.is_file() and (
                        hashlib.sha256(original.read_bytes()).hexdigest() == entry["sha256"]):
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(original, target)
                    copied.append(name)
        imported = []
        if restore_updates:
            imported = _import_update_copies(sections.get("updates_manifest"), base,
                                             updates_copy_dir(path), update_trusted_keys)
        updates = _updates_diff(sections.get("updates_manifest"), base, updates_copy_dir(path))
        updates["imported"] = imported
        # Η αναφορά MP3 βγαίνει ΜΕΤΑ το --restore-media, ώστε να δείχνει την τελική κατάσταση.
        diff = _media_diff(sections.get("media_manifest"), media_dir)
        diff["copied"] = copied
        from shared.client_registry import _atomic_write
        # Για την καρτέλα «Συντήρηση»: πότε και από ποιο αρχείο έγινε η τελευταία επαναφορά.
        _atomic_write(base / LAST_RESTORE, canonical({
            "time": _now(), "file_name": Path(path).name,
            "registry_version": manifest["registry_version"],
            "previous": previous_dir.name if previous_dir.exists() else None}))
        return {"registry_version": manifest["registry_version"],
                "tls_fingerprint": manifest["tls_fingerprint"],
                "previous": str(previous_dir) if previous_dir.exists() else None,
                "media": diff, "updates": updates, "warnings": warnings}


def _import_update_copies(section: dict | None, base: Path, source_dir: Path,
                          trusted_keys) -> list[str]:
    """Αντιγράφει από το «-updates» όσα πακέτα λείπουν, μόνο αν το SHA-256 ταιριάζει με το
    backup ΚΑΙ η υπογραφή είναι έγκυρη. Ό,τι δεν περνά απλώς δεν αντιγράφεται."""
    from director.updates import updates_dir
    from shared.package import PackageError, verify_package
    folder = updates_dir(base)
    imported = []
    for entry in update_packages(section):
        target, original = folder / entry["file"], source_dir / entry["file"]
        if _package_present(target, entry) or not original.is_file():
            continue
        folder.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".part")
        shutil.copyfile(original, partial)
        try:
            if _file_sha256(partial) != entry["sha256"]:
                raise PackageError("SHA-256")
            verify_package(partial, trusted_keys=trusted_keys, updater_version=10**6)
        except PackageError:
            partial.unlink(missing_ok=True)
            continue
        _replace_with_retry(partial, target)
        imported.append(entry["version"])
    return imported


def compare_with_local(manifest: dict, sections: dict, *, registry_file: Path,
                       tls_cert: Path) -> tuple[str, str, int | None]:
    """Σύγκριση backup με ό,τι υπάρχει ήδη σε αυτόν τον υπολογιστή (4.2C §6.2 βήμα 4).

    Επιστρέφει (ταυτότητα, μητρώο, τοπική έκδοση μητρώου):
    ταυτότητα ``none`` (κενός υπολογιστής), ``same`` ή ``different``·
    μητρώο ``none``, ``same``, ``newer`` (το backup είναι νεότερο), ``older`` ή ``conflict``.
    """
    identity, relation, local_version = "none", "none", None
    if tls_cert.exists():
        existing_fp = x509.load_pem_x509_certificate(tls_cert.read_bytes()).fingerprint(
            hashes.SHA256()).hex(":").upper()
        identity = "same" if existing_fp == manifest["tls_fingerprint"] else "different"
    # A deliberate identity replacement is not a registry-history merge:
    # two different installations cannot share ancestry.
    if registry_file.exists() and identity == "same":
        current = verify_document(_json(registry_file.read_bytes()), tls_cert.read_bytes())
        local_version = current["registry_version"]
        from_backup = _json(_un64(
            sections["client_registry"]["files"]["clients-registry.json"]))["registry"]
        relation = registry_relation(current, from_backup)
    return identity, relation, local_version


def preview(path: Path, password: str, *, registry_file: Path, tls_cert: Path,
            media_dir: Path) -> dict:
    """Ό,τι δείχνει ο διάλογος επαναφοράς πριν από την επιβεβαίωση. Δεν γράφει τίποτα.

    Ίδιοι έλεγχοι με το ``restore`` (αποκρυπτογράφηση, ακεραιότητα, υπογραφή μητρώου),
    χωρίς κλείδωμα: τρέχει και με ενεργό Manager. Ποτέ κλειδιά ή πιστοποιητικά.
    """
    path = Path(path)
    _, data = _read_backup(path, password)
    manifest, sections, warnings = _validate_contents(data)
    summary = _summary(manifest, sections, warnings)
    identity, relation, local_version = compare_with_local(
        manifest, sections, registry_file=registry_file, tls_cert=tls_cert)
    media = _media_diff(sections.get("media_manifest"), media_dir)
    copy_dir = path.with_name(path.stem + "-media")
    return {**summary, "identity": identity, "relation": relation,
            "local_registry_version": local_version, "media": media,
            "media_copy_available": copy_dir.is_dir() and bool(media["missing"]),
            "updates_info": _updates_diff(sections.get("updates_manifest"),
                                          registry_file.parent, updates_copy_dir(path))}


def _passphrase(command: str, env: str | None) -> str:
    if env:
        if env not in os.environ:
            raise BackupError("Δεν βρέθηκε η μεταβλητή κωδικού.")
        return os.environ[env]
    first = getpass.getpass("Κωδικός backup: ")
    if command == "create":
        repeat = getpass.getpass("Επανάληψη κωδικού: ")
        if unicodedata.normalize("NFC", first) != unicodedata.normalize("NFC", repeat):
            raise BackupError("Οι κωδικοί δεν ταιριάζουν.")
    return first


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="School Intercom — κρυπτογραφημένο backup Manager")
    parser.add_argument("--registry-file", type=Path,
                        default=Path.home() / ".school-intercom" / "clients-registry.json")
    parser.add_argument("--tls-cert", type=Path,
                        default=Path.home() / ".school-intercom" / "tls" / "director-tls.crt")
    parser.add_argument("--tls-key", type=Path,
                        default=Path.home() / ".school-intercom" / "tls" / "director-tls.key")
    parser.add_argument("--media-dir", type=Path, default=None)
    parser.add_argument("--passphrase-env", help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)
    cr = sub.add_parser("create")
    cr.add_argument("--out", type=Path, required=True)
    cr.add_argument("--media-copy", choices=("ask", "yes", "no"), default="ask")
    cr.add_argument("--updates-copy", choices=("ask", "yes", "no"), default="ask")
    ins = sub.add_parser("inspect")
    ins.add_argument("file", type=Path)
    ins.add_argument("--decrypt", action="store_true", help="Σύνοψη manifest με κωδικό")
    res = sub.add_parser("restore")
    res.add_argument("file", type=Path)
    res.add_argument("--replace-identity", action="store_true")
    res.add_argument("--accept-older", action="store_true")
    res.add_argument("--restore-media", action="store_true")
    res.add_argument("--restore-updates", action="store_true")
    res.add_argument("--update-trusted-key", action="append", default=None,
                     help=argparse.SUPPRESS)
    rb = sub.add_parser("rollback")
    # Support common options before OR after the subcommand.
    for command_parser in (cr, ins, res, rb):
        command_parser.add_argument("--registry-file", type=Path, default=argparse.SUPPRESS)
        command_parser.add_argument("--tls-cert", type=Path, default=argparse.SUPPRESS)
        command_parser.add_argument("--tls-key", type=Path, default=argparse.SUPPRESS)
        command_parser.add_argument("--media-dir", type=Path, default=argparse.SUPPRESS)
        command_parser.add_argument("--passphrase-env", default=argparse.SUPPRESS,
                                    help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    media = args.media_dir or args.registry_file.parent / "media"
    try:
        if args.command == "create":
            choice = args.media_copy
            if choice == "ask" and _media_entries(media):
                answer = input("Να γίνει και αντίγραφο του φακέλου MP3 δίπλα στο backup; [Ν/ο] ")
                choice = "no" if answer.strip().casefold() in ("ο", "o", "όχι", "no", "n") else "yes"
            updates_choice = args.updates_copy
            if updates_choice == "ask":
                updates_choice = "no"
                try:
                    config = _updates_config(args.registry_file.parent)
                except ValueError:
                    config = None
                if config and (config["current"] or config["previous"]):
                    answer = input("Να γίνει και αντίγραφο των πακέτων ενημέρωσης δίπλα στο "
                                   "backup; [Ν/ο] ")
                    updates_choice = ("no" if answer.strip().casefold()
                                      in ("ο", "o", "όχι", "no", "n") else "yes")
            result, notices = create(args.out, _passphrase("create", args.passphrase_env),
                                     registry_file=args.registry_file,
                                     tls_cert=args.tls_cert, tls_key=args.tls_key,
                                     media_dir=media, media_copy=choice,
                                     updates_copy=updates_choice)
            print("Backup:", result)
            for notice in notices:
                print(notice)
            print("Χωρίς τον κωδικό το backup δεν ανοίγει. Φυλάξτε τον χωριστά από το αρχείο.")
        elif args.command == "inspect":
            result = inspect(args.file, _passphrase("inspect", args.passphrase_env)
                             if args.decrypt else None)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == "restore":
            result = restore(args.file, _passphrase("restore", args.passphrase_env),
                             registry_file=args.registry_file, tls_cert=args.tls_cert,
                             tls_key=args.tls_key, media_dir=media,
                             replace_identity=args.replace_identity,
                             accept_older=args.accept_older, restore_media=args.restore_media,
                             restore_updates=args.restore_updates,
                             update_trusted_keys=args.update_trusted_key,
                             fail_after=int(os.environ["SCH_BACKUP_TEST_FAIL_AFTER"])
                             if "SCH_BACKUP_TEST_FAIL_AFTER" in os.environ else None)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            with manager_lock(args.registry_file.parent):
                print("Rollback:", "ολοκληρώθηκε" if rollback(args.registry_file.parent)
                      else "δεν υπάρχει εκκρεμής επαναφορά")
    except BackupError as exc:
        print(str(exc), file=sys.stderr)
        return exc.status
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        print("Αποτυχία backup/restore: " + str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        # Ctrl+C ή η τεχνητή διακοπή των scripts δοκιμής: καθαρό μήνυμα, όχι traceback.
        reason = ("Τεχνητή διακοπή δοκιμής (αναμενόμενη)"
                  if "SCH_BACKUP_TEST_FAIL_AFTER" in os.environ else "Διακοπή από τον χρήστη")
        if args.command == "restore":
            print(f"{reason}: η επαναφορά έμεινε μισή. Τρέξτε python -m director.backup "
                  "rollback πριν ξεκινήσει ο Manager.", file=sys.stderr)
        else:
            print(reason + ".", file=sys.stderr)
        return INTERRUPTED
    return 0


if __name__ == "__main__":
    sys.exit(main())
