import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from shared.ui.offscreen import use_offscreen

use_offscreen()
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
        self.addCleanup(self.w.deleteLater)
        self.addCleanup(self.w.hide)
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

    def test_cache_and_thumbnails(self):
        from unittest.mock import patch

        w = self.w
        w.change("light", 10)
        with (
            patch("editor.images.pixels", side_effect=AssertionError("cache miss")),
            patch.object(w, "render", wraps=w.render) as render,
        ):
            w.switch(1)
            w.switch(0)
            w.render(w.list.iconSize())
            self.assertEqual(render.call_count, 1)
        w.boxes()[-1].setSelected(True)
        w.pixel_cache.limit = 320 * 160 * 4
        w.change("light", 20)
        self.assertLessEqual(w.pixel_cache.used, w.pixel_cache.limit)

    def test_z_gaps(self):
        w = self.w
        for _ in range(3):
            w.insert_image(self.png)
        w.scene.clearSelection()
        for b in w.boxes()[2:4]:
            b.setSelected(True)
        w.action("delete")
        w.add()
        self.assertIsNone(w.boxes()[-1].f.source)
        self.assertGreater(w.boxes()[-1].zValue(), w.boxes()[-2].zValue())

    def test_mixed_clipboard(self):
        w = self.w
        w.add()
        data = QMimeData()
        data.setText("ΑΒΓ")
        data.setImageData(QImage(str(self.png)))
        self.app.clipboard().setMimeData(data)
        w.action("paste")
        self.assertEqual(w.editing().label.toPlainText(), "ΑΒΓ")

    def test_newlines(self):
        w = self.w
        w.add("Α\nΒ")
        w.action("copy")
        self.assertEqual(self.app.clipboard().text(), "Α\nΒ")

    def test_right_handle(self):
        view = self.w.view
        pos = view.mapFromScene(self.b.handles(1)[0])
        QTest.mousePress(view.viewport(), Qt.RightButton, pos=pos)
        self.assertIsNone(view.drag)

    def test_scaled_render(self):
        from unittest.mock import patch

        with patch.object(self.w, "devicePixelRatioF", return_value=1.5):
            pix = self.w.render(self.w.list.iconSize())
            self.assertEqual(pix.devicePixelRatio(), 1.5)
            self.assertEqual(pix.width(), 174)

    def test_replacing_background(self):
        w = self.w
        old = self.b
        pos = old.pos()
        w.background(old)
        w.insert_image(self.jpg)
        w.background(w.selected_images()[0])
        self.assertIn(old, w.boxes())
        self.assertEqual(old.pos(), pos)
        self.assertEqual(old.f.width, 320)
        self.assertFalse(old.f.back)

    def test_repeat_and_select(self):
        w = self.w
        w.action("copy")
        w.action("paste")
        w.action("paste")
        self.assertEqual(w.boxes()[-1].x(), self.b.x() + 48)
        w.change("contrast", 35)
        w.undo()
        self.assertEqual(w.selected_images(), [w.boxes()[-1]])

    def test_paste_text_and_cancel(self):
        w = self.w
        self.app.clipboard().setText("Χωρίς πλαίσιο")
        w.action("paste")
        self.assertEqual(w.boxes()[-1].label.toPlainText(), "Χωρίς πλαίσιο")
        QTimer.singleShot(
            20, lambda: self.app.activeModalWidget().defaultButton().click()
        )
        self.assertFalse(w.close())

    def test_properties_follow_font(self):
        w = self.w
        w.resize(1366, 768)
        w.panel.show()
        for box in (self.b, w.boxes()[0], self.b):
            w.scene.clearSelection()
            box.setSelected(True)
            widths = []
            for pt in (12, 16, 12):
                w.panel.setStyleSheet(f"QWidget {{font-size:{pt}pt}}")
                self.app.processEvents()
                self.app.processEvents()
                widths.append(w.panel.width())
                self.assertEqual(w.panel.horizontalScrollBar().maximum(), 0)
                self.assertGreaterEqual(
                    w.panel.viewport().width(), w.form.minimumSize().width()
                )
            self.assertGreater(widths[1], widths[0])
            self.assertEqual(widths[2], widths[0])
