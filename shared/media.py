"""Αρχεία σεναρίων: έλεγχος και προετοιμασία κατά την προσθήκη (docs/scenarios.md §3.1).

Αποφάσεις χρήστη 9/12/2026: «Κινούμενη εικόνα» = APNG, animated GIF, animated WebP (Pillow)·
αρχείο με ένα καρέ θεωρείται εικόνα. Εικόνα = PNG, JPG/JPEG, WebP, GIF ενός καρέ, SVG· όχι
HEIC/BMP/TIFF. Οι φωτογραφίες γυρίζουν όρθιες (EXIF) και μικραίνουν ώστε η μεγάλη πλευρά να
είναι ≤ 1250 px. Ήχος = MP3.

Το αποτέλεσμα (``Prepared``) είναι τα bytes που αποθηκεύονται με όνομα το SHA-256 τους και
στέλνονται αυτούσια στους Clients.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import io
from pathlib import Path
import warnings
from xml.etree import ElementTree

KINDS = ("audio", "image", "anim")
KIND_LABELS = {"audio": "Αρχείο ήχου", "image": "Εικόνα", "anim": "Κινούμενη εικόνα"}
MAX_AUDIO_BYTES = 50 * 1024 * 1024
MAX_AUDIO_SECONDS = 30 * 60
MAX_IMAGE_BYTES = 30 * 1024 * 1024
MAX_SVG_BYTES = 2 * 1024 * 1024
MAX_FRAMES = 600
MAX_SIDE = 1250
MAX_PIXELS = 60_000_000
#: Κατάληξη αποθηκευμένου αρχείου → είδος (και τι δέχεται ο Client).
EXTENSIONS = {"mp3": "audio", "png": "image", "jpg": "image", "webp": "image", "svg": "image",
              "gif": "image"}
ACCEPTED = {
    "audio": "MP3",
    "image": "PNG, JPG, WebP, GIF, SVG",
    "anim": "PNG (animated), GIF, WebP",
}
_PIL_EXT = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp", "GIF": "gif"}


class MediaError(ValueError):
    """Το αρχείο δεν γίνεται δεκτό· το μήνυμα είναι για τον χρήστη."""


@dataclass(frozen=True)
class Prepared:
    data: bytes
    ext: str
    kind: str                       # audio / image / anim (μπορεί να διαφέρει από το ζητούμενο)
    seconds: float | None = None    # ήχος
    width: int | None = None
    height: int | None = None
    frames: int = 1
    note: str = ""                  # π.χ. «Μικρύνθηκε σε 1250 px»

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()

    def entry(self, name: str) -> dict:
        """Εγγραφή για το ``files`` του scenarios.json."""
        entry = {"name": name, "kind": self.kind, "ext": self.ext, "size": len(self.data)}
        if self.seconds is not None:
            entry["seconds"] = round(self.seconds, 2)
        if self.width:
            entry["width"], entry["height"] = self.width, self.height
        if self.frames > 1:
            entry["frames"] = self.frames
        return entry


def _mb(size: int) -> str:
    return f"{size / (1024 * 1024):.1f}".replace(".", ",")


def _read(path: Path, limit: int) -> bytes:
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise MediaError(f"«{path.name}» δεν ανοίγει: {exc.strerror or exc}") from exc
    if size > limit:
        raise MediaError(f"«{path.name}» είναι {_mb(size)} MB (όριο {limit // (1024 * 1024)} MB).")
    try:
        return path.read_bytes()
    except OSError as exc:
        raise MediaError(f"«{path.name}» δεν ανοίγει: {exc.strerror or exc}") from exc


def unsupported(name: str, kind: str) -> MediaError:
    return MediaError(f"«{name}»: δεν υποστηρίζεται αυτό το είδος αρχείου. "
                      f"{KIND_LABELS[kind]}: {ACCEPTED[kind]}.")


def audio_seconds(data: bytes) -> float:
    import miniaudio
    try:
        info = miniaudio.mp3_get_info(data)
    except (miniaudio.DecodeError, ValueError) as exc:
        raise MediaError("Δεν διαβάζεται ως MP3.") from exc
    return float(info.duration)


def prepare_audio(path: Path) -> Prepared:
    path = Path(path)
    if path.suffix.lower() != ".mp3":
        raise unsupported(path.name, "audio")
    data = _read(path, MAX_AUDIO_BYTES)
    try:
        seconds = audio_seconds(data)
    except MediaError:
        raise MediaError(f"«{path.name}» δεν διαβάζεται ως MP3.") from None
    if seconds < 0.05:
        raise MediaError(f"«{path.name}» δεν έχει ήχο.")
    if seconds > MAX_AUDIO_SECONDS + 0.5:
        raise MediaError(f"«{path.name}» διαρκεί πάνω από {MAX_AUDIO_SECONDS // 60} λεπτά.")
    return Prepared(data, "mp3", "audio", seconds=seconds)


def _check_svg(path: Path, data: bytes) -> Prepared:
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError as exc:
        raise MediaError(f"«{path.name}» δεν διαβάζεται ως SVG.") from exc
    if not root.tag.lower().endswith("svg"):
        raise MediaError(f"«{path.name}» δεν διαβάζεται ως SVG.")
    if b"<!ENTITY" in data or b"<!DOCTYPE" in data:
        raise MediaError(f"«{path.name}»: SVG με DOCTYPE/ENTITY δεν γίνεται δεκτό.")
    return Prepared(data, "svg", "image")


def _open_image(path: Path, data: bytes):
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            image = Image.open(io.BytesIO(data))
            image.load()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise MediaError(f"«{path.name}» είναι υπερβολικά μεγάλη εικόνα.") from exc
    except Exception as exc:  # noqa: BLE001 — κάθε σφάλμα του Pillow = άκυρο αρχείο
        raise MediaError(f"«{path.name}» δεν διαβάζεται ως εικόνα.") from exc
    return image


def _fit(width: int, height: int) -> tuple[int, int] | None:
    longest = max(width, height)
    if longest <= MAX_SIDE:
        return None
    scale = MAX_SIDE / longest
    return max(1, round(width * scale)), max(1, round(height * scale))


def _has_alpha(image) -> bool:
    return image.mode in ("RGBA", "LA", "PA") or (
        image.mode == "P" and "transparency" in image.info)


def _still(path: Path, image, data: bytes) -> Prepared:
    from PIL import ImageOps
    ext = _PIL_EXT[image.format]
    rotated = image.getexif().get(0x0112, 1) not in (1, None)
    oriented = ImageOps.exif_transpose(image) if rotated else image
    size = _fit(*oriented.size)
    if size is None and not rotated and ext in ("png", "jpg", "webp") and len(data) <= 8 * 1024 * 1024:
        return Prepared(data, ext, "image", width=image.width, height=image.height)
    from PIL import Image
    work = oriented
    if size is not None:
        work = work.resize(size, Image.LANCZOS)
    out = io.BytesIO()
    if _has_alpha(work) or ext in ("png", "gif"):
        if work.mode not in ("RGBA", "RGB", "LA", "L"):
            work = work.convert("RGBA")
        work.save(out, "PNG", optimize=True)
        ext = "png"
    else:
        work.convert("RGB").save(out, "JPEG", quality=90, optimize=True)
        ext = "jpg"
    note = f"Μικρύνθηκε σε {work.width}×{work.height} px." if size is not None else ""
    return Prepared(out.getvalue(), ext, "image", width=work.width, height=work.height,
                    note=note)


def _animated(path: Path, image, data: bytes) -> Prepared:
    from PIL import Image, ImageSequence
    frames = getattr(image, "n_frames", 1)
    if frames > MAX_FRAMES:
        raise MediaError(f"«{path.name}» έχει {frames} καρέ (όριο {MAX_FRAMES}).")
    ext = _PIL_EXT[image.format]
    size = _fit(image.width, image.height)
    if size is None:
        return Prepared(data, ext, "anim", width=image.width, height=image.height,
                        frames=frames)
    # Μεγάλη κινούμενη: ξανά ως APNG μικρότερου μεγέθους (κρατά διάρκειες και επανάληψη).
    rendered, durations = [], []
    for frame in ImageSequence.Iterator(image):
        durations.append(max(10, int(frame.info.get("duration", 100) or 100)))
        rendered.append(frame.convert("RGBA").resize(size, Image.LANCZOS))
    out = io.BytesIO()
    rendered[0].save(out, "PNG", save_all=True, append_images=rendered[1:],
                     duration=durations, loop=image.info.get("loop", 0), disposal=1, blend=0)
    return Prepared(out.getvalue(), "png", "anim", width=size[0], height=size[1],
                    frames=frames, note=f"Μικρύνθηκε σε {size[0]}×{size[1]} px.")


def prepare_visual(path: Path, kind: str) -> Prepared:
    """Εικόνα ή κινούμενη εικόνα. Επιστρέφει το πραγματικό είδος (ένα καρέ = εικόνα,
    πολλά καρέ = κινούμενη, ανεξάρτητα από το βήμα όπου προστέθηκε)."""
    path = Path(path)
    suffix = path.suffix.lower().lstrip(".")
    if suffix == "svg":
        if kind == "anim":
            raise unsupported(path.name, kind)
        return _check_svg(path, _read(path, MAX_SVG_BYTES))
    if suffix not in ("png", "apng", "jpg", "jpeg", "webp", "gif"):
        raise unsupported(path.name, kind)
    data = _read(path, MAX_IMAGE_BYTES)
    image = _open_image(path, data)
    if image.format not in _PIL_EXT:
        raise unsupported(path.name, kind)
    if getattr(image, "n_frames", 1) > 1:
        return _animated(path, image, data)
    image.seek(0)
    return _still(path, image, data)


def prepare(path: Path, kind: str) -> Prepared:
    if kind == "audio":
        return prepare_audio(path)
    if kind in ("image", "anim"):
        return prepare_visual(path, kind)
    raise ValueError(kind)


def check_stored(data: bytes, entry: dict) -> None:
    """Έλεγχος αρχείου από εισαγωγή .sics / backup: ίδιο είδος, μέγεθος και κατάληξη."""
    ext = entry.get("ext")
    if ext not in EXTENSIONS and not (ext in ("png", "gif", "webp") and entry.get("kind") == "anim"):
        raise MediaError("Άγνωστο είδος αρχείου.")
    if len(data) != entry.get("size"):
        raise MediaError("Λάθος μέγεθος αρχείου.")


def validate(data: bytes, entry: dict) -> None:
    """Το περιεχόμενο ταιριάζει με το είδος του (εισαγωγή .sics, backup). Χωρίς μετατροπή."""
    kind, ext, name = entry["kind"], entry["ext"], entry.get("name", "αρχείο")
    path = Path(name)
    if kind == "audio":
        if ext != "mp3":
            raise unsupported(name, kind)
        audio_seconds(data)
        return
    if ext == "svg":
        if kind != "image":
            raise unsupported(name, kind)
        _check_svg(path, data)
        return
    image = _open_image(path, data)
    if image.format not in _PIL_EXT:
        raise unsupported(name, kind)
    frames = getattr(image, "n_frames", 1)
    if (kind == "anim") != (frames > 1) or frames > MAX_FRAMES:
        raise MediaError(f"«{name}»: λάθος είδος εικόνας.")
