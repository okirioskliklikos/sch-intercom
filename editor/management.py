"""Scene and object commands shared by toolbar and context menus."""

from copy import deepcopy
from uuid import uuid4

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QColorDialog,
    QFrame,
    QInputDialog,
    QListWidget,
    QMenu,
)

from .model import fresh_ids


class Scenes(QListWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.origin = None
        self.marker = QFrame(self.viewport())
        self.marker.setFrameShape(QFrame.HLine)
        self.marker.hide()
        self.setViewMode(self.ViewMode.IconMode)
        self.setFlow(self.Flow.TopToBottom)
        self.setWrapping(False)
        self.setMovement(self.Movement.Static)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.ElideRight)

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        if (
            event.button() == Qt.LeftButton
            and self.indexAt(event.position().toPoint()).isValid()
        ):
            self.origin = event.position().toPoint()

    def mouseMoveEvent(self, event):
        if self.origin is None:
            return super().mouseMoveEvent(event)
        if (
            event.position().toPoint() - self.origin
        ).manhattanLength() < QApplication.startDragDistance():
            return
        y = event.position().toPoint().y()
        scroll = self.verticalScrollBar()
        if y < 10:
            scroll.setValue(scroll.value() - scroll.singleStep())
        elif y > self.viewport().height() - 10:
            scroll.setValue(scroll.value() + scroll.singleStep())
        rects = [self.visualItemRect(self.item(i)) for i in range(self.count())]
        self.slot = sum(r.center().y() < y for r in rects)
        line = rects[self.slot].top() if self.slot < len(rects) else rects[-1].bottom()
        self.marker.setGeometry(0, line - 1, self.viewport().width(), 3)
        self.marker.show()

    def mouseReleaseEvent(self, event):
        moving = self.marker.isVisible()
        src = self.currentRow()
        self.marker.hide()
        self.origin = None
        super().mouseReleaseEvent(event)
        if moving and event.button() == Qt.LeftButton:
            self.owner.move_page(src, self.slot - int(self.slot > src))

    def contextMenuEvent(self, event):
        i = self.indexAt(event.pos()).row()
        if i >= 0:
            self.setCurrentRow(i)
        menu = self.owner.scene_menu()
        menu.exec(event.globalPos())


class Management:
    def changed_pages(self):
        self.load()
        self.commit()

    def move_page(self, src, dst):
        if src == dst or not (
            0 <= src < len(self.pages) and 0 <= dst < len(self.pages)
        ):
            return
        self.commit()
        self.pages.insert(dst, self.pages.pop(src))
        self.index = dst
        self.changed_pages()

    def copy_page(self):
        self.commit()
        page = deepcopy(self.pages[self.index])
        page.uid = uuid4().hex
        fresh_ids(page.frames)
        if page.name:
            page.name += " (αντίγραφο)"
        self.index += 1
        self.pages.insert(self.index, page)
        self.changed_pages()

    def page_property(self, key, value):
        self.commit()
        page = deepcopy(self.pages[self.index])
        setattr(page, key, value)
        self.pages[self.index] = page
        self.changed_pages()

    def name_page(self):
        name, ok = QInputDialog.getText(
            self, "Μετονομασία σκηνής", "Όνομα", text=self.pages[self.index].name
        )
        if ok:
            self.page_property("name", name.strip())

    def page_color(self):
        color = QColorDialog.getColor(
            QColor(self.pages[self.index].color), self, "Χρώμα φόντου"
        )
        if color.isValid():
            self.page_property("color", color.name())

    def scene_menu(self):
        m = QMenu("Σκηνή")
        m.addAction("Νέα σκηνή", self.new)
        m.addAction("Διπλασιασμός σκηνής", self.copy_page)
        m.addAction("Μετονομασία…", self.name_page)
        m.addAction("Χρώμα φόντου…", self.page_color)
        m.addSeparator()
        for step, label in [(-1, "Μετακίνηση πάνω"), (1, "Μετακίνηση κάτω")]:
            m.addAction(
                label,
                lambda checked=False, n=step: self.move_page(
                    self.index, self.index + n
                ),
            ).setEnabled(0 <= self.index + step < len(self.pages))
        m.addAction("Διαγραφή σκηνής", self.remove_page).setEnabled(len(self.pages) > 1)
        return m

    def members(self, box):
        return [
            b
            for b in self.boxes()
            if b is box or (box.f.group and b.f.group == box.f.group)
        ]

    def units(self):
        units = {}
        for b in self.boxes():
            if not b.f.back:
                units.setdefault(b.f.group or b.f.uid, []).append(b)
        return list(units.values())

    def reorder(self, units):
        for i, b in enumerate(b for unit in units for b in unit):
            b.setZValue(i + 1)
        self.commit()

    def step_layer(self, forward):
        units = self.units()
        if forward:
            units.reverse()
        for i in range(1, len(units)):
            if units[i][0].isSelected() and not units[i - 1][0].isSelected():
                units[i - 1], units[i] = units[i], units[i - 1]
        if forward:
            units.reverse()
        self.reorder(units)

    def group_selection(self, join):
        sel = [b for b in self.boxes() if b.isSelected()]
        key = uuid4().hex if join else ""
        for b in sel:
            b.f.group = key
        if join and sel:
            items = [b for b in self.boxes() if not b.f.back]
            last = items.index(sel[-1])
            self.reorder(
                [[b] for b in items[:last] if b not in sel]
                + [sel]
                + [[b] for b in items[last + 1 :]]
            )
        else:
            self.commit()

    def distribute(self, vertical):
        entries = []
        for unit in self.units():
            if not unit[0].isSelected():
                continue
            r = unit[0].sceneBoundingRect()
            for b in unit[1:]:
                r = r.united(b.sceneBoundingRect())
            entries.append(
                (r.y(), r.height(), unit) if vertical else (r.x(), r.width(), unit)
            )
        if len(entries) < 3:
            return
        entries.sort(key=lambda e: e[0])
        gap = (entries[-1][0] - entries[0][0] - sum(e[1] for e in entries[:-1])) / (
            len(entries) - 1
        )
        pos = entries[0][0]
        for start, width, unit in entries:
            for b in unit:
                b.moveBy(0, pos - start) if vertical else b.moveBy(pos - start, 0)
            pos += width + gap
        self.commit()

    def flag(self, items, key, state):
        self.scene.clearSelection()
        for b in items:
            setattr(b.f, key, state)
            b.lock()
        self.commit()

    def object_name(self, b):
        name, ok = QInputDialog.getText(
            self, "Μετονομασία αντικειμένου", "Όνομα", text=b.f.name
        )
        if ok and name.strip():
            b.f.name = name.strip()
            b.setToolTip(b.f.name)
            self.commit()

    def arm_brush(self):
        if self.painter_button.isChecked():
            self.pick_style()
            self.view.setFocus()

    def pick_style(self):
        b = self.scene.selectedItems()[0]
        cur = b.label.textCursor()
        if not b.f.source and not cur.hasSelection():
            cur.movePosition(QTextCursor.Start)
            cur.movePosition(QTextCursor.NextCharacter)
        self.brush = (deepcopy(b.f), cur.charFormat(), cur.blockFormat())

    def apply_style(self):
        f, fmt, block = self.brush
        for b in self.scene.selectedItems():
            if bool(b.f.source) != bool(f.source):
                continue
            fields = ["opacity", "radius", "border", "stroke", "style"]
            if f.source:
                fields += ["light", "contrast", "saturation", "mode"]
            else:
                fields += [
                    "fill",
                    "left",
                    "right",
                    "top",
                    "bottom",
                    "vertical",
                    "wrap",
                    "fit",
                ]
                c = QTextCursor(b.label.document())
                c.select(QTextCursor.Document)
                c.setCharFormat(fmt)
                c.mergeBlockFormat(block)
            for k in fields:
                setattr(b.f, k, getattr(f, k))
            b.layout()
        self.commit()

    def object_menu(self, m):
        m.clear()
        sel = self.scene.selectedItems()
        if sel:
            if len(sel) == 1:
                m.addAction("Μετονομασία…", lambda: self.object_name(sel[0]))
            for label, k in [
                ("Αντιγραφή", "copy"),
                ("Αποκοπή", "cut"),
                ("Διπλασιασμός", "duplicate"),
                ("Διαγραφή", "delete"),
            ]:
                m.addAction(label, lambda checked=False, cmd=k: self.action(cmd))
            m.addSeparator()
            m.addAction("Αντιγραφή μορφοποίησης", self.pick_style).setEnabled(
                len(sel) == 1
            )
            m.addAction("Εφαρμογή μορφοποίησης", self.apply_style).setEnabled(
                bool(
                    self.brush
                    and any(bool(b.f.source) == bool(self.brush[0].source) for b in sel)
                )
            )
            m.addAction("Ομαδοποίηση", lambda: self.group_selection(True)).setEnabled(
                len({b.f.group or b.f.uid for b in sel}) > 1
            )
            m.addAction(
                "Κατάργηση ομαδοποίησης", lambda: self.group_selection(False)
            ).setEnabled(any(b.f.group for b in sel))
            m.addAction("Κλείδωμα", lambda: self.flag(sel, "frozen", True))
            m.addAction("Απόκρυψη", lambda: self.flag(sel, "hidden", True))
            order = m.addMenu("Σειρά")
            order.addAction("Σε πρώτο πλάνο", lambda: self.layer(True))
            order.addAction("Ένα επίπεδο μπροστά", lambda: self.step_layer(True))
            order.addAction("Ένα επίπεδο πίσω", lambda: self.step_layer(False))
            order.addAction("Στο βάθος", lambda: self.layer(False))
            dist = m.addMenu("Ισομερής κατανομή")
            dist.setEnabled(len({b.f.group or b.f.uid for b in sel}) >= 3)
            dist.addAction("Οριζόντια", lambda: self.distribute(False))
            dist.addAction("Κατακόρυφα", lambda: self.distribute(True))
        m.addAction("Επικόλληση", lambda: self.action("paste"))
        for key, label in [("hidden", "Εμφάνιση"), ("frozen", "Ξεκλείδωμα")]:
            units = [u for u in self.units() if getattr(u[0].f, key)]
            if units:
                sub = m.addMenu(label)
                for unit in units:
                    sub.addAction(
                        " + ".join(b.f.name for b in unit),
                        lambda checked=False, u=unit, k=key: self.flag(u, k, False),
                    )
