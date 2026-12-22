import unittest

from shared.ui.offscreen import use_offscreen

use_offscreen()
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from editor.__main__ import Editor
from editor.model import snap


class EditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.w = Editor()
        self.w.show()
        self.app.processEvents()
        self.addCleanup(self.w.deleteLater)
        self.addCleanup(self.w.hide)

    def test_layout(self):
        w = self.w
        for width, height in [(1366, 768), (1600, 900), (1920, 1080)]:
            w.resize(width, height)
            for opened in [True, False]:
                w.panel.setVisible(opened)
                self.app.processEvents()
                self.assertEqual(w.panel.horizontalScrollBar().maximum(), 0)
                r = w.view.mapFromScene(w.scene.sceneRect()).boundingRect()
                self.assertTrue(w.view.viewport().rect().contains(r))
                self.assertAlmostEqual(r.width() / r.height(), 16 / 9, delta=0.01)
                self.assertGreaterEqual(w.family.width(), w.family.sizeHint().width())

    def test_history(self):
        w = self.w
        w.change("spacing", 1.2)
        w.change("line", 1.5)
        w.switch(1)
        w.switch(0)
        w.boxes()[0].setSelected(True)
        self.assertEqual(w.inputs["spacing"].value(), 1.2)
        self.assertEqual(w.inputs["line"].value(), 1.5)
        w.action("duplicate")
        self.assertEqual(len(w.boxes()), 3)
        w.undo()
        self.assertEqual(len(w.boxes()), 2)
        w.redo()
        self.assertEqual(len(w.boxes()), 3)

    def test_edit(self):
        w = self.w
        v = w.view
        QTest.mouseDClick(v.viewport(), Qt.LeftButton, pos=v.mapFromScene(400, 300))
        QTest.keyClick(v, Qt.Key_A, Qt.ControlModifier)
        QTest.keyClicks(v, "Test")
        w.commit()
        self.assertEqual(w.boxes()[0].label.toPlainText(), "Test")
        w.undo()
        self.assertEqual(w.boxes()[0].label.toPlainText(), "Καλημέρα!")

    def test_resize(self):
        w = self.w
        b = w.boxes()[0]
        pos = w.view.mapFromScene(b.handles(1)[7])
        v = w.view.viewport()
        QTest.mousePress(v, Qt.LeftButton, pos=pos)
        QTest.mouseMove(v, pos + QPoint(30, 40))
        QTest.mouseRelease(v, Qt.LeftButton, pos=pos + QPoint(30, 40))
        self.assertGreater(b.f.width, 1490)
        self.assertGreater(b.f.height, 270)
        self.assertEqual(snap(91, 20, [100], 3), (90, 100))

    def test_frames(self):
        w = self.w
        for k, v in {
            "angle": 45,
            "opacity": 70,
            "wrap": False,
            "fit": 2,
            "width": 120,
            "height": 50,
            "vertical": 2,
            "border": 4,
            "style": 1,
            "radius": 5,
        }.items():
            w.change(k, v)
        self.assertLess(w.boxes()[0].label.scale(), 1)
        w.boxes()[1].setSelected(True)
        w.arrange(0)
        a, b = w.boxes()
        self.assertAlmostEqual(
            a.sceneBoundingRect().left(), b.sceneBoundingRect().left()
        )
        w.action("cut")
        self.assertFalse(w.boxes())
        w.action("paste")
        self.assertEqual(len(w.boxes()), 2)

    def test_preview(self):
        w = self.w
        w.new()
        seen = []

        def navigate():
            d = self.app.activeModalWidget()
            QTest.keyClick(d, Qt.Key_Left)
            seen.append(w.index)
            QTest.keyClick(d, Qt.Key_Escape)

        QTimer.singleShot(40, navigate)
        w.preview()
        self.assertEqual(seen, [0])
        self.assertEqual(w.index, 1)
        w.remove_page()
        self.assertEqual(len(w.pages), 2)

    def test_partial_text(self):
        w = self.w
        w.add()
        label = w.editing().label
        c = label.textCursor()
        c.setPosition(0)
        c.setPosition(3, c.MoveMode.KeepAnchor)
        label.setTextCursor(c)
        w.change("spacing", 1.8)
        w.format("FontPixelSize", 98)
        w.switch(1)
        w.switch(0)
        doc = w.boxes()[-1].label.document()
        first = doc.begin().begin()
        self.assertEqual(first.fragment().text(), "Νέο")
        self.assertEqual(first.fragment().charFormat().font().pixelSize(), 98)
        self.assertAlmostEqual(first.fragment().charFormat().fontLetterSpacing(), 1.8)
        first += 1
        self.assertEqual(first.fragment().charFormat().font().pixelSize(), 64)

    def test_paragraphs(self):
        w = self.w
        w.block("list", 2)
        self.assertTrue(w.boxes()[0].label.document().begin().textList())
        w.block("list", 0)
        self.assertIsNone(w.boxes()[0].label.document().begin().textList())
        w.block("align", 2)
        self.assertTrue(w.aligns[2].isChecked())

    def test_new_text(self):
        w = self.w
        w.new()
        w.add()
        QTest.keyClicks(w.view, "abc")
        self.assertEqual(w.boxes()[0].label.toPlainText(), "abc")
        w.commit()
        w.undo()
        self.assertEqual(w.boxes()[0].label.toPlainText(), "Νέο κείμενο")

    def test_style_buttons(self):
        for name, button in self.w.styles.items():
            button.click()
            self.assertTrue(button.isChecked(), name)
            button.click()
            self.assertFalse(button.isChecked(), name)

    def test_vertical_toolbar(self):
        w = self.w
        w.resize(1366, 768)
        w.panel.show()
        self.app.processEvents()
        self.assertLessEqual(w.width(), 1366)
        top, middle, bottom = w.vertical_buttons
        field = w.inputs["vertical"]
        box = w.scene.selectedItems()[0]
        y = box.label.y()
        middle.click()
        self.assertEqual(field.currentIndex(), 1)
        self.assertGreater(box.label.y(), y)
        mid_y = box.label.y()
        field.activated.emit(2)
        self.assertTrue(bottom.isChecked())
        self.assertAlmostEqual(box.label.y() - mid_y, mid_y - y)
        w.undo()
        self.assertTrue(middle.isChecked())
        w.redo()
        self.assertTrue(bottom.isChecked())
        w.boxes()[1].setSelected(True)
        self.assertFalse(any(btn.isChecked() for btn in w.vertical_buttons))
        top.click()
        self.assertEqual([b.f.vertical for b in w.boxes()], [0, 0])
        self.assertTrue(top.isChecked())
        w.scene.clearSelection()
        self.assertFalse(top.isEnabled())
