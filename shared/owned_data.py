"""Περιορισμένη διαγραφή δεδομένων: ποτέ ολόκληρος ο κοινός φάκελος ή backup."""
from pathlib import Path

CLIENT_FILES = frozenset(('client.json', 'client-settings.json', 'manager-ca.pem',
    'manager-pin.json', 'registry-seen.json', 'client-hints.json', 'history.jsonl',
    'change-request.json', 'change-inbox.json', 'volume-recovery.json', 'announcement-volume.json', 'client-stop.json'))
CLIENT_DIRS = frozenset(('credentials',))
MANAGER_FILES = frozenset(('clients-registry.json', 'clients-last-seen.json', 'director.id',
    'director-gui.json', 'room-order.json', 'install-code.json', 'manager-state.json',
    'registry-export.json', 'registry-merges.log', 'change-requests.json', 'auto-approvals.json',
    'manager-control.json', 'manager-control-result.json', 'manager-runtime.json',
    'last-backup.json', 'last-restore.json', 'restore-journal.json', 'enrollment-pending.json'))
MANAGER_DIRS = frozenset(('tls', 'updates', 'media'))


def owned_paths(base: Path, role: str) -> list[Path]:
    base = Path(base)
    if role not in ('manager', 'client'):
        raise ValueError('Άγνωστη εφαρμογή')
    names = (MANAGER_FILES | MANAGER_DIRS if role == 'manager' else CLIENT_FILES | CLIENT_DIRS)
    other = base / ('client.json' if role == 'manager' else 'clients-registry.json')
    other_identity = (base / 'credentials' if role == 'manager' else base / 'tls')
    # Παλαιές εκδόσεις μοιράζονται sounds/scenarios. Διατηρούνται όταν υπάρχει άλλος ρόλος.
    if not other.exists() and not other_identity.exists():
        names = names | {'sounds', 'scenarios'}
    paths = [base / n for n in sorted(names)]
    if role == 'manager':
        paths.append(base / 'logs' / 'announcements.jsonl')
    return paths


def purge_owned(base: Path, role: str) -> None:
    base = Path(base)
    if base.resolve() in (Path.home().resolve(), Path(base.resolve().anchor)) or len(base.resolve().parts) < 3:
        raise ValueError(f'Δεν διαγράφεται ο φάκελος {base}')
    # Έλεγχος πριν από οποιαδήποτε διαγραφή: ποτέ junction/symlink προς ξένα δεδομένα.
    for path in owned_paths(base, role):
        if path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction()):
            continue
        if path.resolve().is_relative_to(base.resolve()):
            if path.is_dir():
                # Δεν ακολουθούμε συνδέσμους μέσα σε δέντρο ούτε διαγράφουμε backup.
                def remove_tree(folder):
                    for child in folder.iterdir():
                        if child.is_symlink() or (hasattr(child, 'is_junction') and child.is_junction()):
                            continue
                        if child.is_dir():
                            remove_tree(child)
                            try: child.rmdir()
                            except OSError: pass
                        elif child.suffix.lower() not in ('.sicb', '.sib'):
                            child.unlink()
                remove_tree(path)
                try: path.rmdir()
                except OSError: pass
            elif path.exists():
                path.unlink()
    try: base.rmdir()
    except OSError: pass
