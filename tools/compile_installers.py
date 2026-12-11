"""Μεταγλώττιση πραγματικών .iss με μικρό dummy payload· δεν εκτελεί setup/UAC."""
from pathlib import Path
import subprocess
import tempfile
import sys
import os

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    from tools.build_release import find_iscc, write_icon
    compiler=find_iscc(sys.argv[1] if len(sys.argv)>1 else None)
    if compiler is None:raise SystemExit('Δεν βρέθηκε ISCC')
    if not (ROOT/'installer/Greek.isl').exists():raise SystemExit('Λείπει το Greek.isl')
    from tools.network_commands import generate
    generate(ROOT)
    with tempfile.TemporaryDirectory() as work:
        tree=Path(work)/'payload';tree.mkdir()
        for name in ('python/python.exe','python/pythonw.exe','app/dummy.py','VERSION'):
            path=tree/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'compile-only')
        write_icon(tree/'app.ico')
        from shared.ui.installer_assets import write_assets
        write_assets(tree)
        failures = []
        for role in ('client','manager'):
            result = subprocess.run([str(compiler),'/DAppVersion=1.0.0',f'/DSourceDir={tree}',f'/O{work}',
                            str(ROOT/f'installer/sch-intercom-{role}.iss')])
            if result.returncode:
                failures.append(role)
                continue
            print(f'PASS: μεταγλώττιση {role}',flush=True)
            if role == 'manager' and os.environ.get('SCH_CAPTURE_INSTALLER'):
                from tools.installer_screenshots import capture
                setup = Path(work)/'sch-intercom-manager-1.0.0.exe'
                shots = Path(os.environ['SCH_CAPTURE_INSTALLER'])
                capture(setup, shots)
                import winreg
                key_name = r'Software\Microsoft\Windows\CurrentVersion\Uninstall\{A7318339-CB37-40AF-B710-D87D40B3500A}_is1'
                try:
                    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_name): pass
                    has_existing = True
                except FileNotFoundError: has_existing = False
                if not has_existing:
                    fake = Path(work)/'existing'; fake.mkdir()
                    (fake/'unins000.exe').write_bytes(b'compile-only')
                    try:
                        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_name) as key:
                            winreg.SetValueEx(key, 'Inno Setup: App Path', 0, winreg.REG_SZ, str(fake))
                            winreg.SetValueEx(key, 'DisplayVersion', 0, winreg.REG_SZ, '1.0.0')
                        capture(setup, shots/'existing')
                    finally:
                        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_name)
        if failures: raise SystemExit('FAIL μεταγλώττισης: ' + ', '.join(failures))
    print('ΣΥΝΟΛΟ 2/2 PASS (μόνο μεταγλώττιση)')

if __name__=='__main__':main()
