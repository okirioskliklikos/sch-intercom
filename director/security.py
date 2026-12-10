"""Λογική της σελίδας «Ασφάλεια» του Director, ανεξάρτητη από Qt.

Η σελίδα PySide6 βρίσκεται στο `director/qt_security.py` και καλεί μόνο αυτό το
αρχείο. Έτσι αιτήσεις αλλαγής, καταγραφή αυτόματων εγκρίσεων, αλλαγή αίθουσας/ονόματος,
ανάκληση και «τελευταία σύνδεση» ελέγχονται χωρίς οθόνη (docs/ui-style.md §6).

Τελευταία σύνδεση (απόφαση χρήστη 22/11/2026): ο Manager θυμάται πότε ήταν
τελευταία φορά συνδεδεμένος κάθε υπολογιστής, και μετά από επανεκκίνηση, στο
`clients-last-seen.json` δίπλα στο μητρώο. Για την αίθουσα ισχύει ο πιο πρόσφατος
από τους υπολογιστές της.
"""
from __future__ import annotations

import html
import json
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from shared.room_names import room_title

from shared.client_registry import RegistryError, _atomic_write
from shared.enrollment import SPONSOR_CLONE, SPONSOR_RESET, VIA_CODE
from shared.change_request import ChangeRequestError
from director.notices import TEXT_DUPLICATE_STATE, address_label
from shared.identity import ROOM_PATTERN
from shared.ui import theme
from shared.version import parse_version

LAST_SEEN_VERSION = 1
#: Χωρίς αλλαγή κατάστασης online/offline, αποθήκευση το πολύ μία φορά ανά λεπτό.
LAST_SEEN_SAVE_SECONDS = 60.0
LAST_SEEN_POLL_SECONDS = 1.0

# Τα αποτελέσματα μπαίνουν πάνω δεξιά στην κάρτα του αιτήματος (ui-style.md §6):
# σύντομα, με την εξήγηση σε tooltip.
TEXT_APPROVED = "Εγκρίθηκε ✓"
HINT_APPROVED = "Ο υπολογιστής θα συνδεθεί μόνος του."
HINT_CHANGE_APPROVED = "Ο υπολογιστής παίρνει τα νέα στοιχεία αμέσως ή στην επόμενη σύνδεση."
TEXT_DENIED = "Απορρίφθηκε"
TEXT_EXPIRED = "Δεν υπάρχει πια"
HINT_EXPIRED = "Το αίτημα έληξε ή απαντήθηκε."
TEXT_NEVER = "Δεν έχει συνδεθεί"
TEXT_JUST_NOW = "μόλις τώρα"
TEXT_OK = "Εντάξει"
TEXT_OK_ALL = "Εντάξει σε όλες"
TAG_AUTO = "Εγκρίθηκε αυτόματα"


def requests_text(count: int) -> str:
    """Κείμενο δεξιά στον τίτλο «Αιτήσεις»: «N αιτήσεις» (κενό χωρίς αιτήσεις)."""
    return "" if count == 0 else _plural(count, "αίτηση", "αιτήσεις")


def last_seen_path(registry_file: Path) -> Path:
    return Path(registry_file).with_name("clients-last-seen.json")


class LastSeenStore:
    """Πότε ήταν τελευταία φορά online κάθε Client (wall clock, δευτερόλεπτα epoch).

    Ασφαλές για πολλά νήματα. Γράφει αμέσως όταν κάποιος Client συνδεθεί ή
    αποσυνδεθεί, αλλιώς το πολύ κάθε ``LAST_SEEN_SAVE_SECONDS`` (σε απότομο
    τερματισμό χάνεται έως ένα λεπτό ακρίβειας, όχι η εγγραφή).
    """

    def __init__(self, path: Path | None, *, clock: Callable[[], float] = time.time,
                 log=print):
        self.path = Path(path) if path is not None else None
        self.clock = clock
        self.log = log
        self._lock = threading.Lock()
        self._seen: dict[str, float] = {}
        self._online: set[str] = set()
        self._dirty = False
        self._saved_at = clock()
        self._load()

    def _load(self) -> None:
        if self.path is None:
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, UnicodeError, ValueError) as exc:
            self.log(f"[Ασφάλεια] Αγνοήθηκε αρχείο τελευταίας σύνδεσης: {exc}")
            return
        clients = data.get("clients") if isinstance(data, dict) else None
        if not isinstance(clients, dict) or data.get("version") != LAST_SEEN_VERSION:
            self.log("[Ασφάλεια] Αγνοήθηκε αρχείο τελευταίας σύνδεσης άγνωστης μορφής")
            return
        for client_id, value in clients.items():
            if isinstance(client_id, str) and isinstance(value, (int, float)) \
                    and not isinstance(value, bool) and value > 0:
                self._seen[client_id] = float(value)

    def get(self, client_id: str) -> float | None:
        with self._lock:
            return self._seen.get(client_id)

    def update(self, status: list[tuple[str, str, bool, float]]) -> None:
        """Ενημέρωση από το `AudioBroadcaster.status_snapshot()`.

        Για κάθε Client η στιγμή = τώρα − «δευτερόλεπτα από τελευταία επικοινωνία»,
        οπότε και ένας αποσυνδεδεμένος κρατά την ακριβή ώρα του τελευταίου heartbeat.
        """
        now = self.clock()
        online = {client_id for client_id, _room, active, _age in status if active}
        with self._lock:
            # Νέα αποσύνδεση (και σύνδεση που κράτησε λιγότερο από ένα γύρο ελέγχου).
            disconnected = False
            for client_id, _room, active, age in status:
                instant = now - max(0.0, float(age))
                if instant > self._seen.get(client_id, 0.0):
                    self._seen[client_id] = instant
                    self._dirty = True
                    disconnected = disconnected or not active
            changed = online != self._online or disconnected
            self._online = online
            if self._dirty and (changed or now - self._saved_at >= LAST_SEEN_SAVE_SECONDS):
                self._save_locked(now)

    def flush(self) -> None:
        with self._lock:
            if self._dirty:
                self._save_locked(self.clock())

    def _save_locked(self, now: float) -> None:
        self._dirty = False
        self._saved_at = now
        if self.path is None:
            return
        data = {"version": LAST_SEEN_VERSION,
                "clients": {key: round(value, 1) for key, value in sorted(self._seen.items())}}
        try:
            _atomic_write(self.path, json.dumps(data, indent=1).encode("utf-8"))
        except OSError as exc:
            self._dirty = True
            self.log(f"[Ασφάλεια] Αποτυχία αποθήκευσης τελευταίας σύνδεσης: {exc}")


def track_last_seen(store: LastSeenStore, broadcaster, stop: threading.Event,
                    interval: float = LAST_SEEN_POLL_SECONDS) -> None:
    """Νήμα: καταγράφει online/offline όσο τρέχει ο Director (GUI ή τερματικό)."""
    try:
        while not stop.wait(interval):
            store.update(broadcaster.status_snapshot())
    finally:
        store.update(broadcaster.status_snapshot())
        store.flush()


# ------------------------------------------------------------ κείμενα

def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def computers_text(count: int) -> str:
    return _plural(count, "υπολογιστής", "υπολογιστές")


def ago_text(seconds: float) -> str:
    """«μόλις τώρα», «πριν 3 λεπτά», «πριν 2 ώρες», «πριν 3 ημέρες» (όπως το mockup)."""
    seconds = max(0, int(seconds))
    if seconds < 60:
        # Απόφαση χρήστη 22/11/2026: όχι μέτρηση ανά δευτερόλεπτο.
        return TEXT_JUST_NOW
    if seconds < 3600:
        return "πριν " + _plural(seconds // 60, "λεπτό", "λεπτά")
    if seconds < 86400:
        return "πριν " + _plural(seconds // 3600, "ώρα", "ώρες")
    return "πριν " + _plural(seconds // 86400, "ημέρα", "ημέρες")


def day_time_text(at: float, now: float) -> str:
    """«σήμερα 17:32», «αύριο 07:12», «χθες 09:05» ή «24/11 07:12»."""
    when = time.localtime(at)
    today = time.localtime(now)
    clock = time.strftime("%H:%M", when)
    days = (time.mktime((when.tm_year, when.tm_mon, when.tm_mday, 12, 0, 0, 0, 0, -1))
            - time.mktime((today.tm_year, today.tm_mon, today.tm_mday, 12, 0, 0, 0, 0, -1)))
    days = round(days / 86400)
    if days == 0:
        return f"σήμερα {clock}"
    if days == 1:
        return f"αύριο {clock}"
    if days == -1:
        return f"χθες {clock}"
    return f"{time.strftime('%d/%m', when)} {clock}"


def expires_text(expires: float, now: float) -> str:
    """«λήγει σήμερα 18:05», «λήγει αύριο 07:12» ή «λήγει 24/11 07:12»."""
    return "λήγει " + day_time_text(expires, now)


#: Κάρτα «Κωδικός εγκατάστασης» (Δ 2/12/2026, mockup kodikos-egkatastasis #certs).
CODE_TITLE = "Κωδικός εγκατάστασης"
CODE_MASKED = "••••-••••-••••"
TEXT_NEW_CODE = "Νέος κωδικός…"
TEXT_CODE_PRIMARY_ONLY = "Αλλαγή μόνο στον Κύριο"


def code_usage_text(info: dict, now: float) -> str:
    """«14 φορές · τελευταία σήμερα 17:32 (Γ1 · Board1)» ή «—»."""
    uses = int(info.get("uses") or 0)
    if uses <= 0:
        return "—"
    text = _plural(uses, "φορά", "φορές")
    last = info.get("last_use") or {}
    if isinstance(last.get("at"), (int, float)):
        text += " · τελευταία " + day_time_text(last["at"], now)
        if last.get("room") or last.get("name"):
            text += f" ({room_title(last.get('room') or '', last.get('name') or '')})"
    return text


def check_room(room: str) -> str:
    room = room.strip()
    if not ROOM_PATTERN.fullmatch(room):
        raise ValueError("Μη έγκυρη αίθουσα (1-64 χαρακτήρες)")
    return room


def check_name(name: str) -> str:
    name = name.strip()
    if not 1 <= len(name) <= 64 or any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        raise ValueError("Μη έγκυρο όνομα υπολογιστή (1-64 χαρακτήρες)")
    return name


# ------------------------------------------------------------ δεδομένα σελίδας

#: 5C2: αίτημα αλλαγής αίθουσας/ονόματος από εγκεκριμένο υπολογιστή (χωρίς κωδικό).
KIND_CHANGE = "change"
TAG_CHANGE = "Αλλαγή"
TEXT_OFFLINE = "εκτός σύνδεσης"
#: Δ: καταγραφή αυτόματης έγκρισης (κωδικός εγκατάστασης, κλώνος, νέα ταυτότητα).
KIND_AUTO = "auto"
TEXT_CLONE = "κλώνος"
NEW_IDENTITY = "Νέα ταυτότητα"
HINT_NEW_IDENTITY_SENT = "Ο υπολογιστής παίρνει νέα ταυτότητα και εγκρίνεται αυτόματα."


def new_identity_action(ip: str, host: str = "") -> str:
    """Επιλογή στο ⋮ του υπολογιστή, μόνο σε διπλή ταυτότητα (απόφαση χρήστη 28/11/2026)·
    «Νέα ταυτότητα στο 192.168.1.40 · LAB-PC05…» όταν ο Client έστειλε όνομα Windows."""
    return f"Νέα ταυτότητα στο {address_label(ip, host)}…"


@dataclass(frozen=True)
class RequestView:
    """Κάρτα της στήλης «Αιτήσεις»: αίτημα αλλαγής ή καταγραφή αυτόματης έγκρισης."""
    request_id: str
    room: str
    name: str
    created: float
    expires: float = 0.0
    kind: str = KIND_CHANGE
    old_room: str = ""
    old_name: str = ""
    #: Μόνο για αλλαγή: αν ο υπολογιστής είναι αυτή τη στιγμή συνδεδεμένος.
    online: bool = True
    #: Μόνο για αυτόματη έγκριση: τρόπος (code/clone/reset), όνομα Windows, IP και
    #: (για κλώνο / νέα ταυτότητα) η ταυτότητα από την οποία προήλθε.
    via: str = ""
    hostname: str = ""
    ip: str = ""
    origin_room: str = ""
    origin_name: str = ""

    @property
    def auto(self) -> bool:
        return self.kind == KIND_AUTO

    @property
    def origin_title(self) -> str:
        return room_title(self.origin_room, self.origin_name)

    @property
    def short_id(self) -> str:
        return self.request_id[:8]

    @property
    def title(self) -> str:
        return room_title(self.room, self.name)

    @property
    def old_title(self) -> str:
        return room_title(self.old_room, self.old_name)

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.request_id}"

    def reason(self) -> str:
        """Πώς εγκρίθηκε (rich text): «Με κωδικό εγκατάστασης · όνομα Windows <b>X</b>»."""
        if self.via == SPONSOR_CLONE:
            text = f"Κλώνος του {html.escape(self.origin_title)}"
        elif self.via == SPONSOR_RESET:
            text = f"Νέα ταυτότητα του {html.escape(self.origin_title)}"
        else:
            text = "Με κωδικό εγκατάστασης"
        if self.hostname:
            text += f" · όνομα Windows <b>{html.escape(self.hostname)}</b>"
        return text

    def ago(self, now: float) -> str:
        """Πάνω δεξιά στην κάρτα: «192.168.1.5 · πριν 4 λεπτά» / «μόλις τώρα»."""
        if self.auto and self.ip:
            return f"{self.ip} · {ago_text(now - self.created)}"
        return ago_text(now - self.created)

    def meta(self, now: float) -> str:
        """Κάτω γραμμή της κάρτας· ο χρόνος («πριν …») πάει πάνω δεξιά (``ago``, σχόλιο
        χρήστη 3/12/2026)."""
        if self.auto:
            return ""      # η IP πάει πάνω δεξιά, πριν από τον χρόνο (σχόλιο χρήστη 3/12/2026)
        text = f"ID {self.short_id} · {expires_text(self.expires, now)}"
        if not self.online:
            text += f" · {TEXT_OFFLINE}"
        return text


@dataclass(frozen=True)
class ComputerView:
    client_id: str
    name: str
    room: str
    online: bool
    last_seen: float | None
    #: 4.3C2: IP των δύο υπολογιστών όταν η ταυτότητα χρησιμοποιείται διπλά, αλλιώς ().
    duplicate: tuple[str, ...] = ()
    #: Όνομα Windows ανά IP της διπλής ταυτότητας (από το HELLO· κενό για παλιό Client).
    duplicate_hosts: dict[str, str] = field(default_factory=dict)
    #: Δ: εγκρίθηκε ως κλώνος / νέα ταυτότητα άλλου· το όνομα Windows (μπορεί κενό).
    clone: bool = False
    hostname: str = ""

    @property
    def clone_text(self) -> str:
        """Γκρι κείμενο δίπλα στο όνομα: «κλώνος · DESKTOP-7F3K2» (κενό αν δεν είναι κλώνος)."""
        if not self.clone:
            return ""
        return f"{TEXT_CLONE} · {self.hostname}" if self.hostname else TEXT_CLONE

    def state(self, now: float) -> str:
        if self.duplicate:
            return TEXT_DUPLICATE_STATE
        if self.online:
            return "Online"
        if self.last_seen is None:
            return TEXT_NEVER
        return ago_text(now - self.last_seen)


@dataclass
class RoomView:
    room: str
    computers: list[ComputerView] = field(default_factory=list)
    #: Ένδειξη «ενημερωμένη»: η τρέχουσα έκδοση πακέτου και οι online υπολογιστές
    #: της αίθουσας που την έχουν (κενό = χωρίς ✓, π.χ. χωρίς εισαγωγή πακέτου).
    version: str | None = None
    updated_by: tuple[str, ...] = ()

    @property
    def updated(self) -> bool:
        return self.version is not None and bool(self.updated_by)

    @property
    def online(self) -> bool:
        return any(c.online for c in self.computers)

    @property
    def last_seen(self) -> float | None:
        """Η αίθουσα μετρά από τον πιο πρόσφατο υπολογιστή της."""
        seen = [c.last_seen for c in self.computers if c.last_seen is not None]
        return max(seen) if seen else None

    def state(self, now: float) -> str:
        if self.online:
            return "Online"
        seen = self.last_seen
        return TEXT_NEVER if seen is None else ago_text(now - seen)


@dataclass(frozen=True)
class Decision:
    """Αποτέλεσμα έγκρισης/απόρριψης για εμφάνιση στη γραμμή του αιτήματος.

    ``final``: το αίτημα έκλεισε (η γραμμή κουμπιών αντικαθίσταται)· αλλιώς
    μένουν τα κουμπιά για νέα προσπάθεια. ``ok``: πράσινο, αλλιώς κόκκινο.
    """
    text: str
    ok: bool
    final: bool
    hint: str = ""


def _at_least(version: str | None, wanted) -> bool:
    if not version:
        return False
    try:
        return parse_version(version) >= wanted
    except ValueError:
        return False


def _sort_key(text: str) -> str:
    return text.casefold()


class SecurityModel:
    """Ό,τι χρειάζεται η καρτέλα «Υπολογιστές», πάνω στα πραγματικά αντικείμενα.

    ``enrollment``: `shared.enrollment.EnrollmentServer` (θύρα και κωδικός εγκατάστασης)
    ``trust``: `director.main.RegistryTrust` (μητρώο + mTLS context)
    ``broadcaster``: `director.broadcast.AudioBroadcaster` (ποιοι είναι online)
    ``approvals``: `director.auto_approvals.AutoApprovals` (κάρτες «Εγκρίθηκε αυτόματα»)
    """

    def __init__(self, enrollment, trust, broadcaster, last_seen: LastSeenStore, *,
                 approvals=None, clock: Callable[[], float] = time.time):
        self.enrollment = enrollment
        self.trust = trust
        self.broadcaster = broadcaster
        self.last_seen = last_seen
        self.approvals = approvals
        self.clock = clock
        #: () -> (τρέχουσα έκδοση πακέτου ή None, {client_id: αναφερόμενη έκδοση}).
        #: Το ορίζει το GUI όταν υπάρχουν ενημερώσεις (director.updates_view).
        self.update_versions: Callable[[], tuple[str | None, dict[str, str]]] | None = None

    # --- θύρα εγγραφής ------------------------------------------------------
    def port_notice(self) -> str | None:
        """Κείμενο μόνο αν η θύρα εγγραφής δεν άνοιξε, αλλιώς None."""
        if not self.enrollment.is_open:
            error = self.enrollment.start_error or "κλειστή"
            return f"Η θύρα εγγραφής {self.enrollment.port} δεν άνοιξε: {error}"
        return None

    # --- αιτήσεις -----------------------------------------------------------
    def requests(self) -> list[RequestView]:
        """Αιτήματα αλλαγής και καταγραφές αυτόματων εγκρίσεων, τα πιο πρόσφατα πρώτα."""
        items: list[RequestView] = []
        changes = getattr(self.trust, "changes", None)
        if changes is not None:
            online = {client_id for client_id, _room, active, _age
                      in self.broadcaster.status_snapshot() if active}
            items += [RequestView(r.client_id, r.room, r.name, r.created, r.expires,
                                  KIND_CHANGE, r.old_room, r.old_name, r.client_id in online)
                      for r in changes.pending()]
        if self.approvals is not None:
            items += [RequestView(r["id"], r["room"], r["name"], r["at"], kind=KIND_AUTO,
                                  via=r["via"] or VIA_CODE, hostname=r["hostname"], ip=r["ip"],
                                  origin_room=r["origin_room"], origin_name=r["origin_name"])
                      for r in self.approvals.records()]
        return sorted(items, key=lambda r: (-r.created, r.request_id))

    def dismiss(self, record_id: str) -> None:
        """«Εντάξει» σε κάρτα «Εγκρίθηκε αυτόματα»."""
        if self.approvals is not None:
            self.approvals.dismiss(record_id)

    def dismiss_all(self) -> int:
        """«Εντάξει σε όλες»: μόνο οι καταγραφές· τα αιτήματα αλλαγής μένουν."""
        return self.approvals.dismiss_all() if self.approvals is not None else 0

    def approve_change(self, client_id: str) -> Decision:
        """5C2: ένα κλικ, χωρίς κωδικό· το μητρώο αλλάζει αμέσως."""
        try:
            self.trust.changes.decide(client_id, approve=True)
        except (ChangeRequestError, RegistryError, ValueError) as exc:
            return self._failure(exc)
        return Decision(TEXT_APPROVED, True, True, HINT_CHANGE_APPROVED)

    def deny_change(self, client_id: str) -> Decision:
        try:
            self.trust.changes.decide(client_id, approve=False)
        except (ChangeRequestError, RegistryError, ValueError) as exc:
            return self._failure(exc)
        return Decision(TEXT_DENIED, False, True)

    @staticmethod
    def _failure(exc: Exception) -> Decision:
        if "Δεν υπάρχει ενεργό αίτημα" in str(exc):
            return Decision(TEXT_EXPIRED, False, True, HINT_EXPIRED)
        return Decision(f"Σφάλμα: {exc}", False, True)

    # --- εγγεγραμμένοι ------------------------------------------------------
    def rooms(self) -> list[RoomView]:
        """Εγκεκριμένοι υπολογιστές ανά αίθουσα (σειρά αιθουσών), με online/τελευταία σύνδεση."""
        now = self.clock()
        status = self.broadcaster.status_snapshot()
        online = {client_id for client_id, _room, active, _age in status if active}
        # Η ζωντανή κατάσταση μετρά αμέσως, πριν από τον επόμενο γύρο του LastSeenStore.
        live = {client_id: now - max(0.0, float(age)) for client_id, _r, _a, age in status}
        duplicates = {client_id: addresses for client_id, _room, addresses
                      in getattr(self.broadcaster, "duplicate_identities", list)()}
        host_for = getattr(self.broadcaster, "host_for", None)
        groups: dict[str, RoomView] = {}
        for entry in self.trust.registry.snapshot()["clients"]:
            if entry.get("status") != "approved":
                continue
            client_id = entry["client_id"]
            name = entry.get("name") or client_id[:8]
            seen = [t for t in (self.last_seen.get(client_id), live.get(client_id))
                    if t is not None]
            computer = ComputerView(client_id, name, entry["room"], client_id in online,
                                    max(seen) if seen else None,
                                    duplicates.get(client_id, ()),
                                    {ip: host_for(client_id, ip) for ip in
                                     duplicates.get(client_id, ())} if host_for else {},
                                    clone=bool(entry.get("origin")),
                                    hostname=entry.get("hostname") or "")
            groups.setdefault(entry["room"], RoomView(entry["room"])).computers.append(computer)
        for group in groups.values():
            group.computers.sort(key=lambda c: (_sort_key(c.name), c.client_id))
        self._mark_updated(groups.values())
        # Σειρά της σελίδας «Αίθουσες» (αυτόματη ή χειροκίνητη, director/room_order.py).
        from director.room_order import sort_rooms
        return [groups[room] for room in sort_rooms(groups)]

    def _mark_updated(self, rooms) -> None:
        """✓ αίθουσας: ≥1 online υπολογιστής έχει (τουλάχιστον) την τρέχουσα έκδοση."""
        if self.update_versions is None:
            return
        target, versions = self.update_versions()
        if target is None:
            return
        wanted = parse_version(target)
        for room in rooms:
            room.version = target
            room.updated_by = tuple(c.name for c in room.computers
                                    if c.online and _at_least(versions.get(c.client_id), wanted))

    @staticmethod
    def totals(rooms: list[RoomView]) -> str:
        computers = [c for room in rooms for c in room.computers]
        online = sum(c.online for c in computers)
        rooms_text = _plural(len(rooms), "αίθουσα", "αίθουσες")
        return f"{computers_text(len(computers))} · {rooms_text} · {online} online"

    def change_room(self, client_id: str, room: str) -> dict:
        try:
            return self.trust.update_info(client_id, self.broadcaster, room=check_room(room))
        except RegistryError as exc:
            raise ValueError(f"Η αλλαγή αίθουσας απέτυχε: {exc}") from exc

    def rename(self, client_id: str, name: str) -> dict:
        try:
            return self.trust.update_info(client_id, self.broadcaster, name=check_name(name))
        except RegistryError as exc:
            raise ValueError(f"Η μετονομασία απέτυχε: {exc}") from exc

    def revoke(self, client_id: str, *, new_code: bool = False) -> str | None:
        """Άμεση αποσύνδεση μόνο αυτού του υπολογιστή (απόφαση χρήστη 2/12/2026).

        Επιστρέφει: με ``new_code`` ο νέος κωδικός εγκατάστασης (ο παλιός παύει αμέσως).
        Για να ξαναμπεί, ο υπολογιστής γράφει τον κωδικό στο παράθυρό του («Επανεγγραφή»).
        """
        try:
            self.trust.revoke(client_id, self.broadcaster, new_code=new_code)
        except RegistryError as exc:
            raise ValueError(f"Η ανάκληση απέτυχε: {exc}") from exc
        if new_code:
            return self.enrollment.codes.regenerate()
        return None

    def new_identity(self, client_id: str, ip: str, room: str, name: str) -> bool:
        """5C3: «Νέα ταυτότητα στο <IP>»· True αν στάλθηκε τώρα (αλλιώς στην επόμενη
        σύνδεση από αυτή την IP)."""
        try:
            return self.trust.new_identity(client_id, ip, check_room(room), check_name(name),
                                           self.broadcaster)
        except RegistryError as exc:
            raise ValueError(f"Η νέα ταυτότητα δεν στάλθηκε: {exc}") from exc


# ------------------------------------------------------------ Κύριος / Εφεδρικός (4.2D2)

ROLE_NAMES = {"primary": "Κύριος", "backup": "Εφεδρικός"}
TEXT_SERVING_ON = "Ενεργή"
TEXT_SERVING_OFF = "Σταματημένη"
TEXT_NO_OTHER = "κανένας σε λειτουργία"
TEXT_PRIMARY_ONLY = "Μόνο στον Κύριο"
TEXT_CHANGES_PRIMARY_ONLY = "Αλλαγές μόνο στον Κύριο"
TEXT_CLOSED_BACKUP = "Κλειστές επειδή δεν είναι Κύριος"
TEXT_CLOSED_STOPPED = "Κλειστές όσο η εξυπηρέτηση είναι σταματημένη"
# Σύντομη μορφή της προειδοποίησης του phase4-2d.md §4, όπως στο εγκεκριμένο mockup.
TEXT_PROMOTE = ("Αν και ο άλλος υπολογιστής μείνει Κύριος, τα μητρώα θα αποκλίνουν "
                "και θα χρειαστεί συγχώνευση.")
TEXT_DEMOTE = ("Ο υπολογιστής γίνεται Εφεδρικός. Νέες εγγραφές και αλλαγές "
               "υπολογιστών γίνονται μόνο στον Κύριο.")
TEXT_TWO_MANAGERS = "Με δύο Manager σε λειτουργία οι Clients δεν συνδέονται σε κανέναν."


@dataclass(frozen=True)
class OtherManager:
    """Άλλος Manager της ίδιας εγκατάστασης που στέλνει beacon (δηλαδή εξυπηρετεί)."""
    host: str
    ip: str
    rv: int
    inst: str


@dataclass(frozen=True)
class RoleStatus:
    """Στιγμιότυπο για επάνω μπάρα, ειδοποιήσεις και κάρτα «Ρόλος Manager»."""
    role: str                       # primary | backup
    serving: bool                   # πραγματική εξυπηρέτηση (ServingController.active)
    notice: str | None              # "restored_as_backup" ή None
    others: tuple[OtherManager, ...]
    registry_version: int | None
    host: str
    #: 4.2D3: νεότερο/διαφορετικό μητρώο που ανέφεραν Clients
    #: (`director.registry_reports.ReportedRegistry`) ή None.
    reported: object | None = None

    @property
    def primary(self) -> bool:
        return self.role == "primary"

    @property
    def role_text(self) -> str:
        return ROLE_NAMES[self.role]

    @property
    def conflict(self) -> bool:
        """Εξυπηρετούμε και εξυπηρετεί και άλλος (κόκκινη ένδειξη)."""
        return self.serving and bool(self.others)

    @property
    def newer(self) -> tuple[OtherManager, ...]:
        if self.registry_version is None:
            return ()
        return tuple(o for o in self.others if o.rv > self.registry_version)

    @property
    def restored(self) -> bool:
        return self.notice == "restored_as_backup"

    @property
    def enrollment_closed(self) -> str | None:
        """Γιατί οι νέες εγγραφές είναι κλειστές (None = ανοιχτές)."""
        if not self.primary:
            return TEXT_CLOSED_BACKUP
        if not self.serving:
            return TEXT_CLOSED_STOPPED
        return None

    def header(self) -> tuple[str, str]:
        """(κείμενο, κατάσταση) επάνω δεξιά: up (πράσινο ●), conflict (κόκκινο ●),
        stopped (γκρι ○)· απόφαση χρήστη 23/11/2026."""
        role = self.role_text
        if not self.serving:
            return f"Χωρίς εξυπηρέτηση ({role})", "stopped"
        if self.others:
            return f"Δύο Manager σε λειτουργία ({role})", "conflict"
        return f"Συνδεδεμένος ({role})", "up"

    def serving_text(self) -> tuple[str, str]:
        return (TEXT_SERVING_ON, "ok") if self.serving else (TEXT_SERVING_OFF, "err")

    def others_html(self) -> tuple[str, str]:
        """Τιμή «Άλλος Manager» (rich text) και τόνος: muted, err ή κανονικό."""
        if not self.others:
            return TEXT_NO_OTHER, "muted"
        lines = []
        for other in self.others:
            line = f"{html.escape(other.host)} · {html.escape(other.ip)} · "
            if self.registry_version is not None and other.rv > self.registry_version:
                line += (f'<span style="color:{_LIVE}">μητρώο v{other.rv}, '
                         f"εδώ v{self.registry_version}</span>")
            else:
                line += "εξυπηρετεί"
            lines.append(line)
        return "<br>".join(lines), "err" if self.serving else ""

    # --- ειδοποιήσεις κάτω από τον τίτλο της σελίδας ----------------------------
    def conflict_html(self) -> str:
        names = ", ".join(f"<b>{html.escape(o.host)}</b> ({html.escape(o.ip)})"
                          for o in self.others)
        return f"Εξυπηρετεί και ο υπολογιστής {names}. Σταματήστε τον έναν."

    def restored_html(self) -> str:
        text = "Επαναφορά από backup: ο υπολογιστής είναι <b>Εφεδρικός</b>"
        return text + ("." if self.serving else " και δεν εξυπηρετεί.")

    def newer_html(self) -> str:
        other = max(self.newer, key=lambda o: o.rv)
        return (f"Το μητρώο χρειάζεται ενημέρωση: ο {html.escape(other.host)} έχει "
                f"v{other.rv}, εδώ v{self.registry_version}.")

    @property
    def registry_alarm(self) -> bool:
        """Κόκκινη ειδοποίηση μητρώου: από beacon άλλου Manager ή από Clients."""
        return bool(self.newer) or self.reported is not None

    @property
    def can_accept_current(self) -> bool:
        """«Συνέχεια με αυτό το μητρώο…»: μόνο στον Κύριο, μόνο όταν το νεότερο
        μητρώο το ανέφεραν Clients και κανένας Manager σε λειτουργία δεν το έχει."""
        return self.primary and self.reported is not None and not self.newer

    def registry_alarm_html(self) -> str:
        if self.newer:
            return self.newer_html()
        return html.escape(self.reported.bar_text())

    def newer_warning(self) -> str | None:
        """Γραμμή στον διάλογο «Αλλαγή σε Κύριο» (phase4-2d.md §4)."""
        if not self.newer:
            return None
        other = max(self.newer, key=lambda o: o.rv)
        return (f"Ο {other.host} έχει νεότερο μητρώο (v{other.rv}, "
                f"εδώ v{self.registry_version}). Εισαγάγετέ το πρώτα.")


# Χρώμα του σφάλματος μέσα σε rich text (το theme δεν εξαρτάται από Qt).
_LIVE = theme.LIVE


def local_host() -> str:
    """Όνομα υπολογιστή, όπως στέλνεται στο beacon (έως 63 χαρακτήρες)."""
    name = "".join(ch for ch in socket.gethostname() if ord(ch) >= 32 and ord(ch) != 127)
    return name[:63] or "—"


class RoleModel:
    """Ρόλος και εξυπηρέτηση για το GUI, πάνω στα αντικείμενα του 4.2D1.

    ``controller``: `director.serving.ServingController` (έναρξη/διακοπή)
    ``watcher``: `shared.discovery.BeaconWatcher` (άλλοι Managers)
    ``registry_version``: τρέχουσα έκδοση του ζωντανού μητρώου
    """

    def __init__(self, state_path: Path, controller, watcher, *,
                 registry_version: Callable[[], int | None] = lambda: None,
                 host: str | None = None,
                 reported: Callable[[], object | None] = lambda: None,
                 accept_current: Callable[..., int] | None = None):
        self.state_path = Path(state_path)
        self.controller = controller
        self.watcher = watcher
        self.registry_version = registry_version
        self.host = host or local_host()
        self.reported = reported
        self._accept_current = accept_current

    def status(self) -> RoleStatus:
        from director.manager_state import load
        state = load(self.state_path)
        others = tuple(OtherManager(item.info.host, item.ip, item.info.rv, item.info.inst)
                       for item in (self.watcher.others() if self.watcher else []))
        return RoleStatus(state.role, bool(self.controller and self.controller.active),
                          state.notice, others, self.registry_version(), self.host,
                          self.reported())

    def accept_current(self) -> int:
        """«Συνέχεια με αυτό το μητρώο» (4.2D3)· επιστρέφει τη νέα έκδοση."""
        if self._accept_current is None:
            raise ValueError("Δεν υπάρχει μητρώο")
        status = self.status()
        return self._accept_current(newer_hosts=tuple(o.host for o in status.newer))

    # --- ενέργειες ----------------------------------------------------------
    def promote(self) -> None:
        """Αλλαγή σε Κύριο: σβήνει την ειδοποίηση επαναφοράς, ανοίγει την εγγραφή
        αν εξυπηρετεί. Η εξυπηρέτηση δεν αλλάζει (phase4-2d.md §4)."""
        from director.manager_state import change_role
        change_role(self.state_path, "primary")
        if self.controller is not None:
            self.controller.role_changed()

    def demote(self) -> None:
        from director.manager_state import change_role
        change_role(self.state_path, "backup")
        if self.controller is not None:
            self.controller.role_changed()

    def acknowledge(self) -> None:
        """«Να μείνει Εφεδρικός»: σβήνει μόνο την ειδοποίηση."""
        from director.manager_state import acknowledge
        acknowledge(self.state_path)

    def start(self, force: bool = False) -> None:
        """Σε σύγκρουση χωρίς force: `director.serving.ServingConflict`."""
        self.controller.start(force=force)

    def stop(self) -> None:
        self.controller.stop()
