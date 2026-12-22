import unittest
from unittest.mock import patch

from shared.ui.offscreen import use_offscreen

use_offscreen()
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QInputDialog, QMenu

from editor.__main__ import Editor


class ManagementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.w = Editor()
        self.w.show()
        self.app.processEvents()
        self.addCleanup(self.w.deleteLater)
        self.addCleanup(self.w.hide)

    def test_drag(self):
        w = self.w
        w.page_property("name", "Γιορτή")
        self.app.processEvents()
        v = w.list.viewport()
        a = w.list.visualItemRect(w.list.item(0)).center()
        b = w.list.visualItemRect(w.list.item(1)).bottomLeft() + QPoint(40, -3)
        QTest.mousePress(v, Qt.LeftButton, pos=a)
        QTest.mouseMove(v, b)
        QTest.mouseRelease(v, Qt.LeftButton, pos=b)
        self.assertEqual(w.index, 1)
        self.assertEqual(w.pages[1].name, "Γιορτή")
        w.undo()
        self.assertEqual(w.pages[0].name, "Γιορτή")
        w.redo()
        self.assertEqual(w.pages[1].name, "Γιορτή")

    def test_scene(self):
        w = self.w
        w.page_property("color", "#ff0000")
        w.copy_page()
        self.assertNotEqual(w.pages[0].uid, w.pages[1].uid)
        self.assertNotEqual(w.pages[0].frames[0].uid, w.pages[1].frames[0].uid)
        w.page_property("color", "#00ff00")
        self.assertEqual(
            w.render(w.list.iconSize()).toImage().pixelColor(1, 1).name(), "#00ff00"
        )
        w.switch(0)
        self.assertEqual(
            w.render(w.list.iconSize()).toImage().pixelColor(1, 1).name(), "#ff0000"
        )

    def test_group(self):
        w = self.w
        a, b = w.boxes()
        b.setSelected(True)
        w.group_selection(True)
        w.scene.clearSelection()
        a.setSelected(True)
        self.assertTrue(b.isSelected())
        before = b.y() - a.y()
        w.arrange(4)
        self.assertEqual(b.y() - a.y(), before)
        w.action("duplicate")
        self.assertNotEqual(w.boxes()[0].f.group, w.boxes()[-1].f.group)
        w.group_selection(False)
        self.assertFalse(w.boxes()[-1].f.group)
        w.undo()
        self.assertTrue(w.boxes()[-1].f.group)

    def test_menu(self):
        w = self.w
        b = w.boxes()[0]
        with patch.object(QInputDialog, "getText", return_value=("Τίτλος", True)):
            w.object_name(b)
        for k in ("frozen", "hidden"):
            w.flag([b], k, True)
            b.setSelected(True)
            self.assertFalse(b.isSelected())
            m = QMenu()
            w.object_menu(m)
            sub = next(a.menu() for a in m.actions() if a.menu())
            self.assertEqual(sub.actions()[0].text(), "Τίτλος")
            sub.actions()[0].trigger()
            self.assertFalse(getattr(b.f, k))

    def test_brush(self):
        w = self.w
        _a, b = w.boxes()
        w.painter_button.click()
        text = b.label.toPlainText()
        QTest.mouseClick(
            w.view.viewport(),
            Qt.LeftButton,
            pos=w.view.mapFromScene(b.sceneBoundingRect().center()),
        )
        self.assertFalse(w.painter_button.isChecked())
        self.assertEqual(b.label.toPlainText(), text)
        self.assertEqual(w.size.value(), 128)
        w.undo()
        self.assertEqual(w.size.value(), 68)

    def test_distribution_and_order(self):
        w = self.w
        w.add("Τρίτο", y=850)
        a, b, c = w.boxes()
        for box in (a, b, c):
            box.setSelected(True)
        w.distribute(True)
        self.assertEqual(b.y() - a.y(), c.y() - b.y())
        w.scene.clearSelection()
        a.setSelected(True)
        w.step_layer(True)
        self.assertEqual(w.boxes(), [b, a, c])
        w.step_layer(False)
        self.assertEqual(w.boxes(), [a, b, c])
