import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QMimeData, QPoint, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDragEnterEvent, QDropEvent, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from editor.__main__ import Editor
from editor.images import Crop, Source, pixels


class Images(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.png = Path(tmp.name) / "Δείγμα.png"
        self.jpg = self.png.with_suffix(".jpeg")
        im = QImage(320, 160, QImage.Format_ARGB32)
        im.fill(Qt.blue)
        im.setPixelColor(0, 0, QColor(200, 20, 30, 120))
        self.assertTrue(im.save(str(self.png)))
        self.assertTrue(im.save(str(self.jpg)))
        self.w = Editor()
        self.w.show()
        self.addCleanup(self.w.close)
        self.addCleanup(self.app.clipboard().clear)
        self.w.insert_image(self.png)
        self.b = self.w.selected_images()[0]

    def test_filters(self):
        w = self.w
        w.transform_image("flip_x")
        w.transform_image("flip_y")
        w.change("saturation", 0)
        c = pixels(self.b.f).pixelColor(319, 159)
        self.assertEqual(c.alpha(), 120)
        self.assertEqual(c.red(), c.blue())
        w.change("light", 100)
        self.assertEqual(pixels(self.b.f).pixelColor(319, 159).red(), 255)
        w.transform_image("reset")
        self.assertEqual(pixels(self.b.f).pixelColor(0, 0).red(), 200)

    def test_replace(self):
        w = self.w
        w.change("width", 600)
        w.transform_image("rotate")
        w.insert_image(self.jpg, replace=True)
        self.assertEqual((self.b.f.height, self.b.f.angle), (300, 90))
        self.assertEqual(self.b.f.source.name, self.jpg.name)
        w.undo()
        self.assertEqual(w.boxes()[-1].f.source.name, self.png.name)
        w.redo()
        self.assertEqual(w.boxes()[-1].f.source.name, self.jpg.name)

    def test_background(self):
        w = self.w
        w.background(self.b)
        self.assertFalse(self.b.isSelected())
        w.new()
        w.switch(0)
        b = w.boxes()[0]
        self.assertTrue(b.f.back)
        self.assertEqual(b.f.width, 1920)
        w.release_background(b)
        self.assertTrue(b.isSelected())
        w.undo()
        self.assertTrue(w.boxes()[0].f.back)

    def test_clipboard(self):
        w = self.w
        self.app.clipboard().setImage(QImage(str(self.jpg)))
        w.action("paste")
        self.assertEqual(len(w.boxes()), 4)
        w.change("contrast", 60)
        w.action("cut")
        w.action("paste")
        self.assertEqual(w.boxes()[-1].f.contrast, 60)

    def test_drop(self):
        v = self.w.view.viewport()
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(self.jpg))])
        for event in [QDragEnterEvent, QDropEvent]:
            e = event(
                v.rect().center(), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier
            )
            QApplication.sendEvent(v, e)
            self.assertTrue(e.isAccepted())
        self.assertEqual(self.w.boxes()[-1].f.source.name, self.jpg.name)

    def test_crop(self):
        def drag():
            dlg = self.app.activeModalWidget()
            panel = dlg.findChild(Crop)
            QTest.mousePress(panel, Qt.LeftButton, pos=QPoint(12, 12))
            QTest.mouseMove(panel, QPoint(392, 202))
            QTest.mouseRelease(panel, Qt.LeftButton, pos=QPoint(392, 202))
            dlg.accept()

        QTimer.singleShot(40, drag)
        self.w.crop_image()
        self.assertEqual(self.b.f.crop, (160, 80, 160, 80))
        self.w.undo()
        self.assertFalse(self.w.boxes()[-1].f.crop)

    def test_layout(self):
        w = self.w
        for size in [(1366, 768), (1600, 900), (1920, 1080)]:
            w.resize(*size)
            for opened in (True, False):
                w.panel.setVisible(opened)
                self.app.processEvents()
                self.assertEqual(w.panel.horizontalScrollBar().maximum(), 0)
                self.assertTrue(
                    w.view.viewport()
                    .rect()
                    .contains(w.view.mapFromScene(w.scene.sceneRect()).boundingRect())
                )
                self.assertFalse(w.family.isVisible())
                self.assertTrue(all(b.isVisible() for b in w.image_controls))
        w.scene.clearSelection()
        w.boxes()[0].setSelected(True)
        self.assertTrue(w.family.isVisible())

    def test_invalid(self):
        self.png.write_bytes(b"broken")
        with self.assertRaises(ValueError):
            Source.read(self.png)
