"""Επίδειξη της σελίδας «Ασφάλεια» γεμάτης, χωρίς να αγγίζει το πραγματικό μητρώο.

Χρήση (Linux ή Windows, χρειάζεται PySide6):
    python -m tools.security_demo

Ανοίγει το παράθυρο Director στη σελίδα «Ασφάλεια» με 2 αιτήματα εγγραφής και
26 εγγεγραμμένους υπολογιστές σε 15 αίθουσες (κάποιοι online, κάποιοι «πριν …»,
κάποιοι «Δεν έχει συνδεθεί»). Όλα γίνονται σε προσωρινό φάκελο με δικό του
πιστοποιητικό Director, μητρώο και θύρα εγγραφής σε 127.0.0.1 (τυχαία θύρα),
και σβήνονται όταν κλείσει το παράθυρο. Ο φάκελος ~/.school-intercom δεν
διαβάζεται ούτε γράφεται. Το μικρόφωνο και οι Clients είναι ψεύτικοι.

Οι κουκκίδες online/offline είναι σταθερές· έγκριση, απόρριψη, αλλαγή αίθουσας,
μετονομασία και ανάκληση δουλεύουν κανονικά στο προσωρινό μητρώο.

Κύριος/Εφεδρικός (4.2D2): --role primary | restored | conflict | newer | backup | stopped.
4.2D3: --role reported (Clients ανέφεραν νεότερο μητρώο) | divergent (ίδια έκδοση, άλλο hash).
Ο «άλλος Manager» είναι ψεύτικος (κανένα δίκτυο)· αλλαγή ρόλου και Έναρξη/Διακοπή
δουλεύουν πάνω στο προσωρινό manager-state.json.

4.3C2: --notices full | duplicate | both (ψεύτικα: «γεμάτος» Manager, ίδια ταυτότητα
στον C2627-Γ1 · Board1) και --page home | rooms | security.

5B3: --page settings --tab updates [--updates normal | off | missing | empty]
(Ρυθμίσεις → «Ενημερώσεις» με πακέτα 1.0.6/1.0.5 υπογεγραμμένα με κλειδί επίδειξης και
ψεύτικη κατάσταση ανά υπολογιστή). Με --role backup δείχνει την κλειδωμένη μορφή.

5C3: --requests sponsored (κάρτες «Κλώνος του C2627-Γ1 · PC» και «Νέα ταυτότητα» του
C2627-Γ2 · Board1, χωρίς κωδικό· ο κλώνος «PC05» του Εργαστηρίου · PC01 εγκεκριμένος, ώστε
η «Ανάκληση…» του PC01 να προτείνει και τον κλώνο). Με --notices duplicate το ⋮ του
C2627-Γ1 · Board1 έχει «Νέα ταυτότητα στο <IP>…» για κάθε IP.

Α4: --page home --text with | end | live | closed (πλαίσιο «Κείμενο» στην Κεντρική) και
--page logs [--logs list | open | confirm] (Ιστορικό με ενδεικτικές ανακοινώσεις).

Κλίμακα περιβάλλοντος: --scale 80 | 90 | 100 | 110 | 125 (προεπιλογή όπως η εφαρμογή).
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import tempfile
import time
import uuid

# Ενδεικτικές αίθουσες και υπολογιστές: 15 αίθουσες, 26 υπολογιστές.
ROOMS = {
    "C2627-Α1": ["Board1", "PC"],
    "C2627-Α2": ["Board1", "PC"],
    "C2627-Β1": ["Board1", "PC"],
    "C2627-Β2": ["Board1", "PC"],
    "C2627-Γ1": ["Board1", "PC", "Projector-PC"],
    "C2627-Γ2": ["Board1", "PC"],
    "C2627-Δ1": ["Board1"],
    "C2627-Δ2": ["Board1", "PC"],
    "C2627-Ε1": ["Board1"],
    "C2627-Ε2": ["Board1"],
    "Τμήμα Ένταξης": ["PC"],
    "Τμήμα Υποδοχής": ["PC"],
    "Εργαστήριο Πληροφορικής": ["PC01", "PC02", "PC03", "PC-Καθηγητή"],
    "Γραφείο Διευθυντή": ["Laptop-Διευθυντή-Παλιό-2019"],
    "Γραφείο Καθηγητών": ["PC"],
}
REQUESTS = [("C2627-Ζ1", "Board1"), ("Αίθουσα Μουσικής", "Laptop")]
# Κατάσταση με τη σειρά: online, «πριν …» (δευτερόλεπτα), ή None = δεν συνδέθηκε ποτέ.
STATES = [True, 600, True, 7200, True, 3 * 86400, True, 30, None, True, 2400]
ROLE_SCENARIOS = ("primary", "restored", "conflict", "newer", "backup", "stopped",
                  "reported", "divergent")
DEMO_HOST = "ΓΡΑΜΜΑΤΕΙΑ-PC"
OTHER_HOST, OTHER_IP = "ΓΡΑΜΜΑΤΕΙΑ-2", "192.168.1.35"


class DemoBroadcaster:
    """Σταθερή κατάσταση online/offline· οι στόχοι και οι ενημερώσεις αγνοούνται."""

    max_clients = 70

    def __init__(self):
        self.status: dict[str, tuple[str, bool, float]] = {}
        self.names: dict[str, str] = {}
        self.rooms: dict[str, str] = {}
        self.waiting: list[tuple[str, str, str]] = []
        self.duplicates: list[tuple[str, str, tuple[str, ...]]] = []
        self.hosts: dict[str, str] = {}

    def full_waiting(self):
        return list(self.waiting)

    def duplicate_identities(self):
        return list(self.duplicates)

    def client_names(self):
        return dict(self.names)

    def host_for(self, client_id, ip):
        return self.hosts.get(ip, "")

    def set_sounds(self, frame):
        return 0

    def clear_sounds(self):
        pass

    def set_volume(self, frame):
        return 0

    def clear_volume(self):
        pass

    def resend_sounds(self, client_ids):
        return 0

    def clients_snapshot(self):
        return sorted((cid, room) for cid, (room, online, _age) in self.status.items() if online)

    def set_notices(self, scenario: str) -> None:
        """4.3C2: ψεύτικοι «σε αναμονή» και ίδια ταυτότητα στον C2627-Γ1 · Board1."""
        if scenario in ("full", "both"):
            self.waiting = [(str(uuid.uuid4()), "C2627-Γ3", "Board1"),
                            (str(uuid.uuid4()), "C2627-Δ2", "PC")]
        if scenario in ("duplicate", "both"):
            [client_id] = [cid for cid, name in self.names.items()
                           if name == "Board1" and self.rooms[cid] == "C2627-Γ1"]
            self.status[client_id] = ("C2627-Γ1", True, 0.1)
            self.duplicates = [(client_id, "C2627-Γ1", ("192.168.1.21", "192.168.1.47"))]
            self.hosts = {"192.168.1.21": "BOARD-G1", "192.168.1.47": "DESKTOP-4H2KX"}

    def status_snapshot(self):
        return sorted((cid, room, online, age)
                      for cid, (room, online, age) in self.status.items())

    def set_targets(self, **_kwargs):
        pass

    def publish(self, *_args):
        pass

    def update_client_info(self, client_id, room, _name):
        if client_id in self.status:
            _old, online, age = self.status[client_id]
            self.status[client_id] = (room, online, age)

    def disconnect_client(self, client_id):
        self.status.pop(client_id, None)

    forget_client = disconnect_client

    def send_new_identity(self, *_args):
        return False  # κανένας πραγματικός Client: «στέλνεται στην επόμενη σύνδεση»


class DemoWatcher:
    """Ψεύτικος BeaconWatcher: οι «άλλοι Managers» ορίζονται από το σενάριο."""
    started_at = None

    def __init__(self):
        self.seen = []

    def others(self):
        return list(self.seen)

    def add(self, host: str, ip: str, rv: int) -> None:
        from shared.discovery import BeaconInfo, SeenManager
        import time
        info = BeaconInfo(str(uuid.uuid4()), 50555, "demo", str(uuid.uuid4()), rv, host)
        self.seen.append(SeenManager(info, ip, time.monotonic()))


def inject_reports(trust, scenario: str) -> None:
    """4.2D3: αναφορές «έχω δει vN» από δύο εγκεκριμένους Clients της επίδειξης."""
    version, registry_hash = trust.registry.welcome_info()
    approved = [e for e in trust.registry.snapshot()["clients"] if e["status"] == "approved"]
    seen = ({"rv": version, "hash": "f" * 64} if scenario == "divergent"
            else {"rv": version + 3, "hash": "e" * 64})
    for entry in approved[:2]:
        trust.reports.record(entry["client_id"], seen, room=entry["room"],
                             name=entry.get("name") or "", local_rv=version,
                             local_hash=registry_hash)


def build_role(root: Path, scenario: str, registry_version, trust=None):
    """RoleModel με τον πραγματικό ServingController, χωρίς δίκτυο."""
    from director import manager_state
    from director.security import RoleModel
    from director.serving import ServingController
    state = manager_state.path_for(root / "clients-registry.json")
    watcher = DemoWatcher()
    version = registry_version()
    if scenario == "restored":
        manager_state.restored(state)
    else:
        manager_state.save(state, manager_state.ManagerState(
            role="backup" if scenario in ("newer", "backup") else "primary",
            serving=scenario not in ("newer", "stopped")))
    if scenario == "conflict":
        watcher.add(OTHER_HOST, OTHER_IP, version)
    elif scenario == "newer":
        watcher.add(OTHER_HOST, OTHER_IP, version + 2)
    controller = ServingController(state, watcher, start_network=lambda _role: None,
                                   stop_network=lambda: None, check_seconds=0,
                                   report=lambda _m: None)
    controller.startup() if scenario != "conflict" else controller.start(force=True)
    extra = {}
    if trust is not None:
        if scenario in ("reported", "divergent"):
            inject_reports(trust, scenario)
        extra = {"reported": trust.reported, "accept_current": trust.accept_current}
    return RoleModel(state, controller, watcher, registry_version=registry_version,
                     host=DEMO_HOST, **extra)


def add_sponsored(model, broadcaster) -> None:
    """Δ: κάρτες «Εγκρίθηκε αυτόματα» για κλώνο και «Νέα ταυτότητα» (mockup aitiseis)."""
    from shared.enrollment import SPONSOR_CLONE, SPONSOR_RESET

    def origin(room, name):
        [client_id] = [cid for cid, n in broadcaster.names.items()
                       if n == name and broadcaster.rooms[cid] == room]
        return client_id

    lab = origin("Εργαστήριο Πληροφορικής", "PC01")
    clone_id = model.demo_submit("Εργαστήριο Πληροφορικής", "PC05",
                                 (SPONSOR_CLONE, lab, ""), hostname="DESKTOP-Q81LM")
    broadcaster.names[clone_id] = "PC05"
    broadcaster.rooms[clone_id] = "Εργαστήριο Πληροφορικής"
    broadcaster.status[clone_id] = ("Εργαστήριο Πληροφορικής", True, 0.1)
    board = origin("C2627-Γ2", "Board1")
    model.trust.new_identity(board, "192.168.1.47", "C2627-Γ2", "Board1", broadcaster)
    token = model.trust._identity_tokens[board][0]
    model.demo_submit("C2627-Γ2", "Board2", (SPONSOR_RESET, board, token),
                      hostname="BOARD-G2")


def fake_stream(_gate, *, stop, ready_callback, level_callback, **_kwargs):
    ready_callback()
    while not stop.wait(0.05):
        level_callback(0.0)


#: Κωδικός εγκατάστασης του demo (ίδιος με τα mockups).
DEMO_CODE = "K7QF-M2XP-9ARD"


def build(root: Path, log=print):
    from director.auto_approvals import AutoApprovals, path_for
    from director.main import RegistryTrust
    from director.security import LastSeenStore, SecurityModel, last_seen_path
    from director.tls_identity import create_director_identity
    from shared import enrollment as enrollment_module
    from shared import install_code as ic
    from shared.client_registry import SignedClientRegistry
    from shared.device_identity import create_device_identity
    from shared.enrollment import (EnrollmentServer, enroll_sponsored, enroll_with_code,
                                   make_request, make_sponsor)

    cert, key = root / "director.crt", root / "director.key"
    create_director_identity(cert, key)
    registry_file = root / "clients-registry.json"
    registry = SignedClientRegistry(registry_file, cert, key)
    trust = RegistryTrust(registry, cert, key)
    # Μόνο σε αυτή τη διεργασία: ~30 εγγραφές από 127.0.0.1 μέσα σε ένα λεπτό.
    enrollment_module.MAX_ATTEMPTS_PER_MINUTE = 1000
    # Λιγότερες επαναλήψεις PBKDF2 μόνο για να ξεκινά γρήγορα το demo.
    codes = ic.InstallCodeStore(ic.store_path(registry_file), iterations=10_000)
    codes.regenerate(DEMO_CODE)
    approvals = AutoApprovals(path_for(registry_file), log=lambda _m: None)
    enrollment = EnrollmentServer(cert, key, trust, codes, host="127.0.0.1", port=0,
                                  log=lambda _m: None, on_approved=approvals.add)
    if not enrollment.open():
        raise SystemExit("Η προσωρινή θύρα εγγραφής δεν άνοιξε")
    broadcaster = DemoBroadcaster()
    last_seen = LastSeenStore(last_seen_path(registry_file), log=lambda _m: None)
    model = SecurityModel(enrollment, trust, broadcaster, last_seen, approvals=approvals)

    def submit(room, name, sponsor=None, hostname=None):
        client_id = str(uuid.uuid4())
        device_cert, device_key, password = create_device_identity(
            root / "devices" / client_id, client_id)
        request = make_request(client_id, room, name, device_cert.read_bytes(),
                               device_key.read_bytes(), password,
                               hostname=hostname or f"DESKTOP-{client_id[:5].upper()}")
        model.demo_keys[client_id] = (device_key.read_bytes(), password)
        if sponsor is None:
            enroll_with_code("127.0.0.1", enrollment.port, DEMO_CODE, request)
        else:
            kind, origin, token = sponsor
            old_key, old_password = model.demo_keys[origin]
            request = make_sponsor(request, kind, origin, token, old_key, old_password)
            enroll_sponsored("127.0.0.1", enrollment.port, cert, request)
        return client_id

    model.demo_keys = {}
    model.demo_submit = submit

    index = 0
    for room, names in ROOMS.items():
        for name in names:
            client_id = submit(room, name)
            broadcaster.names[client_id] = name
            broadcaster.rooms[client_id] = room
            state = STATES[index % len(STATES)]
            index += 1
            if state is True:
                broadcaster.status[client_id] = (room, True, 0.1)
            elif state is not None:
                broadcaster.status[client_id] = (room, False, float(state))
    last_seen.update(broadcaster.status_snapshot())
    approvals.dismiss_all()  # οι παλιές εγκρίσεις έχουν ήδη «Εντάξει»
    for (room, name), hostname in zip(REQUESTS, ("DESKTOP-4H2KX", "LAPTOP-MOUS")):
        submit(room, name, hostname=hostname)
    log(f"{index} υπολογιστές σε {len(ROOMS)} αίθουσες, {len(REQUESTS)} αυτόματες εγκρίσεις. "
        f"Κωδικός εγκατάστασης: {DEMO_CODE}")
    return broadcaster, model, enrollment


# 5B3: κατάσταση ενημέρωσης με τη σειρά των υπολογιστών (όσοι είναι online).
UPDATE_STATES = [
    {"app": "1.0.6", "state": "current"},
    {"app": "1.0.5", "state": "downloading", "available": "1.0.6", "progress": 45},
    {"app": "1.0.6", "state": "installed", "available": "1.0.6"},
    {"app": "1.0.5", "state": "waiting", "available": "1.0.6", "detail": "ανακοίνωση σε εξέλιξη"},
    {"app": "1.0.5", "state": "failed", "available": "1.0.6",
     "detail": "Η 1.0.6 δεν συνδέθηκε σε 90 s · ξανά η 1.0.5"},
    {"app": "1.0.5", "state": "ready", "available": "1.0.6"},
    {"app": "1.0.6", "state": "current"},
    {"app": "1.0.5", "state": "available", "available": "1.0.6",
     "detail": "αναμονή σειράς λήψης"},
    {"app": "1.0.6", "state": "current"},
    {"app": "1.0.4", "state": "available", "available": "1.0.6"},
]


def _demo_package(root: Path, key, version: str) -> Path:
    from shared import package as pkg
    tree = root / "release" / version
    (tree / "python").mkdir(parents=True)
    (tree / "python" / "python.exe").write_bytes(b"MZ" + os.urandom(1_500_000))
    (tree / "app" / "client").mkdir(parents=True)
    (tree / "app" / "client" / "main.py").write_text(f"VERSION = {version!r}\n",
                                                     encoding="utf-8")
    (tree / "VERSION").write_text(version + "\n", encoding="ascii")
    out = root / f"sch-intercom-client-{version}.sicu"
    pkg.write_package(tree, out, key, version)
    return out


def build_updates(root: Path, model, broadcaster, scenario: str):
    """Ρυθμίσεις → «Ενημερώσεις»: πακέτα επίδειξης και κατάσταση ανά υπολογιστή."""
    from director.manager_state import load as load_state, path_for
    from director.updates import STATUS_FILE, UpdateStatus, UpdateStore, updates_dir
    from director.updates_view import UpdatesModel
    from shared import package as pkg
    key = pkg.generate_key()
    folder = updates_dir(root)
    store = UpdateStore(folder, trusted_keys=[pkg.public_hex(key)])
    status = UpdateStatus(folder / STATUS_FILE)
    if scenario != "empty":
        for version in ("1.0.5", "1.0.6"):
            store.import_package(_demo_package(root / "demo-packages", key, version))
        store.set_auto(scenario != "off")
        if scenario == "missing":
            store.package_path("1.0.6").unlink()
    index = 0
    for client_id, (_room, online, age) in broadcaster.status.items():
        if online:
            entry = dict(UPDATE_STATES[index % len(UPDATE_STATES)])
            index += 1
        else:
            entry = {"app": "1.0.5" if index % 2 else "1.0.6", "state": "current"}
        if scenario == "empty":
            entry = {"app": "1.0.0", "state": "current"}
        elif scenario == "off" and entry["state"] not in ("current", "installed"):
            entry = {"app": entry["app"], "state": "available", "available": "1.0.6"}
            if index == 2 and online:
                entry.update(state="downloading", progress=45)
        if not online:
            entry["seen_at"] = int(time.time() - age)
        status.update(client_id, **entry)
    state_file = path_for(model.trust.registry.path)
    updates = UpdatesModel(store, status, rooms=model.rooms,
                           primary=lambda: load_state(state_file).role == "primary")
    model.update_versions = updates.versions  # ✓ στις αίθουσες (Υπολογιστές)
    return updates


def build_sounds(root: Path, broadcaster, scenario: str):
    """Α1: Ρυθμίσεις → «Ήχοι». custom/error: δικός μας ήχος λήξης· error: και απορριφθέν
    αρχείο μεγάλης διάρκειας."""
    from director.sounds import SoundStore, sounds_dir
    from director.sounds_view import SoundsModel
    from shared.default_sounds import default_path
    store = SoundStore(sounds_dir(root))
    if scenario in ("custom", "error"):
        custom = root / "ληξη-σχολικη.mp3"
        custom.write_bytes(default_path("end").read_bytes())
        store.set_custom("end", custom)
    from director.sounds_view import LocalOption
    model = SoundsModel(store, local=LocalOption(True))
    if scenario == "error":
        model.errors["end"] = ("«ληξη-μεγαλη.mp3» διαρκεί 0:48 (όριο 0:15). "
                               "Κρατήθηκε ο προηγούμενος.")
    return model


class _DemoChimes:
    """Α2: ήχοι έναρξης/λήξης χωρίς ήχο (μόνο για την εμφάνιση του κουμπιού)."""
    player = None

    def start(self):
        return 3.2

    def end(self):
        return 3.4

    def cancel(self):
        pass


class _ManualTimer:
    last = None

    def __init__(self, seconds, function):
        self.function = function

    def start(self):
        _ManualTimer.last = self

    def cancel(self):
        pass


DEMO_TEXT = ("Λόγω της βροχής, το διάλειμμα των 11:00 θα γίνει μέσα στις αίθουσες.\n\n"
             "Οι μαθητές παραμένουν στις τάξεις τους μέχρι νεωτέρας.")


def build_log(root: Path, model=None):
    """Α4: ενδεικτικές καταγραφές (σήμερα, χθες, πριν από 5 ημέρες). Με ``model`` και τα
    γεγονότα υπολογιστών του demo (αυτόματες εγκρίσεις, αιτήσεις, μία ανάκληση)."""
    import json
    from director.announcement_log import AnnouncementLog, log_path
    day = 86400
    today = time.time() - time.time() % 60
    base = time.mktime(time.localtime(today)[:3] + (0, 0, 0, 0, 0, -1))
    entries = [
        (base + 10 * 3600 + 58 * 60, 72, None, DEMO_TEXT, "end"),
        (base + 9 * 3600 + 41 * 60, 38, ["C2627-Β1", "C2627-Β2"],
         "Οι μαθητές της Β τάξης να κατέβουν στο προαύλιο για τη φωτογράφιση.", "with"),
        (base + 8 * 3600 + 5 * 60, 45, None, "", ""),
        (base - day + 13 * 3600 + 20 * 60, 125, ["C2627-Γ1", "C2627-Γ2", "C2627-Δ1",
                                                  "C2627-Δ2"], "", ""),
        (base - day + 11 * 3600, 52, None,
         "Υπενθύμιση: αύριο η σχολική γιορτή ξεκινά στις 10:00.", "with"),
        (base - 5 * day + 12 * 3600 + 15 * 60, 21, ["Εργαστήριο Πληροφορικής"], "", ""),
    ]
    path = log_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as stream:
        for index, (start, seconds, rooms, text, mode) in enumerate(entries):
            entry = {"v": 1, "id": f"demo{index}", "kind": "live", "start": start,
                     "end": start + seconds, "rooms": sorted(rooms or list(ROOMS)),
                     "all": rooms is None}
            if text:
                entry.update(text=text, mode=mode)
            stream.write(json.dumps(entry, ensure_ascii=False) + "\n")
    log = AnnouncementLog(path).load()
    if model is not None:
        from director.computer_events import ComputerEvents
        events = ComputerEvents(log)
        for record in reversed(model.approvals.records()):
            events.approved(record)
        changes = model.trust.changes
        for request in changes.pending():
            events.change("submitted", request)
        log.computer("revoked", client_id="demo-revoked", ref="demo-revoked",
                     room="Εργαστήριο", name="PC03", new_code=True)
        model.trust.events = events
    return log


def show_text(window, scenario: str) -> None:
    """Α4: Κεντρική με κείμενο: with/end (πριν), live (κλειδωμένο), closed (συμπτυγμένο)."""
    box = window.text_box
    if scenario == "closed":
        box.set_mode("with")
        box.set_text(DEMO_TEXT)
        box.set_expanded(False)
        return
    box.set_mode("end" if scenario in ("end", "live") else "with")
    box.set_text(DEMO_TEXT)
    if scenario == "live":
        box.set_locked(True)
        window.mic.sequence._phase = "live"     # μόνο εμφάνιση· κανένα δίκτυο
        window.mic.controls.active = True
        window._text_phase = "live"
        window.refresh()


def show_logs(window, scenario: str) -> None:
    page = window.logs_page
    if scenario in ("open", "confirm"):
        page.toggle("demo0")
    if scenario == "rooms":                     # πολλές αίθουσες, χωρίς κείμενο, ανοιχτή
        page.opened.add("demo3")
        page.refresh(force=True)
    if scenario == "confirm":
        from director import qt_logs
        from PySide6.QtCore import QTimer
        entry = next(item for item in page.log.all() if item["id"] == "demo0")
        dialog = qt_logs._delete_dialog_class()(entry, window)
        dialog.setModal(False)
        dialog.show()
        window._demo_dialog = dialog
        QTimer.singleShot(0, lambda: None)


def show_order(window, mode: str) -> None:
    """Σειρά αιθουσών: λειτουργία σειράς (auto), «Γραφείο Διευθυντή» μετά το Ε2 (manual)
    ή το ίδιο αποθηκευμένο (saved, πίσω στις κάρτες· home: και η Κεντρική)."""
    from PySide6.QtCore import QTimer

    window.show_page("rooms")
    page = window.rooms_page
    page.open_order()
    if mode == "drag":
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QApplication
        view = page.order_view
        for _ in range(5):
            QApplication.processEvents()
        row = view.rows["Γραφείο Διευθυντή"]
        view.drag_start("Γραφείο Διευθυντή")
        target = view.rows["C2627-Δ2"]
        view.drag_to("Γραφείο Διευθυντή",
                     target.mapToGlobal(QPoint(0, target.height() // 2 + 12)))
        QTimer.singleShot(0, lambda: view.scroll.ensureWidgetVisible(row, 0, 120))
    if mode in ("manual", "saved", "home"):
        view = page.order_view
        view.move_to("Γραφείο Διευθυντή", view.order.index("C2627-Ε2") + 1)
        if mode in ("saved", "home"):
            view.save()
            card = page.room_cards.get("Γραφείο Διευθυντή")
            if card is not None:
                QTimer.singleShot(0, lambda: page.scroll.ensureWidgetVisible(card, 0, 200))
        if mode == "home":
            window.show_page("home")
            window.refresh()



#: Φανταστικά ονόματα επίδειξης (όπως στα mockups minimata)· ποτέ πραγματικά δεδομένα.
DEMO_TEACHERS = [   # επώνυμο, όνομα, τμήμα, σύνδεση, ρόλοι (id, mockup roloi v1)
    ("Αθανασίου", "Ελένη", "Α1", (0, "08:12", "Α1", "Board1"), ()),
    ("Βασιλείου", "Γιώργος", "Α2", (0, "08:20", "Α2", "Board1"), ()),
    ("Γεωργίου", "Μαρία", "Β1", (1, "12:41", "Β1", "Board1"), ()),
    ("Δημητρίου", "Νίκος", "Β2", (0, "08:05", "Β2", "PC1"), ("deputy",)),
    ("Ευαγγέλου", "Σοφία", "Γ1", (0, "09:47", "Γ1", "Board1"), ()),
    ("Ζαχαρίου", "Κώστας", "Γ2", (3, "13:10", "Γ2", "Board1"), ("oloimero",)),
    ("Ηλιοπούλου", "Άννα", "Δ1", (0, "08:31", "Δ1", "Board1"), ()),
    ("Θεοδώρου", "Παναγιώτης", "Δ2", (0, "08:02", "Δ2", "Laptop"), ()),
    ("Ιωάννου", "Κατερίνα", "Ε1", (1, "10:15", "Ε1", "Board1"), ()),
    ("Κυριακίδης", "Λευτέρης", "", (0, "10:02", "Δ2", "Board1"), ("english",)),
    ("Λαμπράκη", "Χριστίνα", "ΣΤ1", (0, "08:44", "ΣΤ1", "Board1"), ()),
    ("Μαυρίδης", "Αντώνης", "ΣΤ2", None, ()),
    ("Νικολάου", "Δήμητρα", "", (0, "11:03", "Εργαστήριο", "PC03"), ("informatics",)),
    ("Οικονόμου", "Στέλιος", "", (4, "10:20", "Γυμναστήριο", "Laptop"), ("physical",)),
    ("Σταυροπούλου", "Ειρήνη", "", (0, "09:10", "Ένταξη", "PC1"), ("inclusion",)),
    ("Τσακίρη", "Φανή", "", (1, "08:40", "Γ1", "Board1"), ("parallel",)),
    ("Χριστοδούλου", "Άρης", "", (2, "11:30", "Β1", "Board1"), ("music", "theatre")),
    ("Παππά", "Ιουλία", "", (28, "09:00", "Α1", "Board1"), ()),
]


DEMO_SURNAMES = [("Αλεξίου", "Αλεξίου"), ("Βλάχος", "Βλάχου"), ("Γκίκας", "Γκίκα"),
                 ("Δούκας", "Δούκα"), ("Ζαφειρίου", "Ζαφειρίου"), ("Κωνσταντινίδης",
                 "Κωνσταντινίδου"), ("Λιάπης", "Λιάπη"), ("Μαργαρίτης", "Μαργαρίτη"),
                 ("Μπακάλης", "Μπακάλη"), ("Ντόκος", "Ντόκου"), ("Ξανθόπουλος", "Ξανθοπούλου"),
                 ("Παπαδάκης", "Παπαδάκη"), ("Πετράκης", "Πετράκη"), ("Ρήγας", "Ρήγα"),
                 ("Σαββίδης", "Σαββίδου"), ("Σταμάτης", "Σταμάτη"), ("Τσακίρης", "Τσακίρη"),
                 ("Φωτίου", "Φωτίου"), ("Χατζής", "Χατζή"), ("Ψαρράς", "Ψαρρά"),
                 ("Ανδρέου", "Ανδρέου"), ("Καραλής", "Καραλή"), ("Μελάς", "Μελά"),
                 ("Οικονόμου", "Οικονόμου")]
DEMO_BOYS = ["Στέφανος", "Δημήτρης", "Γιάννης", "Παύλος", "Χρήστος", "Νίκος", "Λευτέρης",
             "Βασίλης", "Άγγελος", "Μιχάλης", "Θοδωρής", "Πέτρος"]
DEMO_GIRLS = ["Ιωάννα", "Φωτεινή", "Δανάη", "Βασιλική", "Νεφέλη", "Αγγελική", "Ζωή",
              "Ελένη", "Μαρία", "Κατερίνα", "Σοφία", "Ειρήνη"]
DEMO_SECTIONS = {"Α1": 21, "Α2": 20, "Β1": 23, "Β2": 22, "Γ1": 24, "Γ2": 23, "Δ1": 22,
                 "Δ2": 21, "Ε1": 24, "Ε2": 23, "ΣΤ1": 22, "ΣΤ2": 21}


def demo_students() -> list[tuple[str, str, str, str]]:
    """Φανταστικοί μαθητές (επώνυμο, όνομα, τμήμα, ΑΜ) για demo και δοκιμές."""
    result = []
    am = 4810
    for index, (section, count) in enumerate(DEMO_SECTIONS.items()):
        for number in range(count):
            boy = (number + index) % 2 == 0
            male, female = DEMO_SURNAMES[(number * 5 + index * 7) % len(DEMO_SURNAMES)]
            names = DEMO_BOYS if boy else DEMO_GIRLS
            first = names[(number * 3 + index) % len(names)]
            am += 37
            result.append((male if boy else female, first, section, str(am)))
    return result


def seed_students(messages) -> None:
    from datetime import datetime, timedelta
    from director import school_import as si
    from director.students import Students
    source = si.Source(si.SOURCE_SCHAPPS, "", "2026-2027",
                       students=[si.InStudent(*row) for row in demo_students()])
    si.apply_students(messages, source, source.students, [], [],
                      now=datetime.now() - timedelta(days=3))
    assert Students(messages).all()


def seed_teachers(messages) -> None:
    from datetime import datetime, timedelta
    from director.teachers import Teachers, random_code, suggest_username
    teachers = Teachers(messages)
    for surname, first, section, login, roles in DEMO_TEACHERS:
        teacher = teachers.add(surname, first,
                               suggest_username(first, surname, teachers.usernames()),
                               section, random_code(), roles=roles)
        if login is not None:
            days, clock, room, pc = login
            hour, minute = (int(x) for x in clock.split(":"))
            when = (datetime.now() - timedelta(days=days)).replace(hour=hour, minute=minute)
            teachers.record_login(teacher.id, room, pc, when)
        if surname == "Παππά":
            teachers.set_active(teacher.id, False)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--width", type=int, default=None, help="πλάτος παραθύρου")
    parser.add_argument("--role", choices=ROLE_SCENARIOS, default="primary",
                        help="σενάριο Κύριου/Εφεδρικού")
    parser.add_argument("--tab", choices=("computers", "certificates", "updates",
                                          "maintenance", "appearance", "sounds"), default=None)
    parser.add_argument("--sounds", choices=("default", "custom", "error"), default="default",
                        help="Α1: σενάριο Ρυθμίσεις → «Ήχοι»")
    parser.add_argument("--updates", choices=("normal", "off", "missing", "empty"),
                        default="normal", help="5B3: σενάριο Ρυθμίσεις → «Ενημερώσεις»")
    parser.add_argument("--notices", choices=("none", "full", "duplicate", "both"),
                        default="none", help="4.3C2: ειδοποιήσεις «γεμάτος» / ίδια ταυτότητα")
    parser.add_argument("--requests", choices=("normal", "sponsored"), default="normal",
                        help="5C3: και αιτήματα κλώνου / νέας ταυτότητας χωρίς κωδικό")
    parser.add_argument("--chime", choices=("none", "start", "end"), default="none",
                        help="Α2: Κεντρική με ήχο έναρξης / λήξης σε εξέλιξη")
    parser.add_argument("--messages", choices=("off", "on", "locked", "wrong", "open",
                                               "teachers", "students", "settings", "chats"),
                        default="off",
                        help="Μηνύματα: ανενεργά / ενεργά / κλειδωμένη σελίδα / λάθος κωδικός / "
                             "ανοιχτή χωρίς δεδομένα / Εκπαιδευτικοί ή Μαθητές με δεδομένα "
                             "επίδειξης / καρτέλα Ρυθμίσεις· κωδικός επίδειξης demo-2026")
    parser.add_argument("--page", choices=("home", "rooms", "security", "settings", "logs",
                                           "messages"),
                        default="security")
    parser.add_argument("--text", choices=("none", "with", "end", "live", "closed"),
                        default="none", help="Α4: πλαίσιο «Κείμενο» στην Κεντρική")
    parser.add_argument("--logs", choices=("list", "open", "rooms", "confirm"), default="list",
                        help="Α4: σελίδα «Ιστορικό»")
    parser.add_argument("--order", choices=("none", "auto", "manual", "drag", "saved", "home"),
                        default="none",
                        help="σειρά αιθουσών (--page rooms): auto = λειτουργία σειράς, "
                             "manual = μετακινημένη αίθουσα, saved = αποθηκευμένη χειροκίνητη, "
                             "drag = στη μέση συρσίματος, home = αποθηκευμένη και Κεντρική")
    parser.add_argument("--scale", type=int, choices=(70, 80, 90, 100, 110, 125, 135), default=None,
                        help="κλίμακα περιβάλλοντος %% (προεπιλογή: όπως η εφαρμογή, 90 στα Windows)")
    parser.add_argument("--screenshot", type=Path, default=None,
                        help="μόνο στιγμιότυπο (offscreen) και έξοδος")
    parser.add_argument("--chat-gallery",type=Path)
    args = parser.parse_args()
    if args.chat_gallery:
        args.page,args.messages,args.width="messages","chats",1366
        args.chat_gallery.mkdir(parents=True,exist_ok=True)
        args.screenshot=args.chat_gallery/"syzitiseis-app-m-lista.png"
    if args.screenshot:
        from shared.ui.offscreen import use_offscreen
        use_offscreen()  # offscreen· στα Windows και γραμματοσειρές του συστήματος

    from director.gui import DirectorMicrophone
    from director.qt_gui import (DirectorWindow, create_application, release_window,
                                 save_layout_settings)
    from shared.ui import theme

    scale = args.scale or theme.default_ui_scale()
    app = create_application(ui_scale=scale)
    with tempfile.TemporaryDirectory(prefix="sch-intercom-demo-") as temp:
        print(f"Προσωρινός φάκελος: {temp} (σβήνεται στο κλείσιμο)")
        save_layout_settings(Path(temp) / "director-gui.json", {"ui_scale": scale})
        from director import room_order
        room_order.activate(room_order.RoomOrderStore(Path(temp) / room_order.ORDER_FILE))
        broadcaster, model, enrollment = build(Path(temp))
        broadcaster.set_notices(args.notices)
        role = build_role(Path(temp), args.role, lambda: model.trust.registry.version,
                          trust=model.trust)
        if args.requests == "sponsored":
            add_sponsored(model, broadcaster)
        try:
            from director.maintenance import MaintenanceModel
            root = Path(temp)
            maintenance = MaintenanceModel(root / "clients-registry.json", root / "director.crt",
                                           root / "director.key",
                                           registry_version=lambda: model.trust.registry.version)
            updates = build_updates(root, model, broadcaster, args.updates)
            mic = (DirectorMicrophone(fake_stream, broadcaster) if args.chime == "none" else
                   DirectorMicrophone(fake_stream, broadcaster, chimes=_DemoChimes(),
                                      timer=_ManualTimer))
            log = build_log(root, model)
            mic.sequence.log = log
            from director.messages_store import MessagesStore
            messages = MessagesStore(root)
            if args.messages != "off":
                messages.create("demo-2026")
                save_layout_settings(root / "director-gui.json", {"messages_enabled": True})
                if args.messages in ("teachers", "students", "chats"):
                    seed_teachers(messages)
                    seed_students(messages)
            if args.messages=="chats":
                broadcaster.join_hooks = []
                broadcaster.send_to = lambda *args: None
            window = DirectorWindow(broadcaster, mic,
                                    security=model, maintenance=maintenance, role=role,
                                    layout_settings=root / "director-gui.json",
                                    updates=updates,
                                    sounds=build_sounds(root, broadcaster, args.sounds),
                                    announcement_log=log, messages=messages)
            if args.width:
                window.resize(args.width, 900)
            window.show()
            window.show_page(args.page)
            if args.chime != "none":
                window.show_page("home")
                window.toggle_announcement()
                if args.chime == "end":
                    _ManualTimer.last.function()
                    window.toggle_announcement()
                window.refresh()
            if args.text != "none":
                show_text(window, args.text)
            if args.page == "logs":
                show_logs(window, args.logs)
            if args.page == "messages" and args.messages not in ("off", "on", "locked"):
                page = window.messages_page
                page.password.setText("λάθος-κωδ" if args.messages == "wrong" else "demo-2026")
                page.try_unlock()
                if args.messages == "chats":
                    from tools.chat_demo import manager_demo
                    manager_demo(window, messages)
                if args.messages == "settings":
                    page.show_tab("Ρυθμίσεις")
                if args.messages == "teachers":
                    if window.accounts is not None:
                        # Μόνο δεδομένα επίδειξης: δεν αποστέλλονται στοιχεία στο δίκτυο.
                        from director.teachers import Teachers
                        teacher = next((t for t in Teachers(messages).all() if t.active),None)
                        if teacher:
                            window.accounts.approved = lambda cid: True
                            window.accounts.sessions["demo"] = dict(teacher_id=teacher.id,
                                room=teacher.section or "Α1",pc="Board1",first=False,lost=None,
                                token="0"*64,since="10:03",period=None,ends=None,asked=False,
                                credential=Teachers(messages).credential_revision(teacher.id))
                    page.show_tab("Εκπαιδευτικοί")
            if args.order != "none":
                show_order(window, args.order)
            if args.page == "security" and args.tab == "certificates":
                window.security_page.show_tab("Πιστοποιητικά")
            if args.page == "settings":
                window.settings_page.show_tab({"maintenance": "Συντήρηση",
                                               "appearance": "Εμφάνιση",
                                               "sounds": "Ήχοι"}.get(
                                                   args.tab, "Ενημερώσεις"))
            if args.screenshot:
                for _ in range(12):
                    app.processEvents()
                if args.chat_gallery:
                    from tools.chat_demo import manager_gallery
                    manager_gallery(window, args.chat_gallery)
                else:
                    window.grab().save(str(args.screenshot))
                print(f"Στιγμιότυπο: {args.screenshot}")
            else:
                print("Κλείστε το παράθυρο για τέλος· όλα τα δεδομένα επίδειξης σβήνονται.")
                app.exec()
            window.close()
            release_window(window)
            app.processEvents()
        finally:
            enrollment.stop()
    print("Τέλος: ο προσωρινός φάκελος σβήστηκε.")


if __name__ == "__main__":
    main()
