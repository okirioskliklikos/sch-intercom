"""Δέντρο και setup Manager, έλεγχος με την Python του πακέτου πριν δημοσιευθεί."""
from __future__ import annotations
import argparse
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
from tools import build_release as br, client_build_check as cc
from shared.version import APP_VERSION


def build_tree(out: Path, version: str, client_tree: Path) -> Path:
    tree = Path(out) / 'manager-release' / version
    if tree.exists(): shutil.rmtree(tree)
    tree.mkdir(parents=True)
    shutil.copytree(client_tree / 'python', tree / 'python')
    # Κοινές εξαρτήσεις/πόροι. Ο Manager εισάγει κοινές βοηθητικές λειτουργίες Client.
    shutil.copytree(client_tree / 'app', tree / 'app')
    for path in (ROOT / 'director').rglob('*'):
        if path.is_file() and '__pycache__' not in path.parts and path.suffix in ('.py', '.json', '.png', '.svg'):
            dest = tree / 'app' / path.relative_to(ROOT)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)
    for name in ('app.ico', 'VERSION'):
        if (client_tree / name).exists(): shutil.copy2(client_tree / name, tree / name)
    from shared import third_party
    (tree / 'THIRD-PARTY.txt').write_text(third_party.third_party_txt(third_party.DIRECTOR), encoding='utf-8')
    from shared.ui.offscreen import use_offscreen
    use_offscreen()
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication([])
    from shared.ui.installer_assets import write_assets
    write_assets(tree)
    return tree


def check_tree(tree: Path, *, python: Path | None = None):
    python = python or tree / 'python' / 'python.exe'
    names = cc.app_modules(tree)
    result, output = cc.run_probe(python, cc.IMPORT_PROBE, tree, *names, *cc.QT_MODULES,
                                  *(name for name, _ in cc.DEPENDENCIES))
    bad = cc.failed_imports(result, output)
    if bad: raise RuntimeError(bad)
    process = subprocess.run([str(python), '-m', 'director.launcher', '--help'],
        cwd=tree / 'app', capture_output=True, timeout=60)
    if process.returncode: raise RuntimeError('Ο launcher Manager δεν ξεκινά από το πακέτο')


def main(argv=None):
    p=argparse.ArgumentParser(description='Πακέτο Manager με αυτόματο έλεγχο')
    p.add_argument('--version', default=APP_VERSION);p.add_argument('--out',type=Path, default=ROOT/'dist')
    p.add_argument('--client-tree',type=Path);p.add_argument('--iscc');p.add_argument('--no-setup',action='store_true')
    a=p.parse_args(argv)
    try:
        if not (ROOT/'installer/Greek.isl').is_file(): raise FileNotFoundError('Λείπει το Greek.isl')
        client=a.client_tree or a.out/'release'/a.version
        tree=build_tree(a.out,a.version,client); print('PASS 1/3: δέντρο Manager',flush=True)
        check_tree(tree);print('PASS 2/3: εξαρτήσεις και modules στην Python του πακέτου',flush=True)
        if not a.no_setup:
            iscc=br.find_iscc(a.iscc)
            if iscc is None: raise FileNotFoundError('Δεν βρέθηκε ISCC')
            from tools.network_commands import generate
            generate(ROOT)
            subprocess.run([str(iscc),f'/DAppVersion={a.version}',f'/DSourceDir={tree.resolve()}',
                f'/O{a.out.resolve()}',str(ROOT/'installer/sch-intercom-manager.iss')],check=True)
        print('PASS 3/3: πακέτο Manager\nΣΥΝΟΛΟ 3/3 PASS',flush=True)
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f'FAIL: {exc}\nΣΥΝΟΛΟ: αποτυχία build Manager',flush=True);return 1

if __name__=='__main__': raise SystemExit(main())
