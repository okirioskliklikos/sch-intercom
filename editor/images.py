from collections import OrderedDict

"""Shared, immutable source pixels and non-destructive image operations."""

from pathlib import Path

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from shared.ui import theme as t

from .model import Frame, H, W


class Source:
    def __init__(self, image, name):
        if image.isNull():
            raise ValueError("Η εικόνα δεν είναι έγκυρη.")
        self.image = QImage(image)
        self.name = name

    def __deepcopy__(self, memo):
        return self

    @classmethod
    def read(cls, path):
        reader = QImageReader(str(path))
        reader.setDecideFormatFromContent(True)
        reader.setAutoTransform(True)
        if bytes(reader.format()) not in (b"png", b"jpeg", b"jpg"):
            raise ValueError("Επιλέξτε έγκυρο αρχείο PNG ή JPEG.")
        limit = QImageReader.allocationLimit()
        size = reader.size()
        if limit and size.width() * size.height() * 4 > limit * 1024**2:
            raise ValueError(
                f"Πολύ μεγάλη εικόνα ({size.width()} × {size.height()}). Όριο αποκωδικοποίησης {limit} MiB. Μειώστε την ανάλυση."
            )
        img = reader.read()
        if img.isNull():
            raise ValueError(
                f"Αδυναμία ανάγνωσης εικόνας. Όριο αποκωδικοποίησης {limit} MiB."
            )
        return cls(img, Path(path).name)


def pixels(f):
    im = f.source.image
    if f.crop:
        im = im.copy(*f.crop)
    if im.width() > W or im.height() > H:
        im = im.scaled(W, H, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    if f.flip_x or f.flip_y:
        im = im.mirrored(f.flip_x, f.flip_y)
    if f.light or f.contrast or f.saturation != 100:
        im = im.convertToFormat(QImage.Format_RGBA8888)
        data = np.frombuffer(im.bits(), np.uint8).reshape(im.height(), im.width(), 4)
        for start in range(0, im.height(), 64):
            rgb = data[start : start + 64, :, :3]
            val = rgb.astype(np.float32)
            grey = (val * np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)).sum(
                2, keepdims=True
            )
            val = grey + (val - grey) * (f.saturation / 100)
            rgb[:] = np.clip(
                (val - 127.5) * (1 + f.contrast / 100) + 127.5 + f.light * 2.55, 0, 255
            )
    return im


class PixelCache:
    def __init__(self, limit=64 * 1024**2):
        self.limit = limit
        self.entries = OrderedDict()
        self.used = 0

    def get(self, f):
        key = (
            f.source.image.cacheKey(),
            f.crop,
            f.flip_x,
            f.flip_y,
            f.light,
            f.contrast,
            f.saturation,
        )
        # Use the stable cacheKey of the immutable image, not its Python address.

        if key in self.entries:
            self.entries.move_to_end(key)
            return self.entries[key]
        im = pixels(f)
        cost = im.sizeInBytes()
        if cost <= self.limit:
            while self.used + cost > self.limit:
                self.used -= self.entries.popitem(last=False)[1].sizeInBytes()
            self.entries[key] = im
            self.used += cost
        return im


def draw(box, p):
    f = box.f
    im = box.owner.pixel_cache.get(f)
    p.save()
    path = QPainterPath()
    path.addRoundedRect(box.rect(), f.radius, f.radius)
    p.setClipPath(path, Qt.IntersectClip)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    dest = box.rect()
    if f.mode != 2:
        ratio = (max if f.mode else min)(f.width / im.width(), f.height / im.height())
        dest = QRectF(0, 0, im.width() * ratio, im.height() * ratio)
        dest.moveCenter(box.rect().center())
    p.drawImage(dest, im)
    p.restore()


class Crop(QWidget):
    def __init__(self, f):
        super().__init__()
        self.im = f.source.image
        size = self.im.size().scaled(QSize(760, 440), Qt.KeepAspectRatio)
        self.setFixedSize(size.width() + 24, size.height() + 24)
        self.bounds = QRectF(12, 12, size.width(), size.height())
        self.sx = size.width() / self.im.width()
        self.sy = size.height() / self.im.height()
        self.area = QRectF(self.bounds)
        if f.crop:
            x, y, w, h = f.crop
            self.area = QRectF(
                12 + x * self.sx, 12 + y * self.sy, w * self.sx, h * self.sy
            )
        self.anchor = None

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(self.bounds, self.im)
        path = QPainterPath()
        path.addRect(self.bounds)
        path.addRect(self.area)
        p.fillPath(path, QColor(0, 0, 0, 110))
        p.setPen(QPen(QColor(t.PRIMARY), 2))
        p.drawRect(self.area)
        p.setBrush(Qt.white)
        for pt in self.points():
            p.drawRect(QRectF(pt.x() - 5, pt.y() - 5, 10, 10))
        p.end()

    def points(self):
        a = self.area
        return [a.topLeft(), a.topRight(), a.bottomLeft(), a.bottomRight()]

    def mousePressEvent(self, e):
        self.anchor = e.position()
        for i, pt in enumerate(self.points()):
            if (pt - self.anchor).manhattanLength() < 15:
                self.anchor = self.points()[3 - i]
                return

    def mouseMoveEvent(self, e):
        if self.anchor is None:
            return
        r = QRectF(self.anchor, e.position()).normalized().intersected(self.bounds)
        if r.width() >= 1 and r.height() >= 1:
            self.area = r
            self.update()

    def mouseReleaseEvent(self, e):
        self.anchor = None

    def result(self):
        r = self.area.translated(-12, -12)
        return (
            min(self.im.width() - 1, round(r.x() / self.sx)),
            min(self.im.height() - 1, round(r.y() / self.sy)),
            max(1, round(r.width() / self.sx)),
            max(1, round(r.height() / self.sy)),
        )


class ImageTools:
    def choose(self, replace=False):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Επιλογή εικόνας",
            "",
            "Εικόνες (*.png *.jpg *.jpeg *.PNG *.JPG *.JPEG)",
        )
        if path:
            self.insert_image(path, replace=replace)

    def insert_image(self, path=None, position=None, replace=False, source=None):
        try:
            src = source or Source.read(path)
        except ValueError as exc:
            QMessageBox.warning(self, "Εικόνα", str(exc))
            return
        if replace:
            for b in self.selected_images():
                b.f.source = src
                b.f.crop = None
                b.update()
        else:
            im = src.image
            scale = min(1, W * 0.75 / im.width(), H * 0.75 / im.height())
            w, h = im.width() * scale, im.height() * scale
            pos = position or QPointF(W / 2, H / 2)
            f = Frame(
                source=src,
                x=max(0, min(W - w, pos.x() - w / 2)),
                y=max(0, min(H - h, pos.y() - h / 2)),
                width=w,
                height=h,
            )
            self.scene.clearSelection()
            self.put(f)
            self.view.setFocus()
        self.commit()

    def selected_images(self):
        return [b for b in self.scene.selectedItems() if b.f.source]

    def transform_image(self, key):
        for b in self.selected_images():
            f = b.f
            if key == "rotate":
                f.angle = (f.angle + 90) % 360
            elif key == "reset":
                b.f = Frame(
                    name=f.name,
                    group=f.group,
                    uid=f.uid,
                    source=f.source,
                    x=b.x(),
                    y=b.y(),
                    width=f.width,
                    height=f.height,
                )
                b.setOpacity(1)
            else:
                setattr(f, key, not getattr(f, key))
            b.layout()
        self.commit()

    def crop_image(self):
        selected = self.selected_images()
        if len(selected) != 1:
            return
        b = selected[0]
        dlg = QDialog(self)
        dlg.setWindowTitle("Περικοπή πρωτοτύπου")
        lay = QVBoxLayout(dlg)
        widget = Crop(b.f)
        lay.addWidget(widget, alignment=Qt.AlignCenter)
        reset = QPushButton("Ολόκληρη εικόνα")

        def clear():
            widget.area = QRectF(widget.bounds)
            widget.update()

        reset.clicked.connect(clear)
        lay.addWidget(reset)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Εφαρμογή")
        buttons.button(QDialogButtonBox.Cancel).setText("Ακύρωση")
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        lay.addWidget(buttons)
        if dlg.exec():
            b.f.crop = widget.result()
            b.update()
            self.commit()

    def background(self, b):
        for old in self.boxes():
            if old.f.back:
                self.release_background(old, False)
        f = b.f
        f.previous = (
            b.x(),
            b.y(),
            f.width,
            f.height,
            f.angle,
            f.radius,
            f.border,
            f.mode,
        )
        f.back = True
        f.width, f.height = W, H
        f.angle = f.radius = f.border = 0
        f.mode = 1
        b.setPos(0, 0)
        b.layout()
        b.lock()
        self.commit()

    def release_background(self, b, finish=True):
        f = b.f
        f.back = False
        if f.previous:
            x, y, f.width, f.height, f.angle, f.radius, f.border, f.mode = f.previous
            f.previous = ()
            b.setPos(x, y)
            b.layout()
        b.lock()
        b.setZValue(self.next_z())
        if finish:
            b.setSelected(True)
            self.commit()
