"""Αρχείο .ico από το εικονίδιο εφαρμογής (app_icon.svg), για τον installer των Windows.

Χρησιμοποιείται από το tools/build_release.py: εικονίδιο του setup.exe και εικονίδιο στις
«Εφαρμογές» των Windows (UninstallDisplayIcon· απόφαση χρήστη 4/12/2026). Κάθε μέγεθος
μπαίνει ως PNG μέσα στο .ico (υποστηρίζεται από τα Windows Vista και μετά).
"""
from __future__ import annotations

import struct
from pathlib import Path

SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def render_png(svg: Path, size: int) -> bytes:
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(str(svg)).render(painter, QRectF(0, 0, size, size))
    painter.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise RuntimeError(f"Αποτυχία PNG {size}px από {svg}")
    buffer.close()
    return bytes(data.data())


def pack_ico(images: list[tuple[int, bytes]]) -> bytes:
    """ICONDIR + ICONDIRENTRY ανά μέγεθος + τα PNG."""
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, payload = b"", b""
    for size, png in images:
        side = 0 if size >= 256 else size          # 0 σημαίνει 256
        entries += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(png), offset)
        payload += png
        offset += len(png)
    return header + entries + payload


def read_sizes(data: bytes) -> list[int]:
    """Τα μεγέθη ενός .ico (για τις δοκιμές)."""
    reserved, kind, count = struct.unpack_from("<HHH", data, 0)
    if reserved != 0 or kind != 1:
        raise ValueError("Δεν είναι αρχείο .ico")
    sizes = []
    for index in range(count):
        width, *_rest, length, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * index)
        if offset + length > len(data) or data[offset:offset + 8] != b"\x89PNG\r\n\x1a\n":
            raise ValueError("Κατεστραμμένο αρχείο .ico")
        sizes.append(width or 256)
    return sizes


def write_ico(target: Path, svg: Path | None = None, sizes=SIZES) -> Path:
    if svg is None:
        from shared.ui.theme import APP_ICON_SVG
        svg = APP_ICON_SVG
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(pack_ico([(size, render_png(Path(svg), size)) for size in sizes]))
    return target
