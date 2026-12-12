"""Φάση 5A: δέντρο έκδοσης Client και setup.exe (docs/phase5.md §4.1).

Τρέχει στον υπολογιστή του συντηρητή (internet για την embeddable Python και τα wheels):

    python tools/build_release.py [--version 1.0.0] [--no-setup] [--sign <κλειδί.pem>]

Αποτέλεσμα:
    dist/release/<έκδοση>/python/   embeddable Python x64 + site-packages (wheels win_amd64)
    dist/release/<έκδοση>/app/      client/ και shared/ (μόνο ό,τι χρειάζεται ο Client)
    dist/sch-intercom-client-<έκδοση>-setup.exe   (Inno Setup· παραλείπεται χωρίς ISCC)
    dist/sch-intercom-client-<έκδοση>.sicu        (με --sign: υπογεγραμμένη ενημέρωση, 5B1)

Η έκδοση είναι από προεπιλογή η shared/version.py. Το δέντρο φτιάχνεται και στο Linux
(--embed-zip, --no-setup) για τα tests· το setup.exe μόνο στα Windows με Inno Setup 7 ή 6.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from shared.version import APP_VERSION, parse_version  # noqa: E402
from tools import make_portable as mp  # noqa: E402

PACKAGES = ("client", "shared")
#: Εξαρτήσεις Client στα Windows (ένταση/εφαρμογές/media: docs/windows-audio-check.md·
#: PySide6-Essentials για το tray και το παράθυρο του Client, 5C1· miniaudio για τους ήχους
#: έναρξης/λήξης ανακοίνωσης, Ζωντανή ανακοίνωση Α1/Α2· numpy για το animation του
#: παραθύρου ανακοίνωσης, Α3).
REQUIREMENTS = ("sounddevice>=0.5,<1", "cryptography>=42", "miniaudio>=1.59", "numpy>=1.24", "Pillow>=10", "pycaw", "comtypes", "psutil",
                "winrt-runtime", "winrt-Windows.Media.Control", "winrt-Windows.Foundation",
                "winrt-Windows.Foundation.Collections", "PySide6-Essentials>=6.6,<7")
ISS = ROOT / "installer" / "sch-intercom-client.iss"
THIRD_PARTY_NAME = "THIRD-PARTY.txt"   # στη ρίζα του δέντρου έκδοσης (installer, .sicu)
ICON_NAME = "app.ico"   # στη ρίζα του δέντρου έκδοσης (installer: SetupIconFile, DisplayIcon)
#: Inno Setup 7 (τρέχουσα) ή 6· προτιμάται η νεότερη.
ISCC_CANDIDATES = tuple(
    rf"{base}\Inno Setup {major}\ISCC.exe"
    for major in (7, 6)
    for base in ("%ProgramFiles%", "%ProgramFiles(x86)%", r"%LOCALAPPDATA%\Programs"))


def code_files(root: Path = ROOT) -> list[Path]:
    """.py (και πόροι: εικονίδια shared/ui, ήχοι shared/sounds, λίστα και κείμενα αδειών
    τρίτων shared/third_party.json + shared/licenses) των πακέτων του Client."""
    found = []
    for package in PACKAGES:
        for path in sorted((root / package).rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            if path.suffix in (".py", ".svg", ".mp3", ".png", ".json", ".txt", ".ps1"):
                found.append(path.relative_to(root))
    return found


def install_packages(target: Path, python_version: str) -> None:
    major_minor = ".".join(python_version.split(".")[:2])
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--no-compile",
                    "--only-binary=:all:", "--platform", "win_amd64",
                    "--python-version", major_minor, "--implementation", "cp",
                    "--target", str(target), *REQUIREMENTS], check=True)


def build_tree(out_dir: Path, version: str, *, python_version: str,
               embed_zip: Path | None = None, root: Path = ROOT,
               install=install_packages, report=print) -> Path:
    parse_version(version)
    tree = Path(out_dir) / "release" / version
    if tree.exists():
        shutil.rmtree(tree)
    python_dir = tree / "python"
    if embed_zip is not None:
        report(f"Ενσωματωμένη Python από {embed_zip}")
        data = Path(embed_zip).read_bytes()
    else:
        found = mp.find_embed(python_version)
        report(f"Λήψη ενσωματωμένης Python {found} (x64) από python.org...")
        with urllib.request.urlopen(mp.embed_url(found), timeout=120) as response:
            data = response.read()
    mp.unpack_embed(data, python_dir)
    report("Λήψη πακέτων για Windows: " + ", ".join(REQUIREMENTS))
    install(python_dir / "Lib" / "site-packages", python_version)
    files = code_files(root)
    report(f"Αντιγραφή κώδικα Client ({len(files)} αρχεία)")
    for relative in files:
        destination = tree / "app" / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / relative, destination)
    stamp_version(tree / "app" / "shared" / "version.py", version)
    write_icon(tree / ICON_NAME, report=report)
    from shared.ui.installer_assets import write_assets
    write_assets(tree)
    (tree / "VERSION").write_text(version + "\n", encoding="ascii")
    write_third_party(tree / THIRD_PARTY_NAME)
    return tree


def write_third_party(target: Path) -> Path:
    """THIRD-PARTY.txt (αναφορές εικονιδίων, λογισμικό, πλήρη κείμενα αδειών) από τη λίστα
    shared/third_party.json· πηγές όπως το Flaticon ζητούν την αναφορά εκεί που διανέμεται η εφαρμογή."""
    from shared import third_party
    target.write_text(third_party.third_party_txt(third_party.CLIENT), encoding="utf-8")
    return target


def write_icon(target: Path, *, report=print) -> Path | None:
    """app.ico από το app_icon.svg: εικονίδιο του setup.exe και στις «Εφαρμογές» των Windows."""
    from shared.ui.offscreen import use_offscreen
    use_offscreen()
    try:
        from shared.ui.ico import write_ico
        return write_ico(target)
    except ImportError as exc:      # χωρίς PySide6 το setup βγαίνει χωρίς δικό του εικονίδιο
        report(f"ΠΡΟΣΟΧΗ: χωρίς {ICON_NAME} ({exc}); εγκαταστήστε το PySide6 (.[gui])")
        return None


def stamp_version(path: Path, version: str) -> None:
    """Η έκδοση του build και στο αντίγραφο του shared/version.py μέσα στο πακέτο
    (το αρχείο του repository δεν αλλάζει)."""
    if not path.exists():
        return
    text = path.read_text(encoding="utf-8")
    new, count = re.subn(r'^APP_VERSION = "[^"]*"$', f'APP_VERSION = "{version}"', text, count=1,
                         flags=re.MULTILINE)
    if count != 1:
        raise RuntimeError(f"Δεν βρέθηκε APP_VERSION στο {path}")
    path.write_text(new, encoding="utf-8")


def find_iscc(explicit: str | None = None) -> Path | None:
    if explicit:
        return Path(explicit) if Path(explicit).exists() else None
    found = shutil.which("ISCC") or shutil.which("iscc")
    if found:
        return Path(found)
    for candidate in ISCC_CANDIDATES:
        path = Path(os.path.expandvars(candidate))
        if "%" not in str(path) and path.exists():
            return path
    return None


def iscc_command(iscc: Path, tree: Path, version: str, out_dir: Path) -> list[str]:
    if not (ROOT / 'installer' / 'Greek.isl').is_file():
        raise FileNotFoundError('Λείπει το installer/Greek.isl')
    from tools.network_commands import generate
    generate(ROOT)
    return [str(iscc), f"/DAppVersion={version}", f"/DSourceDir={tree.resolve()}",
            f"/O{Path(out_dir).resolve()}", f"/Fsch-intercom-client-{version}-setup", str(ISS)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Έκδοση Client: δέντρο αρχείων και setup.exe")
    parser.add_argument("--version", default=APP_VERSION, help=f"Έκδοση (προεπιλογή {APP_VERSION})")
    parser.add_argument("--python-version", default=platform.python_version())
    parser.add_argument("--embed-zip", type=Path, help="Τοπικό python-3.x.y-embed-amd64.zip")
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--iscc", default=None, help="Διαδρομή ISCC.exe (Inno Setup 7 ή 6)")
    parser.add_argument("--no-setup", action="store_true", help="Μόνο το δέντρο, χωρίς setup.exe")
    parser.add_argument("--sign", type=Path, default=None, metavar="ΚΛΕΙΔΙ.pem",
                        help="Και υπογεγραμμένο πακέτο ενημέρωσης .sicu (5B1)")
    parser.add_argument("--passphrase-env", default=None, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        parse_version(args.version)
    except ValueError as exc:
        parser.error(str(exc))
    passphrase = None
    if args.sign is not None:
        from tools import release_sign
        if not args.sign.exists():
            parser.error(f"Δεν βρέθηκε το κλειδί: {args.sign}")
        passphrase = release_sign.ask_passphrase(args.passphrase_env)   # πριν από το build
    tree = build_tree(args.out, args.version, python_version=args.python_version,
                      embed_zip=args.embed_zip)
    print(f"Δέντρο έκδοσης: {tree}", flush=True)
    if args.sign is not None:
        release_sign.sign_tree(tree, args.sign, args.out, passphrase=passphrase,
                               version=args.version)
    if args.no_setup:
        return 0
    iscc = find_iscc(args.iscc)
    if iscc is None:
        print("Δεν βρέθηκε το Inno Setup 7 ή 6 (ISCC.exe)· δεν φτιάχτηκε setup.exe. "
              "Εγκαταστήστε το από https://jrsoftware.org/isdl.php ή δώστε --iscc.", flush=True)
        return 2
    subprocess.run(iscc_command(iscc, tree, args.version, args.out), check=True)
    setup = Path(args.out) / f"sch-intercom-client-{args.version}-setup.exe"
    print(f"Έτοιμο: {setup} ({setup.stat().st_size / 1_000_000:.1f} MB)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
