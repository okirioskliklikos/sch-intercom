"""Ήχοι ανακοινώσεων στον Manager (Ζωντανή ανακοίνωση Α1).

Φάκελος ``<δεδομένα Manager>/sounds/``:
    sounds.json               ποιος ρόλος έχει δικό μας ήχο (λείπει ρόλος = προκαθορισμένος)
                              και η ένταση ανακοινώσεων στους Clients («volume», 40–100%,
                              λείπει = 95%, shared.announcement_volume)
    <ρόλος>-<sha16>.mp3       τα δικά μας MP3, ελεγμένα κατά την «Αλλαγή…»

Ο Manager που εξυπηρετεί (Κύριος) στέλνει στη σύνδεση ήχου κάθε Client τη λίστα ήχων
(MESSAGE_SOUNDS) και ο Client κατεβάζει ό,τι του λείπει ολόκληρο στη θύρα 50560 (mTLS),
με έλεγχο SHA-256. Ο Client αναφέρει τι έχει· από αυτό βγαίνει η ένδειξη ανά ενεργή αίθουσα
(μετράνε μόνο οι συνδεδεμένοι υπολογιστές· αίθουσα «έχει» τον ήχο όταν τον έχουν όλοι οι
συνδεδεμένοι της).

Η ένταση ανακοινώσεων πηγαίνει με τον ίδιο τρόπο σε κάθε σύνδεση (MESSAGE_ANNOUNCEMENT_VOLUME).

Γραμμή εντολών: ``python -m director.sounds status | set <ρόλος> <αρχείο.mp3> | default <ρόλος>
| volume [40–100]``.
"""
from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import dataclass
import json
import os
from pathlib import Path
import random
import shutil
import sys
import threading
import time

from shared import announcement_volume as av
from shared.audio import encode_announcement_volume, encode_sounds
from shared.default_sounds import (DEFAULT_LABELS, MAX_BYTES, MAX_SECONDS, ROLE_TITLES, ROLES,
                                   default_entry, default_path, duration_text, is_hash,
                                   sha256_file)
from shared.update_protocol import (SOUND_CHUNK_BYTES, UpdateProtocolError, parse_get_sound,
                                    parse_sounds_have, read_message, send_message)

FOLDER = "sounds"
CONFIG_FILE = "sounds.json"
#: Ταυτόχρονες λήψεις ήχων· οι υπόλοιποι Clients ξαναδοκιμάζουν σε λίγα δευτερόλεπτα.
MAX_TRANSFERS = 10
#: Συνδεδεμένος Client που δεν ανέφερε ότι έχει τους τρέχοντες ήχους παίρνει ξανά τη λίστα.
REPUSH_SECONDS = 60.0
MIN_SECONDS = 0.2
ENTRY_KEYS = {"file", "name", "sha256", "size", "duration", "imported_at"}


class SoundError(Exception):
    """Το αρχείο δεν έγινε δεκτό (μήνυμα για τον χρήστη)."""


def sounds_dir(data_dir: Path) -> Path:
    return Path(data_dir) / FOLDER


def mp3_seconds(path: Path) -> float:
    """Διάρκεια αποκωδικοποιώντας όλο το αρχείο (πιάνει και κομμένα/άκυρα MP3).

    Το αρχείο διαβάζεται από την Python και αποκωδικοποιείται από τη μνήμη: στα Windows το
    miniaudio δεν ανοίγει διαδρομές με ελληνικούς χαρακτήρες (π.χ. «λήξη.mp3»).
    """
    import miniaudio
    try:
        decoded = miniaudio.mp3_read_s16(Path(path).read_bytes())
    except (miniaudio.DecodeError, OSError, ValueError) as exc:
        raise SoundError(f"«{Path(path).name}» δεν διαβάζεται ως MP3.") from exc
    frames = len(decoded.samples) // max(1, decoded.nchannels)
    return frames / decoded.sample_rate if decoded.sample_rate else 0.0


def check_mp3(path: Path, role: str) -> float:
    """Έλεγχος πριν γίνει δεκτό ένα δικό μας αρχείο· επιστρέφει τη διάρκεια."""
    path = Path(path)
    name = path.name
    if path.suffix.lower() != ".mp3":
        raise SoundError(f"«{name}» δεν είναι MP3. Επιτρέπονται μόνο αρχεία .mp3.")
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise SoundError(f"«{name}» δεν ανοίγει: {exc.strerror or exc}") from exc
    if size > MAX_BYTES:
        mb = f"{size / (1024 * 1024):.1f}".replace(".", ",")
        raise SoundError(f"«{name}» είναι {mb} MB (όριο {MAX_BYTES // (1024 * 1024)} MB).")
    seconds = mp3_seconds(path)
    if seconds < MIN_SECONDS:
        raise SoundError(f"«{name}» δεν έχει ήχο.")
    limit = MAX_SECONDS[role]
    if seconds > limit + 0.05:
        raise SoundError(f"«{name}» διαρκεί {duration_text(seconds)} "
                         f"(όριο {duration_text(limit)}).")
    return seconds


@dataclass(frozen=True)
class SoundInfo:
    """Ένας ρόλος όπως φαίνεται στην καρτέλα «Ήχοι»."""
    role: str
    title: str
    path: Path
    sha256: str
    size: int
    duration: float
    name: str            # όνομα δικού μας αρχείου ή ετικέτα προκαθορισμένου (Ντιν-ντον)
    default: bool
    error: str | None = None   # π.χ. λείπει το δικό μας αρχείο → παίζει ο προκαθορισμένος


def _atomic_json(path: Path, data: dict) -> None:
    from director.updates import _atomic_json as write
    write(path, data)


class SoundStore:
    """sounds.json και τα δικά μας MP3. Ασφαλές για νήματα· ξαναδιαβάζει όταν αλλάξει το
    αρχείο (π.χ. από τη γραμμή εντολών όσο τρέχει ο Manager)."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self._lock = threading.RLock()
        self._config: dict = {"version": 1, "sounds": {}}
        self._stamp = None
        self._durations: dict[str, float] = {}

    @property
    def config_file(self) -> Path:
        return self.folder / CONFIG_FILE

    def _file_stamp(self):
        try:
            info = self.config_file.stat()
        except FileNotFoundError:
            return None
        return (info.st_mtime_ns, info.st_size)

    def config(self) -> dict:
        with self._lock:
            stamp = self._file_stamp()
            if stamp != self._stamp:
                config = {"version": 1, "sounds": {}}
                if stamp is not None:
                    try:
                        loaded = json.loads(self.config_file.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        loaded, stamp = None, None   # μισογραμμένο: ξανά στην επόμενη κλήση
                    if isinstance(loaded, dict) and isinstance(loaded.get("sounds"), dict):
                        config["sounds"] = {role: entry for role, entry
                                            in loaded["sounds"].items()
                                            if role in ROLES and valid_entry(entry)}
                    if isinstance(loaded, dict) and av.valid(loaded.get("volume")):
                        config["volume"] = loaded["volume"]
                self._config, self._stamp = config, stamp
            return json.loads(json.dumps(self._config))

    def _save(self, config: dict) -> None:
        _atomic_json(self.config_file, config)
        self._config, self._stamp = config, self._file_stamp()

    # -- ανάγνωση ---------------------------------------------------------------------
    def info(self, role: str) -> SoundInfo:
        entry = self.config()["sounds"].get(role)
        error = None
        if entry is not None:
            path = self.folder / entry["file"]
            try:
                if path.stat().st_size == entry["size"]:
                    return SoundInfo(role, ROLE_TITLES[role], path, entry["sha256"],
                                     entry["size"], entry["duration"], entry["name"], False)
            except OSError:
                pass
            error = f"Λείπει το «{entry['name']}»· παίζει ο προκαθορισμένος."
        default = default_entry(role)
        path = default_path(role)
        if role not in self._durations:
            try:
                self._durations[role] = mp3_seconds(path)
            except (SoundError, ImportError):
                self._durations[role] = 0.0
        return SoundInfo(role, ROLE_TITLES[role], path, default["sha256"], default["size"],
                         self._durations[role], DEFAULT_LABELS[role], True, error)

    def all(self) -> list[SoundInfo]:
        return [self.info(role) for role in ROLES]

    def manifest(self) -> dict:
        """Η λίστα που στέλνεται στους Clients."""
        return {item.role: {"sha256": item.sha256, "size": item.size} for item in self.all()}

    def path_for_hash(self, digest: str) -> Path | None:
        """Αρχείο που διανέμεται (μόνο όσα είναι στην τρέχουσα λίστα)."""
        for item in self.all():
            if item.sha256 == digest:
                return item.path
        return None

    def volume(self) -> int:
        """Ένταση ανακοινώσεων στους Clients (%)."""
        return self.config().get("volume", av.DEFAULT)

    # -- αλλαγές ----------------------------------------------------------------------
    def set_volume(self, value: int) -> int:
        value = av.check(value)
        with self._lock:
            config = self.config()
            if config.get("volume", av.DEFAULT) != value:
                if value == av.DEFAULT:
                    config.pop("volume", None)
                else:
                    config["volume"] = value
                self._save(config)
        return value

    def set_custom(self, role: str, source: Path) -> SoundInfo:
        if role not in ROLES:
            raise SoundError(f"Άγνωστος ήχος: {role}")
        source = Path(source)
        seconds = check_mp3(source, role)
        with self._lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            partial = self.folder / f".{role}-{os.getpid()}.part"
            try:
                shutil.copyfile(source, partial)
                digest = sha256_file(partial)
                size = partial.stat().st_size
                if size > MAX_BYTES:
                    raise SoundError(f"«{source.name}» άλλαξε κατά την αντιγραφή.")
                target = self.folder / f"{role}-{digest[:16]}.mp3"
                os.replace(partial, target)
            finally:
                partial.unlink(missing_ok=True)
            config = self.config()
            config["sounds"][role] = {"file": target.name, "name": source.name[:120],
                                      "sha256": digest, "size": size,
                                      "duration": round(seconds, 2),
                                      "imported_at": int(time.time())}
            self._save(config)
            self.remove_unused()
        return self.info(role)

    def set_default(self, role: str) -> SoundInfo:
        if role not in ROLES:
            raise SoundError(f"Άγνωστος ήχος: {role}")
        with self._lock:
            config = self.config()
            if config["sounds"].pop(role, None) is not None:
                self._save(config)
            self.remove_unused()
        return self.info(role)

    def remove_unused(self) -> None:
        """Σβήνει MP3 που δεν αναφέρει το sounds.json (στα Windows όσα διαβάζονται ακόμη
        μένουν· σβήνονται στην επόμενη αλλαγή)."""
        with self._lock:
            keep = {entry["file"] for entry in self.config()["sounds"].values()}
            if not self.folder.is_dir():
                return
            for path in self.folder.glob("*.mp3"):
                if path.name not in keep:
                    try:
                        path.unlink()
                    except OSError:
                        pass


def valid_entry(entry) -> bool:
    return (isinstance(entry, dict) and ENTRY_KEYS <= set(entry)
            and isinstance(entry["file"], str) and Path(entry["file"]).name == entry["file"]
            and entry["file"].endswith(".mp3") and not entry["file"].startswith(".")
            and isinstance(entry["name"], str) and is_hash(entry["sha256"])
            and type(entry["size"]) is int and 0 < entry["size"] <= MAX_BYTES
            and isinstance(entry["duration"], (int, float)))


@dataclass(frozen=True)
class RoomCoverage:
    """Πόσες ενεργές αίθουσες έχουν τον ήχο ενός ρόλου."""
    ok: int
    total: int
    missing: tuple[str, ...] = ()


class SoundDistributor:
    """Διανομή στους Clients και ό,τι ανέφεραν ότι έχουν (μόνο στη μνήμη: μετά από
    επανεκκίνηση του Manager οι Clients ξανασυνδέονται και ξαναναφέρουν)."""

    def __init__(self, store: SoundStore, *, log: Callable[[str], None] = lambda s: None,
                 max_transfers: int = MAX_TRANSFERS, repush_seconds: float = REPUSH_SECONDS,
                 clock: Callable[[], float] = time.monotonic):
        self.store = store
        self.log = log
        self.repush_seconds = repush_seconds
        self.clock = clock
        self._lock = threading.Lock()
        self._have: dict[str, frozenset[str]] = {}
        self._pushed: dict[str, float] = {}
        self._manifest: dict | None = None
        self._volume: int | None = None
        self._broadcaster = None
        self._transfers = threading.BoundedSemaphore(max_transfers)
        self.transfers = 0

    # -- λίστα ήχων στη σύνδεση ήχου --------------------------------------------------------
    def attach(self, broadcaster) -> None:
        """Ο Manager αρχίζει να εξυπηρετεί: η λίστα πηγαίνει σε κάθε σύνδεση (και στις νέες)."""
        with self._lock:
            self._broadcaster = broadcaster
            self._manifest = None
            self._volume = None
        self.poll()

    @property
    def attached(self) -> bool:
        """Διανέμει τώρα (ο Κύριος εξυπηρετεί και η θύρα 50560 είναι ανοιχτή)."""
        return self._broadcaster is not None

    def detach(self) -> None:
        """Η θύρα 50560 έκλεισε: οι νέες συνδέσεις δεν παίρνουν λίστα ήχων."""
        with self._lock:
            broadcaster, self._broadcaster = self._broadcaster, None
        if broadcaster is not None:
            broadcaster.clear_sounds()
            broadcaster.clear_volume()

    def poll(self) -> None:
        """Από το νήμα παρακολούθησης της θύρας 50560 (ανά 2 s)."""
        broadcaster = self._broadcaster
        if broadcaster is None:
            return
        manifest = self.store.manifest()
        volume = self.store.volume()
        with self._lock:
            volume_changed = volume != self._volume
            volume_first = self._volume is None
            self._volume = volume
        if volume_changed:
            broadcaster.set_volume(encode_announcement_volume(volume))
            if not volume_first:
                self.log(f"[Ήχοι] Ένταση ανακοινώσεων {volume}%: στέλνεται στους Clients.")
        now = self.clock()
        with self._lock:
            changed = manifest != self._manifest
            first = self._manifest is None
            self._manifest = manifest
        if changed:
            broadcaster.set_sounds(encode_sounds(manifest))
            with self._lock:
                self._pushed = {}
            if not first:
                self.log("[Ήχοι] Νέοι ήχοι: στέλνονται στους συνδεδεμένους Clients.")
            return
        lagging = []
        with self._lock:
            online = {client_id for client_id, _ in broadcaster.clients_snapshot()}
            self._pushed = {key: value for key, value in self._pushed.items() if key in online}
            for client_id in online:
                if not self._missing(client_id, manifest):
                    continue
                pushed = self._pushed.setdefault(client_id, now)
                if now - pushed >= self.repush_seconds:
                    lagging.append(client_id)
                    self._pushed[client_id] = now
        if lagging:
            broadcaster.resend_sounds(lagging)

    def _missing(self, client_id: str, manifest: dict) -> list[str]:
        have = self._have.get(client_id, frozenset())
        return [role for role, entry in manifest.items() if entry["sha256"] not in have]

    def record(self, client_id: str, have) -> None:
        with self._lock:
            self._have[client_id] = frozenset(have)

    def have(self, client_id: str) -> frozenset[str] | None:
        with self._lock:
            return self._have.get(client_id)

    def coverage(self, online: list[tuple[str, str]]) -> dict[str, RoomCoverage]:
        """Ανά ρόλο: ενεργές αίθουσες (≥1 συνδεδεμένος) που έχουν τον ήχο σε όλους τους
        συνδεδεμένους τους υπολογιστές. Οι ανενεργές αίθουσες δεν μετράνε."""
        manifest = self.store.manifest()
        rooms: dict[str, list[str]] = {}
        for client_id, room in online:
            rooms.setdefault(room, []).append(client_id)
        result = {}
        with self._lock:
            for role, entry in manifest.items():
                missing = sorted(room for room, ids in rooms.items()
                                 if any(entry["sha256"] not in self._have.get(cid, ())
                                        for cid in ids))
                result[role] = RoomCoverage(len(rooms) - len(missing), len(rooms),
                                            tuple(missing))
        return result

    # -- συνεδρία στη θύρα 50560 ------------------------------------------------------------
    def serve(self, stream, client_id: str, have: list[str], stop: threading.Event) -> None:
        """Μετά το «sounds» (ήδη ελεγμένο mTLS και μητρώο)."""
        self.record(client_id, have)
        send_message(stream, {"type": "sounds-ok"})
        holding = False
        try:
            while not stop.is_set():
                try:
                    message = read_message(stream)
                except EOFError:
                    return
                kind = message.get("type")
                if kind == "get-sound":
                    request = parse_get_sound(message)
                    path = self.store.path_for_hash(request["sha256"])
                    try:
                        data = None if path is None else _read_chunk(path, request["offset"])
                    except OSError:
                        data = None
                    if not data:
                        send_message(stream, {"type": "error",
                                              "reason": "Ο ήχος δεν διατίθεται"})
                        continue
                    if not holding:
                        if not self._transfers.acquire(False):
                            send_message(stream, {"type": "busy",
                                                  "retry": random.randint(5, 15)})
                            continue
                        holding = True
                        with self._lock:
                            self.transfers += 1
                    send_message(stream, {"type": "sound-data", "sha256": request["sha256"],
                                          "offset": request["offset"], "size": len(data)},
                                 data)
                elif kind == "sounds-have":
                    have = parse_sounds_have(message)
                    self.record(client_id, have)
                    send_message(stream, {"type": "ok"})
                else:
                    raise UpdateProtocolError(f"Άγνωστο μήνυμα ήχων: {kind}")
        finally:
            if holding:
                with self._lock:
                    self.transfers -= 1
                self._transfers.release()


def _read_chunk(path: Path, offset: int) -> bytes:
    with open(path, "rb") as handle:
        handle.seek(offset)
        return handle.read(SOUND_CHUNK_BYTES)


# -- γραμμή εντολών ---------------------------------------------------------------------
def describe(store: SoundStore) -> str:
    lines = []
    for item in store.all():
        source = (f"Προκαθορισμένος · {item.name}" if item.default else item.name)
        lines.append(f"{item.title}: {source} ({duration_text(item.duration)}, "
                     f"sha256 {item.sha256[:12]}…)" + (f" — {item.error}" if item.error else ""))
    lines.append(f"Ένταση ανακοινώσεων: {store.volume()}%")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ήχοι ανακοινώσεων του Manager")
    parser.add_argument("--registry-file", type=Path,
                        default=Path.home() / ".school-intercom" / "clients-registry.json",
                        help="Μητρώο Clients· οι ήχοι είναι στον ίδιο φάκελο")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="Τρέχοντες ήχοι")
    chosen = commands.add_parser("set", help="Δικός μας ήχος (MP3)")
    chosen.add_argument("role", choices=ROLES)
    chosen.add_argument("file", type=Path)
    reset = commands.add_parser("default", help="Επιστροφή στον προκαθορισμένο")
    reset.add_argument("role", choices=ROLES)
    level = commands.add_parser("volume", help="Ένταση ανακοινώσεων στους Clients")
    level.add_argument("percent", type=int, nargs="?", default=None,
                       help=f"{av.MINIMUM}–{av.MAXIMUM} (χωρίς τιμή: εμφάνιση)")
    args = parser.parse_args(argv)
    store = SoundStore(sounds_dir(args.registry_file.parent))
    try:
        if args.command == "set":
            item = store.set_custom(args.role, args.file)
            print(f"{item.title}: {item.name} ({duration_text(item.duration)}). "
                  "Ο Manager που εξυπηρετεί τον στέλνει στους Clients.")
        elif args.command == "volume":
            if args.percent is not None:
                try:
                    store.set_volume(args.percent)
                except ValueError as exc:
                    raise SoundError(str(exc)) from exc
            print(f"Ένταση ανακοινώσεων: {store.volume()}%"
                  + (". Ο Manager που εξυπηρετεί τη στέλνει στους Clients."
                     if args.percent is not None else ""))
        elif args.command == "default":
            item = store.set_default(args.role)
            print(f"{item.title}: Προκαθορισμένος · {item.name}")
        else:
            print(describe(store))
    except SoundError as exc:
        print(f"Σφάλμα: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
