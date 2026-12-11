"""Εγκατεστημένος Manager: σταθερή Python, αυτόματος εντοπισμός TLS, ένα GUI."""
from pathlib import Path
import argparse
import os
import sys
from director.installed import default_data, find_tls, is_running, request


def main(argv=None):
    parser = argparse.ArgumentParser(description='School Intercom Manager')
    parser.add_argument('--data-dir', type=Path, default=default_data())
    parser.add_argument('--tray', action='store_true', help='Εκκίνηση στην περιοχή ειδοποιήσεων')
    args, extra = parser.parse_known_args(argv)
    if is_running(args.data_dir):
        if not args.tray: request(args.data_dir, 'show')
        return 0
    cert, key = find_tls(args.data_dir)
    command = ['director.main', '--gui', '--tls-cert', str(cert), '--tls-key', str(key),
               '--registry-file', str(args.data_dir / 'clients-registry.json'),
               '--director-id-file', str(args.data_dir / 'director.id')]
    if args.tray: command.append('--tray')
    sys.argv = command + extra
    from director.main import main as run
    run()
    return 0


if __name__ == '__main__':
    # pythonw έχει stdout/stderr None. Περιστρεφόμενο log, ποτέ κωδικός εγκατάστασης.
    if sys.stdout is None or sys.stderr is None:
        import logging
        from logging.handlers import RotatingFileHandler
        folder = Path(__file__).resolve().parents[2] / 'logs'
        folder.mkdir(exist_ok=True)
        handler = RotatingFileHandler(folder / 'manager.log', maxBytes=1_000_000, backupCount=5,
                                      encoding='utf-8')
        class Output:
            def write(self, value):
                if value.strip(): handler.emit(logging.LogRecord('manager', 20, '', 0, value.rstrip(), (), None))
            def flush(self): handler.flush()
        sys.stdout = sys.stderr = Output()
    try: raise SystemExit(main())
    except (OSError, ValueError) as exc:
        if os.name == 'nt':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, str(exc), 'School Intercom Manager', 0x10)
        else: raise
