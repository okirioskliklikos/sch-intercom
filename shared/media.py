"""Αρχεία σεναρίων: έλεγχος και προετοιμασία κατά την προσθήκη (docs/scenarios.md §3.1, §3.5).

Αποφάσεις χρήστη (9/12 και 15/12/2026):

- Εικόνα = PNG, JPG/JPEG, GIF ενός καρέ, SVG· όχι WebP/HEIC/BMP/TIFF. Διαβάζεται με Qt
  (``QImageReader``). Οι φωτογραφίες γυρίζουν όρθιες (EXIF) και μικραίνουν ώστε η μεγάλη
  πλευρά να είναι ≤ 1250 px. Όριο αρχείου 10 MB.
- Κινούμενη εικόνα = GIF και WebM (VP9/VP8, και με διαφάνεια), έλεγχος με FFmpeg
  (``shared.anim_decode.scan``). **Το αρχείο δεν ξαναγράφεται ποτέ**· μεγάλη πλευρά έως
  1920 px (αλλιώς απορρίπτεται, για να το μικρύνει ο χρήστης), αρχείο έως 80 MB. Όχι WebP,
  όχι κινούμενα PNG (APNG). GIF με ένα καρέ = εικόνα.
- Ήχος = MP3, έως 15 MB και 30 λεπτά.

Το αποτέλεσμα (``Prepared``) είναι τα bytes που αποθηκεύονται με όνομα το SHA-256 τους και
στέλνονται αυτούσια στους Clients. Η Pillow δεν χρησιμοποιείται πια.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import struct
import tempfile
from xml.etree import ElementTree

KINDS = ("audio", "image", "anim")
KIND_LABELS = {"audio": "Αρχείο ήχου", "image": "Εικόνα", "anim": "Κινούμενη εικόνα"}
MB = 1024 * 1024
MAX_AUDIO_BYTES = 15 * MB
MAX_AUDIO_SECONDS = 30 * 60
MAX_IMAGE_BYTES = 10 * MB
MAX_ANIM_BYTES = 80 * MB
MAX_SVG_BYTES = 2 * MB
MAX_SIDE = 1250                 # εικόνες: μικραίνουν σε αυτό
MAX_ANIM_SIDE = 1920            # κινούμενες: πάνω από αυτό απορρίπτονται
MAX_PIXELS = 60_000_000
PASSTHROUGH_BYTES = 8 * MB      # μικρότερο PNG/JPG χωρίς αλλαγή μένει όπως είναι
#: Κατάληξη αποθηκευμένου αρχείου → είδη που επιτρέπονται.
EXTENSIONS = {"mp3": ("audio",), "png": ("image",), "jpg": ("image",), "svg": ("image",),
              "gif": ("image", "anim"), "webm": ("anim",)}
ACCEPTED = {
    "audio": "MP3",
    "image": "PNG, JPG, GIF, SVG",
    "anim": "GIF, WebM",
}
APNG_MESSAGE = "Τα κινούμενα PNG δεν υποστηρίζονται. Χρησιμοποιήστε GIF ή WebM."
_QT_EXT = {"png": "png", "jpeg": "jpg", "jpg": "jpg", "gif": "gif"}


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
    return f"{size / MB:.1f}".replace(".", ",")


def _too_big(name: str, size: int, limit: int) -> MediaError:
    return MediaError(f"«{name}» είναι {_mb(size)} MB (όριο {limit // MB} MB).")


def _read(path: Path, limit: int) -> bytes:
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise MediaError(f"«{path.name}» δεν ανοίγει: {exc.strerror or exc}") from exc
    if size > limit:
        raise _too_big(path.name, size, limit)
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


def _check_audio(name: str, data: bytes) -> float:
    if len(data) > MAX_AUDIO_BYTES:
        raise _too_big(name, len(data), MAX_AUDIO_BYTES)
    try:
        seconds = audio_seconds(data)
    except MediaError:
        raise MediaError(f"«{name}» δεν διαβάζεται ως MP3.") from None
    if seconds < 0.05:
        raise MediaError(f"«{name}» δεν έχει ήχο.")
    if seconds > MAX_AUDIO_SECONDS + 0.5:
        raise MediaError(f"«{name}» διαρκεί πάνω από {MAX_AUDIO_SECONDS // 60} λεπτά.")
    return seconds


def prepare_audio(path: Path) -> Prepared:
    path = Path(path)
    if path.suffix.lower() != ".mp3":
        raise unsupported(path.name, "audio")
    data = _read(path, MAX_AUDIO_BYTES)
    return Prepared(data, "mp3", "audio", seconds=_check_audio(path.name, data))


def _check_svg(path: Path, data: bytes) -> Prepared:
    if len(data) > MAX_SVG_BYTES:
        raise _too_big(path.name, len(data), MAX_SVG_BYTES)
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError as exc:
        raise MediaError(f"«{path.name}» δεν διαβάζεται ως SVG.") from exc
    if not root.tag.lower().endswith("svg"):
        raise MediaError(f"«{path.name}» δεν διαβάζεται ως SVG.")
    if b"<!ENTITY" in data or b"<!DOCTYPE" in data:
        raise MediaError(f"«{path.name}»: SVG με DOCTYPE/ENTITY δεν γίνεται δεκτό.")
    return Prepared(data, "svg", "image")


# -- εικόνες (Qt) ------------------------------------------------------------------------------
def sniff(data: bytes) -> str | None:
    """Μορφή κινούμενης από το περιεχόμενο (όχι την κατάληξη): ``gif`` / ``webm`` / None."""
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if data[:4] == b"\x1a\x45\xdf\xa3":       # EBML (Matroska/WebM)
        return "webm"
    return None


def is_apng(data: bytes) -> bool:
    """PNG με κινούμενη εικόνα (chunk ``acTL`` με > 1 καρέ πριν από τα δεδομένα εικόνας).
    Το Qt διαβάζει ένα τέτοιο αρχείο σιωπηλά ως το πρώτο του καρέ, γι' αυτό ελέγχεται εδώ."""
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return False
    pos = 8
    while pos + 8 <= len(data):
        length, tag = struct.unpack(">I4s", data[pos:pos + 8])
        if tag == b"acTL":
            frames = struct.unpack(">I", data[pos + 8:pos + 12])[0] if length >= 4 else 0
            return frames > 1
        if tag in (b"IDAT", b"IEND"):
            return False
        pos += 12 + length
    return False


@dataclass
class _Read:
    image: object       # QImage, ήδη όρθια (EXIF)
    ext: str            # png / jpg / gif
    frames: int         # για GIF· αλλιώς 1
    rotated: bool


def _qt():
    try:
        from PySide6 import QtCore, QtGui  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        raise MediaError(f"Δεν φορτώνεται το Qt για τις εικόνες: {exc}") from exc
    return QtCore, QtGui


def _read_image(name: str, data: bytes) -> _Read:
    if is_apng(data):
        raise MediaError(f"«{name}»: {APNG_MESSAGE}")
    QtCore, QtGui = _qt()
    buffer = QtCore.QBuffer()
    buffer.setData(QtCore.QByteArray(data))
    buffer.open(QtCore.QIODevice.OpenModeFlag.ReadOnly)
    reader = QtGui.QImageReader(buffer)
    reader.setDecideFormatFromContent(True)
    fmt = bytes(reader.format().data()).decode("ascii", "replace").lower()
    if fmt == "webp":
        raise MediaError(f"«{name}»: τα αρχεία WebP δεν υποστηρίζονται. "
                         "Χρησιμοποιήστε PNG ή JPG (κινούμενη εικόνα: GIF ή WebM).")
    if fmt not in _QT_EXT:
        raise MediaError(f"«{name}» δεν διαβάζεται ως εικόνα PNG, JPG ή GIF.")
    size = reader.size()
    if not size.isValid() or size.width() <= 0 or size.height() <= 0:
        raise MediaError(f"«{name}» δεν διαβάζεται ως εικόνα.")
    if size.width() * size.height() > MAX_PIXELS:
        raise MediaError(f"«{name}» είναι υπερβολικά μεγάλη εικόνα "
                         f"({size.width()}×{size.height()} px).")
    frames = max(1, reader.imageCount()) if fmt == "gif" else 1
    reader.setAutoTransform(True)
    image = reader.read()
    if image.isNull():
        raise MediaError(f"«{name}» δεν διαβάζεται ως εικόνα.")
    rotated = reader.transformation() != QtGui.QImageIOHandler.Transformation.TransformationNone
    return _Read(image, _QT_EXT[fmt], frames, bool(rotated))


def _fit(width: int, height: int) -> tuple[int, int] | None:
    longest = max(width, height)
    if longest <= MAX_SIDE:
        return None
    scale = MAX_SIDE / longest
    return max(1, round(width * scale)), max(1, round(height * scale))


def _encode(image, fmt: str) -> bytes:
    QtCore, _QtGui = _qt()
    array = QtCore.QByteArray()
    buffer = QtCore.QBuffer(array)
    buffer.open(QtCore.QIODevice.OpenModeFlag.WriteOnly)
    ok = image.save(buffer, fmt, 90 if fmt == "JPG" else -1)
    buffer.close()
    if not ok:
        raise MediaError("Η εικόνα δεν αποθηκεύτηκε.")
    return bytes(array.data())


def _still(path: Path, read: _Read, data: bytes) -> Prepared:
    image, ext = read.image, read.ext
    size = _fit(image.width(), image.height())
    if size is None and not read.rotated and ext in ("png", "jpg") \
            and len(data) <= PASSTHROUGH_BYTES:
        return Prepared(data, ext, "image", width=image.width(), height=image.height())
    QtCore, _QtGui = _qt()
    if size is not None:
        image = image.scaled(QtCore.QSize(*size), QtCore.Qt.AspectRatioMode.IgnoreAspectRatio,
                             QtCore.Qt.TransformationMode.SmoothTransformation)
    if image.hasAlphaChannel() or ext in ("png", "gif"):
        out, ext = _encode(image, "PNG"), "png"
    else:
        out, ext = _encode(image, "JPG"), "jpg"
    note = f"Μικρύνθηκε σε {image.width()}×{image.height()} px." if size is not None else ""
    return Prepared(out, ext, "image", width=image.width(), height=image.height(), note=note)


# -- κινούμενες (FFmpeg) -----------------------------------------------------------------------
def _scan(path: Path, name: str):
    from shared.anim_decode import AnimError, scan  # noqa: PLC0415
    try:
        return scan(path)
    except AnimError as exc:
        text = str(exc).replace(f"«{path.name}»", f"«{name}»")
        raise MediaError(text) from exc


def _check_anim_size(name: str, width: int, height: int) -> None:
    if max(width, height) > MAX_ANIM_SIDE:
        raise MediaError(
            f"«{name}» είναι {width}×{height} px. Οι κινούμενες εικόνες επιτρέπονται έως "
            f"{MAX_ANIM_SIDE} px στη μεγάλη πλευρά· μικρύνετέ την και δοκιμάστε ξανά.")


def _animated(path: Path, data: bytes, name: str | None = None) -> Prepared | None:
    """Κινούμενη εικόνα όπως είναι (χωρίς καμία αλλαγή). ``None`` = GIF με ένα καρέ."""
    name = name or path.name
    info = _scan(path, name)
    if info.fmt == "gif" and (info.frames or 0) <= 1:
        return None
    _check_anim_size(name, info.width, info.height)
    return Prepared(data, info.fmt, "anim", width=info.width, height=info.height,
                    frames=info.frames or 1)


def prepare_visual(path: Path, kind: str) -> Prepared:
    """Εικόνα ή κινούμενη εικόνα. Επιστρέφει το πραγματικό είδος (GIF ενός καρέ = εικόνα,
    GIF πολλών καρέ ή WebM = κινούμενη, ανεξάρτητα από το βήμα όπου προστέθηκε)."""
    path = Path(path)
    suffix = path.suffix.lower().lstrip(".")
    if suffix == "svg":
        if kind == "anim":
            raise unsupported(path.name, kind)
        return _check_svg(path, _read(path, MAX_SVG_BYTES))
    if suffix == "webp":
        raise MediaError(f"«{path.name}»: τα αρχεία WebP δεν υποστηρίζονται. "
                         f"{KIND_LABELS[kind]}: {ACCEPTED[kind]}.")
    if suffix == "apng":
        raise MediaError(f"«{path.name}»: {APNG_MESSAGE}")
    if suffix not in ("png", "jpg", "jpeg", "gif", "webm"):
        raise unsupported(path.name, kind)
    # Το είδος αποφασίζεται από το περιεχόμενο: GIF/WebM με άλλη κατάληξη δεν χάνει την κίνηση
    # (ούτε γίνεται σιωπηλά στατικό PNG), και GIF ενός καρέ με κατάληξη .webm γίνεται εικόνα.
    data = _read(path, MAX_ANIM_BYTES if suffix in ("gif", "webm") else MAX_IMAGE_BYTES)
    if sniff(data) is not None:
        result = _animated(path, data)
        if result is not None:
            return result
    elif suffix == "webm":
        raise MediaError(f"«{path.name}» δεν είναι έγκυρο WebM.")
    if len(data) > MAX_IMAGE_BYTES:
        raise _too_big(path.name, len(data), MAX_IMAGE_BYTES)
    return _still(path, _read_image(path.name, data), data)


def prepare(path: Path, kind: str) -> Prepared:
    if kind == "audio":
        return prepare_audio(path)
    if kind in ("image", "anim"):
        return prepare_visual(path, kind)
    raise ValueError(kind)


def check_stored(data: bytes, entry: dict) -> None:
    """Έλεγχος αρχείου από εισαγωγή .sics / backup: γνωστό είδος, κατάληξη και μέγεθος."""
    ext, kind = entry.get("ext"), entry.get("kind")
    if kind not in EXTENSIONS.get(ext, ()):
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
        _check_audio(name, data)            # ίδια όρια με την προσθήκη (μέγεθος, διάρκεια)
        return
    if ext == "svg":
        if kind != "image":
            raise unsupported(name, kind)
        _check_svg(path, data)
        return
    if kind == "anim":
        if ext not in ("gif", "webm"):
            raise unsupported(name, kind)
        if len(data) > MAX_ANIM_BYTES:
            raise _too_big(name, len(data), MAX_ANIM_BYTES)
        handle, temp = tempfile.mkstemp(suffix="." + ext)
        try:
            with os.fdopen(handle, "wb") as out:
                out.write(data)
            result = _animated(Path(temp), data, name)
        finally:
            try:
                os.unlink(temp)
            except OSError:
                pass
        if result is None or result.ext != ext:
            raise MediaError(f"«{name}»: λάθος είδος εικόνας.")
        return
    if ext not in ("png", "jpg", "gif"):
        raise unsupported(name, kind)
    if sniff(data) == "webm":
        raise MediaError(f"«{name}»: λάθος είδος εικόνας.")
    if len(data) > MAX_IMAGE_BYTES:
        raise _too_big(name, len(data), MAX_IMAGE_BYTES)
    read = _read_image(name, data)
    if read.ext != ext or read.frames > 1:
        raise MediaError(f"«{name}»: λάθος είδος εικόνας.")
