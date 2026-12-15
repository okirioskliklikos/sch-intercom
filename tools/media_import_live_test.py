"""Αυτόματη πραγματική δοκιμή: εισαγωγή αρχείων σεναρίων στον Manager χωρίς Pillow.

Χρησιμοποιεί την πραγματική αποθήκη σεναρίων του Manager (``ScenarioStore``) σε προσωρινό
φάκελο, όπως όταν ο χρήστης προσθέτει αρχείο σε βήμα (docs/scenarios.md §3.1):

1. Qt και FFmpeg φορτώνονται.
2. Φωτογραφία JPG 3000×2000 με EXIF → όρθια, μεγάλη πλευρά 1250 px, JPG.
3. PNG 2500 px με διαφάνεια → 1250 px, PNG, η διαφάνεια μένει.
4. WebM (συνθετικό ή ``--file``) → κινούμενη, αποθηκεύεται **byte προς byte ίδιο**.
5. GIF πολλών καρέ → κινούμενη, ίδιο αρχείο· GIF ενός καρέ → εικόνα.
6. Απορρίπτονται με μήνυμα: WebP, κινούμενο PNG, κινούμενη > 1920 px, χαλασμένο WebM.
7. Όρια αρχείου: MP3 15 MB, εικόνα 10 MB, κινούμενη 80 MB.
8. Εξαγωγή σεναρίου σε .sics και εισαγωγή σε δεύτερη αποθήκη: ίδια αρχεία.
9. Το WebM που αποθηκεύτηκε παίζει: πρώτο καρέ από τον αποκωδικοποιητή της σκηνής.
10. Η Pillow δεν φορτώθηκε σε καμία από τις παραπάνω ενέργειες.

    Windows:  powershell -ExecutionPolicy Bypass -File tools\\media_import_live_test.ps1 [-File bear.webm]
    Linux:    tools/media_import_live_test.sh [--file bear.webm]
"""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TOTAL = 10


def anim_step(sha: str) -> dict:
    return {"type": "anim", "start": "run", "file": sha, "title": "Κίνηση", "area": [0, 0, 2, 2]}


def image_step(sha: str) -> dict:
    return {"type": "image", "start": "with", "file": sha, "title": "Εικόνα", "area": [0, 0, 1, 1]}


class LiveTest:
    def __init__(self, base: Path, file: Path | None):
        self.base = base
        self.file = file
        self.results: list[bool] = []
        self.store = None
        self.webm_sha = None
        self.image_sha = None
        self.webm_data = b""

    def step(self, name: str, action) -> None:
        try:
            outcome = action()
            ok, detail = outcome if isinstance(outcome, tuple) else (bool(outcome), "")
        except Exception as exc:  # noqa: BLE001 — η δοκιμή αναφέρει, δεν κρύβει
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        self.results.append(ok)
        print(f"{'PASS' if ok else 'FAIL'} {len(self.results):02d}/{TOTAL}: {name}"
              + (f" — {detail}" if detail else ""), flush=True)

    def write(self, name: str, data: bytes) -> Path:
        path = self.base / "in" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def sparse(self, name: str, size: int) -> Path:
        path = self.base / "in" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as out:
            out.truncate(size)
        return path

    def rejected(self, path: Path, kind: str, *words: str) -> tuple[bool, str]:
        from shared import media
        try:
            self.store.add_file(path, kind)
        except media.MediaError as exc:
            text = str(exc)
            return all(word in text for word in words), text
        return False, f"«{path.name}» έγινε δεκτό"

    # -- βήματα --------------------------------------------------------------------------------
    def s1_load(self):
        from PySide6 import __version__ as qt
        from director.scenarios import ScenarioStore
        from director.sounds import SoundStore
        from shared.anim_decode import _av
        av = _av()
        self.store = ScenarioStore(self.base / "a" / "scenarios", SoundStore(self.base / "a" / "s"))
        return True, f"PySide6 {qt}, PyAV {av.__version__}"

    def s2_photo(self):
        from tests.test_scenarios_model import jpeg_with_orientation
        path = self.write("φωτογραφία.jpg", jpeg_with_orientation((3000, 2000), 6))
        sha, entry, note = self.store.add_file(path, "image")
        ok = (entry["kind"], entry["ext"], entry["width"], entry["height"]) == ("image", "jpg", 833, 1250)
        self.image_sha = sha
        return ok, f"{entry['width']}×{entry['height']} {entry['ext']}, {note}"

    def s3_png(self):
        from PySide6.QtGui import QImage
        from tests.test_scenarios_model import png_bytes
        path = self.write("διάφανη.png", png_bytes((2500, 100)))
        sha, entry, _note = self.store.add_file(path, "image")
        image = QImage(str(self.store.file_path(sha)))
        ok = (entry["ext"], entry["width"]) == ("png", 1250) and image.hasAlphaChannel()
        return ok, f"{entry['width']}×{entry['height']} {entry['ext']}, alpha={image.hasAlphaChannel()}"

    def s4_webm(self):
        if self.file is not None:
            path = self.file
        else:
            from shared.anim_selftest import make_webm
            path = make_webm(self.base / "in" / "κίνηση.webm", 320, 180, 25)
        self.webm_data = path.read_bytes()
        sha, entry, _note = self.store.add_file(path, "image")      # είδος από το περιεχόμενο
        stored = self.store.file_path(sha).read_bytes()
        same = stored == self.webm_data and sha == hashlib.sha256(self.webm_data).hexdigest()
        self.webm_sha = sha
        ok = same and (entry["kind"], entry["ext"]) == ("anim", "webm")
        return ok, (f"{path.name}: {entry['width']}×{entry['height']}, {entry.get('frames')} καρέ, "
                    f"{len(stored)} bytes, ίδιο byte προς byte={same}")

    def s5_gif(self):
        from tests.test_scenarios_model import gif_bytes
        data = gif_bytes((120, 80), frames=4)
        _sha, entry, _ = self.store.add_file(self.write("κινούμενο.gif", data), "anim")
        _sha1, one, _ = self.store.add_file(self.write("ένα.gif", gif_bytes()), "anim")
        ok = (entry["kind"], entry["ext"], entry.get("frames")) == ("anim", "gif", 4) \
            and one["kind"] == "image"
        return ok, f"4 καρέ → {entry['kind']}/{entry['ext']}, 1 καρέ → {one['kind']}/{one['ext']}"

    def s6_rejected(self):
        from shared import media
        from shared.anim_selftest import make_webm
        from tests.test_scenarios_model import apng_bytes, gif_bytes
        checks = []
        checks.append(self.rejected(self.write("a.webp", b"RIFF\0\0\0\0WEBPVP8 "), "image", "WebP"))
        checks.append(self.rejected(self.write("κίνηση.png", apng_bytes()), "anim",
                                    media.APNG_MESSAGE))
        checks.append(self.rejected(self.write("μεγάλο.gif", gif_bytes((2000, 20), frames=2)),
                                    "anim", "2000×20", "1920"))
        data = make_webm(self.base / "in" / "full.webm", 96, 64, 10).read_bytes()
        checks.append(self.rejected(self.write("χαλασμένο.webm", data[:len(data) // 3]), "anim",
                                    "χαλασμένο.webm"))
        ok = all(item[0] for item in checks)
        return ok, " | ".join(text for _ok, text in checks)

    def s7_limits(self):
        from shared import media
        checks = [self.rejected(self.sparse("μεγάλο.mp3", 15 * media.MB + 1), "audio", "όριο 15 MB"),
                  self.rejected(self.sparse("μεγάλη.jpg", 10 * media.MB + 1), "image", "όριο 10 MB"),
                  self.rejected(self.sparse("μεγάλο.webm", 80 * media.MB + 1), "anim", "όριο 80 MB")]
        return all(item[0] for item in checks), " | ".join(text for _ok, text in checks)

    def s8_sics(self):
        from director.scenarios import ScenarioStore
        from director.sounds import SoundStore
        scenario = self.store.save_scenario({"name": "Δοκιμή εισαγωγής",
                                             "steps": [anim_step(self.webm_sha),
                                                       image_step(self.image_sha)]})
        out = self.store.export(scenario["id"], self.base / "δοκιμή.sics")
        other = ScenarioStore(self.base / "b" / "scenarios", SoundStore(self.base / "b" / "s"))
        imported = other.import_file(out)
        files = {step.get("file") for step in imported["steps"] if step.get("file")}
        same = all(other.file_path(sha).read_bytes() == self.store.file_path(sha).read_bytes()
                   for sha in files)
        ok = files == {self.webm_sha, self.image_sha} and same
        return ok, f"{out.stat().st_size} bytes, {len(files)} αρχεία, ίδια={same}"

    def s9_plays(self):
        from shared.anim_decode import AnimPlayer
        with AnimPlayer(self.store.file_path(self.webm_sha), (320, 180)) as player:
            frame = player.get(timeout=15)
        if frame is None:
            return False, "κανένα καρέ"
        alpha = int(frame.rgba[..., 3].min())
        return True, f"πρώτο καρέ {frame.width}×{frame.height}, ελάχιστο alpha {alpha}"

    def s10_no_pillow(self):
        loaded = sorted(name for name in sys.modules if name == "PIL" or name.startswith("PIL."))
        return not loaded, "Pillow δεν φορτώθηκε" if not loaded else f"φορτώθηκε: {loaded[:3]}"

    def run(self) -> int:
        self.step("Qt και FFmpeg", self.s1_load)
        steps = [("Φωτογραφία JPG με EXIF → όρθια, 1250 px", self.s2_photo),
                 ("PNG με διαφάνεια → 1250 px, PNG", self.s3_png),
                 ("WebM → κινούμενη, ίδιο αρχείο", self.s4_webm),
                 ("GIF πολλών καρέ / ενός καρέ", self.s5_gif),
                 ("Απορρίπτονται WebP, κινούμενο PNG, > 1920 px, χαλασμένο", self.s6_rejected),
                 ("Όρια αρχείου 15 / 10 / 80 MB", self.s7_limits),
                 ("Εξαγωγή .sics και εισαγωγή", self.s8_sics),
                 ("Το αποθηκευμένο WebM παίζει", self.s9_plays),
                 ("Χωρίς Pillow", self.s10_no_pillow)]
        for name, action in steps:
            if self.store is None:
                self.step(name, lambda: (False, "δεν άνοιξε η αποθήκη"))
            else:
                self.step(name, action)
        passed = sum(self.results)
        print(f"ΣΥΝΟΛΟ: {passed}/{TOTAL} PASS", flush=True)
        return 0 if passed == TOTAL else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--file", type=Path, help="πραγματικό WebM, π.χ. bear.webm")
    args = parser.parse_args()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    base = Path(tempfile.mkdtemp(prefix="media-import-"))
    try:
        return LiveTest(base, args.file.resolve() if args.file else None).run()
    finally:
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
