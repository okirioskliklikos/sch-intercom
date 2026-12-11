"""Λειτουργίες εγκατάστασης Manager χωρίς Qt. Εκτελούνται ως ο αρχικός χρήστης."""
from __future__ import annotations
import argparse
import json
import os
import re
from pathlib import Path
import shutil
import sys
import time
import uuid
from client.install_paths import atomic_write_json
from director.backup import BackupLocked, manager_lock, ensure_no_interrupted_restore
from shared.install_code import InstallCodeStore
from shared.owned_data import owned_paths, purge_owned


def default_data() -> Path:
    return Path.home() / '.school-intercom'


def find_tls(data: Path) -> tuple[Path, Path]:
    folder = Path(data) / 'tls'
    found = {'cert': [], 'key': []}
    for path in sorted(folder.glob('*')):
        if not path.is_file() or path.stat().st_size > 65536:
            continue
        content = path.read_bytes()
        if b'PRIVATE KEY-----' in content: found['key'].append(path)
        elif b'-----BEGIN CERTIFICATE-----' in content: found['cert'].append(path)
    if len(found['cert']) != 1 or len(found['key']) != 1:
        raise ValueError('Δεν βρέθηκε μοναδικό ζεύγος TLS. Επαναφέρετε από backup.')
    cert, key = found['cert'][0], found['key'][0]
    from shared.transport_security import server_context
    server_context(cert, key)  # και DPAPI/αντιστοίχιση κλειδιού
    return cert, key


def initialize(data: Path) -> str:
    data = Path(data)
    with manager_lock(data):
        ensure_no_interrupted_restore(data)
        folder = data / 'tls'
        if not folder.exists() or not any(folder.iterdir()):
            # Υπάρχον μητρώο/κωδικός χωρίς TLS δεν είναι καθαρή εγκατάσταση.
            if (data / 'clients-registry.json').exists() or (data / 'install-code.json').exists():
                raise ValueError('Λείπει η ταυτότητα TLS της υπάρχουσας εγκατάστασης.')
            from director.tls_identity import create_director_identity
            create_director_identity(folder / 'director-tls.crt', folder / 'director-tls.key')
        find_tls(data)
        return InstallCodeStore(data / 'install-code.json').code()


def settings(data: Path, autostart: bool) -> None:
    if autostart:
        path = Path(data) / 'director-gui.json'
        try: value = json.loads(path.read_text(encoding='utf-8'))
        except FileNotFoundError: value = {}
        if not isinstance(value, dict): raise ValueError('Μη έγκυρες ρυθμίσεις Manager')
        value['close_to_tray'] = True
        atomic_write_json(path, value)


def is_running(data: Path) -> bool:
    try:
        with manager_lock(data): pass
        return False
    except BackupLocked:
        return True


def request(data: Path, action: str) -> str:
    if not is_running(data): return 'stopped'
    try:
        endpoint = json.loads((Path(data) / 'manager-runtime.json').read_text(encoding='utf-8'))
        pid, session = int(endpoint['pid']), str(endpoint['session'])
    except (OSError, ValueError, KeyError, TypeError): return 'unavailable'
    token = str(uuid.uuid4())
    atomic_write_json(Path(data) / 'manager-control.json',
                      {'token': token, 'action': action, 'created': time.time(), 'pid': pid, 'session': session})
    return token


def wait_stop(data: Path, timeout: float = 15) -> bool:
    token = request(data, 'stop')
    if token == 'stopped': return True
    if token == 'unavailable': return False
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not is_running(data): return True
        try:
            reply = json.loads((Path(data) / 'manager-control-result.json').read_text(encoding='utf-8'))
            if reply.get('token') == token and reply.get('state') == 'busy': break
        except (OSError, ValueError, AttributeError): pass
        time.sleep(.1)
    # Δεν αφήνουμε εκπρόθεσμο αίτημα να κλείσει εφαρμογή αφού ακυρώθηκε το setup.
    try:
        path = Path(data) / 'manager-control.json'
        if json.loads(path.read_text())['token'] == token: path.unlink(missing_ok=True)
    except (OSError, ValueError, KeyError): pass
    return False


def local_snapshot(data: Path, target: Path) -> None:
    """Τοπικό αντίγραφο με ήδη DPAPI κρυπτογραφημένα κλειδιά, χωρίς plaintext."""
    target = Path(target)
    if target.exists(): raise FileExistsError(target)
    target.mkdir(parents=True, mode=0o700)
    sources = set(owned_paths(data, 'manager')) | {Path(data) / 'sounds', Path(data) / 'scenarios'}
    try:
        for source in sorted(sources):
            if source.is_symlink() or not source.exists(): continue
            dest = target / source.relative_to(data)
            dest.parent.mkdir(parents=True, exist_ok=True)
            if source.is_dir(): shutil.copytree(source, dest, symlinks=True)
            else: shutil.copy2(source, dest)
    except OSError:
        shutil.rmtree(target, ignore_errors=True)
        raise
    # Μόνο οι κατάλογοι που δημιουργεί ο οδηγός· ποτέ άσχετα αρχεία/σύνδεσμοι.
    if target.parent.name == 'pre-update' and re.fullmatch(r'\d{8}-\d{6}-\d{3}', target.name):
        snapshots = sorted((p for p in target.parent.iterdir()
            if re.fullmatch(r'\d{8}-\d{6}-\d{3}', p.name) and p.is_dir()
            and not p.is_symlink() and not (hasattr(p, 'is_junction') and p.is_junction())),
            key=lambda p: p.name, reverse=True)
        for old in snapshots[2:]:
            shutil.rmtree(old)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='School Intercom Manager — εγκατάσταση')
    parser.add_argument('--data-dir', type=Path, default=default_data())
    parser.add_argument('action', choices=('initialize', 'stop', 'status', 'purge', 'snapshot', 'configure'))
    parser.add_argument('--yes', action='store_true')
    parser.add_argument('--autostart', action='store_true')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args(argv)
    try:
        if args.action == 'initialize':
            code = initialize(args.data_dir)
            if args.out is None: raise ValueError('Απαιτείται προστατευμένο αρχείο εξόδου')
            # Ο κωδικός δεν περνά από stdout/log/command line. Το setup σβήνει το αρχείο αμέσως.
            from shared.device_identity import _write_secret
            _write_secret(args.out, code.encode('ascii'))
        elif args.action == 'stop':
            return 0 if wait_stop(args.data_dir) else 4
        elif args.action == 'status': return 0 if is_running(args.data_dir) else 3
        elif args.action == 'configure': settings(args.data_dir, args.autostart)
        elif args.action == 'purge':
            if not args.yes: raise ValueError('Απαιτείται --yes')
            with manager_lock(args.data_dir): purge_owned(args.data_dir, 'manager')
        elif args.action == 'snapshot':
            if args.out is None: raise ValueError('Απαιτείται --out')
            with manager_lock(args.data_dir): local_snapshot(args.data_dir, args.out)
        return 0
    except (OSError, ValueError, BackupLocked) as exc:
        print(f'Σφάλμα Manager: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
