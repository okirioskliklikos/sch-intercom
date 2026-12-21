"""4.4 βήμα 2: φορητό zip του βοηθού δοκιμής για υπολογιστές Client χωρίς εγκατάσταση.

Με ``--graphics`` (βήμα 6 των κινούμενων εικόνων, docs/scenarios.md §3.7) φτιάχνει το
``dist/sch-intercom-grafika.zip``: επιπλέον PySide6 και PyAV/FFmpeg, όλα τα αρχεία των
πακέτων (και tests, για τα δείγματα ήχου), τα δείγματα κινούμενων εικόνων ``samples/``
(φτιάχνονται εδώ, ώστε το σχολικό PC να μην κωδικοποιεί) και ``run-grafika.bat``.

Με ``--player`` (μέτρηση player για σενάρια MP3/MP4, PR 147) φτιάχνει το
``dist/sch-intercom-player.zip``: όπως το ``--graphics`` και PySide6-Addons (QtMultimedia),
το δοκιμαστικό MP4 στο ``samples/`` και ``run-player.bat``.

Τρέχει στον υπολογιστή του χρήστη (με internet) και φτιάχνει το
``dist/sch-intercom-client.zip``:

    python/        ενσωματωμένη Python για Windows (embeddable, x64)
      Lib/site-packages/   sounddevice, cryptography, pycaw (wheels για win_amd64)
    app/           client, shared, director, tools (μόνο .py)
    run-client.bat διπλό κλικ: τρέχει τον βοηθό της δοκιμής 4.4
    README.txt     οδηγίες (ελληνικά, UTF-8)

Στο σχολικό PC: αποσυμπίεση οπουδήποτε, διπλό κλικ στο run-client.bat. Δεν χρειάζεται
εγκατάσταση, admin ή internet. Ο βοηθός συνδέεται μόνο προς τα έξω (καμία ερώτηση firewall).

Τα wheels κατεβαίνουν για Windows από οποιοδήποτε λειτουργικό (pip --platform), άρα
το script δοκιμάζεται και στο Linux με ``--embed-zip`` (τοπικό αρχείο).
"""
from __future__ import annotations

import argparse
import io
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ("client", "shared", "director", "tools")
REQUIREMENTS = ("sounddevice>=0.5,<1", "cryptography>=42", "miniaudio>=1.59", "numpy>=1.24", "pycaw")
#: --graphics: + Qt και FFmpeg (το wheel του PyPI είναι build GPL· μόνο για δοκιμές, όπως στην
#: ανάπτυξη, docs/scenarios.md §3.2).
GRAPHICS_REQUIREMENTS = REQUIREMENTS + ("PySide6-Essentials>=6.6,<7", "av>=19")
GRAPHICS_PACKAGES = PACKAGES + ("tests",)
GRAPHICS_ZIP = "sch-intercom-grafika.zip"
GRAPHICS_FOLDER = "sch-intercom-grafika"
#: --player: + QtMultimedia (ίδια έκδοση με το Essentials· το pip τα ταιριάζει).
PLAYER_REQUIREMENTS = GRAPHICS_REQUIREMENTS + ("PySide6-Addons>=6.6,<7",)
PLAYER_ZIP = "sch-intercom-player.zip"
PLAYER_FOLDER = "sch-intercom-player"
EMBED_URL = "https://www.python.org/ftp/python/{version}/python-{version}-embed-amd64.zip"
ZIP_NAME = "sch-intercom-client.zip"
FOLDER = "sch-intercom-client"

#: Μόνο ASCII: το cmd διαβάζει το .bat με την κωδικοσελίδα OEM.
RUN_CLIENT_BAT = r"""@echo off
rem sch-intercom 4.4: network test helper (Client). Double click, or: run-client.bat --director-host IP
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1
"%~dp0python\python.exe" "%~dp0app\tools\network_live_test.py" client %*
echo.
pause
"""

#: Μόνο ASCII. "%~dp0." και όχι "%~dp0": το τελικό \" θα «έτρωγε» το εισαγωγικό.
RUN_GRAFIKA_BAT = r"""@echo off
rem sch-intercom: graphics measurements on this PC (step 6). Double click. About 8 minutes.
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1
"%~dp0python\python.exe" "%~dp0app\tools\school_graphics_test.py" --samples "%~dp0samples" --report-dir "%~dp0." %*
echo.
pause
"""

#: Μόνο ASCII.
RUN_PLAYER_BAT = r"""@echo off
rem sch-intercom: scenario player measurement (QtMultimedia vs PyAV). Double click. About 7 minutes.
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
set PYTHONUNBUFFERED=1
"%~dp0python\python.exe" "%~dp0app\tools\player_bench.py" --samples "%~dp0samples" --report-dir "%~dp0." %*
echo.
pause
"""

README_PLAYER = """sch-intercom: μέτρηση player για σενάρια MP3/MP4 σε αυτόν τον υπολογιστή

1. Αποσυμπιέστε τον φάκελο οπουδήποτε (π.χ. στην Επιφάνεια εργασίας).
2. Κλείστε άλλα προγράμματα και βάλτε τα ηχεία σε χαμηλή ένταση.
3. Διπλό κλικ στο run-player.bat. Διαρκεί περίπου 7 λεπτά.
   Ένα βίντεο παίζει αρκετές φορές σε μεγάλο παράθυρο και ακούγονται σύντομα «μπιπ».
   Μην πατάτε τίποτα.
4. Στο τέλος, δίπλα στο run-player.bat, υπάρχουν τα αρχεία
   player-<υπολογιστής>-<ημερομηνία>.txt και .json. Στείλτε τα και τα δύο.

Δεν χρειάζεται εγκατάσταση, δικαιώματα διαχειριστή ή internet.
Για αφαίρεση: διαγραφή του φακέλου.
"""

README_GRAFIKA = """sch-intercom: μετρήσεις γραφικών σε αυτόν τον υπολογιστή (βήμα 6)

1. Αποσυμπιέστε τον φάκελο οπουδήποτε (π.χ. στην Επιφάνεια εργασίας).
2. Κλείστε άλλα προγράμματα και βάλτε τα ηχεία σε χαμηλή ένταση.
3. Διπλό κλικ στο run-grafika.bat. Διαρκεί περίπου 8 λεπτά.
   Ανοίγουν παράθυρα ανακοίνωσης και σεναρίου και ακούγονται ήχοι.
   Μην πατάτε τίποτα μέχρι την ερώτηση στο τέλος (y/n).
4. Στο τέλος, δίπλα στο run-grafika.bat, υπάρχουν τα αρχεία
   grafika-<υπολογιστής>-<ημερομηνία>.txt και .json. Στείλτε τα και τα δύο.

Μπορεί να τρέξει σε όσους υπολογιστές θέλετε. Δεν χρειάζεται εγκατάσταση, δικαιώματα
διαχειριστή ή internet. Όλα τρέχουν μόνο μέσα σε αυτόν τον υπολογιστή (127.0.0.1) και
τα προσωρινά αρχεία σβήνονται στο τέλος. Για αφαίρεση: διαγραφή του φακέλου.
"""

README = """sch-intercom: φορητός βοηθός για τη δοκιμή δικτύου 4.4 (Client)

1. Αποσυμπιέστε τον φάκελο οπουδήποτε (π.χ. στην Επιφάνεια εργασίας).
2. Στον υπολογιστή του Director ξεκινήστε πρώτα τη δοκιμή:
   powershell -ExecutionPolicy Bypass -File tools\\network_live_test.ps1 -Role director -Clients 2
3. Εδώ: διπλό κλικ στο run-client.bat.
   Αν δεν βρεθεί ο Director σε ~10 s, θα ζητηθεί η IP του (τη δείχνει ο Director
   στην αρχή). Ή απευθείας: run-client.bat --director-host 192.168.x.y
4. Αφήστε τα ηχεία ανοιχτά. Η δοκιμή διαρκεί ~12 λεπτά· όλα τα αποτελέσματα
   εμφανίζονται στον Director.

Δεν χρειάζεται εγκατάσταση, δικαιώματα διαχειριστή ή internet. Ο βοηθός μόνο
συνδέεται προς τον Director. Τα προσωρινά κλειδιά δοκιμής σβήνονται στο τέλος.
Για αφαίρεση: διαγραφή του φακέλου.
"""


def embed_url(version: str) -> str:
    return EMBED_URL.format(version=version)


def candidate_versions(version: str) -> list[str]:
    """Η ίδια έκδοση και οι προηγούμενες του ίδιου κλάδου (π.χ. 3.13.17 → … → 3.13.0).

    Οι εκδόσεις «μόνο ασφάλειας» δεν έχουν embeddable zip· τα wheels cp313 ταιριάζουν
    σε κάθε 3.13.x, άρα αρκεί η νεότερη που υπάρχει.
    """
    major, minor, micro = (int(part) for part in version.split(".")[:3])
    return [f"{major}.{minor}.{patch}" for patch in range(micro, -1, -1)]


def url_exists(url: str) -> bool:
    request = urllib.request.Request(url, method="HEAD")
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status == 200
    except urllib.error.HTTPError:
        return False


def find_embed(version: str, exists=url_exists) -> str:
    for candidate in candidate_versions(version):
        if exists(embed_url(candidate)):
            return candidate
    raise SystemExit(f"Δεν βρέθηκε embeddable Python για {version} ή παλιότερη 3.x.y "
                     "στο python.org· δώστε --python-version ή --embed-zip")


def patch_pth(text: str) -> str:
    """python3XX._pth: + site-packages, + ../app, ενεργό το import site."""
    lines = [line.strip() for line in text.splitlines()
             if line.strip() and not line.strip().startswith("# ")]
    lines = [line for line in lines if line.lstrip("#").strip() != "import site"]
    for extra in ("Lib\\site-packages", "..\\app"):
        if extra not in lines:
            lines.append(extra)
    lines.append("import site")
    return "\n".join(lines) + "\n"


def code_files(root: Path = ROOT, *, graphics: bool = False) -> list[Path]:
    """Αρχεία .py (και .ps1/.sh των tools) των πακέτων, χωρίς tests και cache.
    ``graphics``: όλα τα αρχεία (εικονίδια, γραμματοσειρές του GUI) και τα tests."""
    found = []
    for package in GRAPHICS_PACKAGES if graphics else PACKAGES:
        for path in sorted((root / package).rglob("*")):
            if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
                continue
            if graphics or path.suffix == ".py" \
                    or (package == "tools" and path.suffix in (".ps1", ".sh")) \
                    or (package == "shared" and path.suffix == ".mp3"):
                found.append(path.relative_to(root))
    return found


def install_packages(target: Path, python_version: str,
                     requirements: tuple[str, ...] = REQUIREMENTS) -> None:
    major_minor = ".".join(python_version.split(".")[:2])
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--no-compile",
                    "--only-binary=:all:", "--platform", "win_amd64",
                    "--python-version", major_minor, "--implementation", "cp",
                    "--target", str(target), *requirements], check=True)


def make_samples(folder: Path, extra: list[Path], report=print) -> None:
    """Δείγματα κινούμενων εικόνων (tools/school_graphics_samples) + πραγματικά αρχεία."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from tools import school_graphics_samples as samples
    samples.ensure(folder, report=report)
    for path in extra:
        shutil.copy2(path, folder / Path(path).name)


PLAYER_SAMPLE = "player-1080p30-h264-aac.mp4"
PLAYER_SMALL = "player-720p30-h264-aac.mp4"


def make_player_sample(folder: Path, report=print) -> Path:
    """Το δοκιμαστικό MP4 του tools/player_bench (μία φορά, ώστε το σχολικό PC να μην κωδικοποιεί)."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from tools import player_bench
    # εφεδρικό 720p, αν ο Client δεν βρει encoder για το αντίγραφο
    player_bench.make_sample(folder / PLAYER_SMALL, size=player_bench.SMALL_SIZE, report=report)
    return player_bench.make_sample(folder / PLAYER_SAMPLE, report=report)


def unpack_embed(data: bytes, target: Path) -> None:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        archive.extractall(target)
    pth = sorted(target.glob("python3*._pth"))
    if not pth:
        raise SystemExit("Το embeddable zip δεν έχει αρχείο python3XX._pth")
    pth[0].write_text(patch_pth(pth[0].read_text(encoding="utf-8")), encoding="utf-8")


def build(out_dir: Path, *, python_version: str, embed_zip: Path | None = None,
          root: Path = ROOT, report=print, graphics: bool = False,
          samples: list[Path] | None = None, samples_cache: Path | None = None,
          player: bool = False) -> Path:
    """``graphics``: το zip των μετρήσεων γραφικών· ``samples``: επιπλέον πραγματικά GIF/WebM·
    ``samples_cache``: φάκελος όπου κρατιούνται τα δείγματα για το επόμενο build."""
    out_dir.mkdir(parents=True, exist_ok=True)
    if player:
        graphics = True                     # ίδιο πακετάρισμα (όλα τα αρχεία, tests)
        requirements, folder, zip_name = PLAYER_REQUIREMENTS, PLAYER_FOLDER, PLAYER_ZIP
    elif graphics:
        requirements, folder, zip_name = GRAPHICS_REQUIREMENTS, GRAPHICS_FOLDER, GRAPHICS_ZIP
    else:
        requirements, folder, zip_name = REQUIREMENTS, FOLDER, ZIP_NAME
    with tempfile.TemporaryDirectory(dir=out_dir) as work:
        stage = Path(work) / folder
        python_dir = stage / "python"
        if embed_zip is not None:
            report(f"Ενσωματωμένη Python από {embed_zip}")
            data = Path(embed_zip).read_bytes()
        else:
            version = find_embed(python_version)
            report(f"Λήψη ενσωματωμένης Python {version} (x64) από python.org...")
            with urllib.request.urlopen(embed_url(version), timeout=120) as response:
                data = response.read()
        unpack_embed(data, python_dir)
        report("Λήψη πακέτων για Windows: " + ", ".join(requirements))
        if graphics:
            install_packages(python_dir / "Lib" / "site-packages", python_version, requirements)
        else:
            install_packages(python_dir / "Lib" / "site-packages", python_version)
        files = code_files(root, graphics=graphics)
        report(f"Αντιγραφή κώδικα ({len(files)} αρχεία)")
        for relative in files:
            destination = stage / "app" / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / relative, destination)
        if player:
            cache = samples_cache or (out_dir / "samples")
            make_player_sample(cache, report=report)
            (stage / "samples").mkdir(parents=True, exist_ok=True)
            for name in (PLAYER_SAMPLE, PLAYER_SMALL):
                shutil.copy2(cache / name, stage / "samples" / name)
            for path in samples or []:
                shutil.copy2(path, stage / "samples" / Path(path).name)
            bat_name, bat, readme = "run-player.bat", RUN_PLAYER_BAT, README_PLAYER
        elif graphics:
            cache = samples_cache or (out_dir / "samples")
            make_samples(cache, [], report=report)
            shutil.copytree(cache, stage / "samples",
                            ignore=shutil.ignore_patterns("*.part"))
            for path in samples or []:
                shutil.copy2(path, stage / "samples" / Path(path).name)
            bat_name, bat, readme = "run-grafika.bat", RUN_GRAFIKA_BAT, README_GRAFIKA
        else:
            bat_name, bat, readme = "run-client.bat", RUN_CLIENT_BAT, README
        (stage / bat_name).write_bytes(bat.replace("\n", "\r\n").encode("utf-8"))
        (stage / "README.txt").write_bytes(
            b"\xef\xbb\xbf" + readme.replace("\n", "\r\n").encode("utf-8"))
        result = out_dir / zip_name
        if result.exists():
            result.unlink()
        with zipfile.ZipFile(result, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(stage.rglob("*")):
                if path.is_file() and "__pycache__" not in path.parts:
                    archive.write(path, path.relative_to(stage.parent).as_posix())
    report(f"Έτοιμο: {result} ({result.stat().st_size / 1_000_000:.1f} MB)")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Φορητό zip του βοηθού δοκιμής 4.4 (Client) "
                                                 "ή των μετρήσεων γραφικών (--graphics) ή player (--player)")
    parser.add_argument("--python-version", default=platform.python_version(),
                        help="Έκδοση Python 3.x.y (προεπιλογή: αυτή που τρέχει το script)")
    parser.add_argument("--embed-zip", type=Path,
                        help="Τοπικό python-3.x.y-embed-amd64.zip αντί για λήψη")
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--graphics", action="store_true",
                        help="zip μετρήσεων γραφικών (βήμα 6): run-grafika.bat")
    parser.add_argument("--player", action="store_true",
                        help="zip μέτρησης player σεναρίων MP3/MP4: run-player.bat")
    parser.add_argument("--sample", type=Path, action="append", default=[],
                        help="με --graphics: επιπλέον πραγματικό GIF/WebM (π.χ. bear.webm)· "
                             "με --player: επιπλέον MP4")
    args = parser.parse_args(argv)
    if not args.python_version.startswith("3."):
        parser.error("Χρειάζεται Python 3.x.y")
    for path in args.sample:
        if not path.is_file():
            parser.error(f"Δεν βρέθηκε το {path}")
    build(args.out, python_version=args.python_version, embed_zip=args.embed_zip,
          graphics=args.graphics, samples=args.sample, player=args.player)
    return 0


if __name__ == "__main__":
    sys.exit(main())
