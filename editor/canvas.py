from math import atan2, degrees

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsRectItem,
    QGraphicsTextItem,
    QGraphicsView,
    QMenu,
)

from shared.ui import theme as t

from .images import draw
from .model import H, W, snap


class Box(QGraphicsRectItem):
    def __init__(self, owner, f):
        super().__init__()
        self.owner = owner
        self.f = f
        self.setFlags(
            QGraphicsItem.ItemIsSelectable
            | QGraphicsItem.ItemIsMovable
            | QGraphicsItem.ItemClipsChildrenToShape
        )
        self.setPen(QPen(Qt.NoPen))
        self.setPos(f.x, f.y)
        if not f.name:
            f.name = (
                ("Εικόνα" if f.source else "Κείμενο")
                + " "
                + str(len(owner.boxes()) + 1)
            )
        self.setToolTip(f.name)
        self.label = QGraphicsTextItem(self)
        if f.source:
            self.label.hide()
            self.layout()
            self.lock()
            return
        self.lock()
        self.label.document().setDocumentMargin(0)
        self.label.setHtml(f.html)
        for start, end, value in f.spacing:
            cur = QTextCursor(self.label.document())
            cur.setPosition(start)
            cur.setPosition(end, QTextCursor.KeepAnchor)
            fmt = QTextCharFormat()
            fmt.setFontLetterSpacingType(QFont.AbsoluteSpacing)
            fmt.setFontLetterSpacing(value)
            cur.mergeCharFormat(fmt)
        self.label.setAcceptedMouseButtons(Qt.NoButton)
        self.layout()
        self.label.document().contentsChanged.connect(self.changed)
        self.label.document().cursorPositionChanged.connect(
            lambda *_: owner.sync() if self.isSelected() else None
        )

    def lock(self):
        self.setSelected(False)
        self.setVisible(not self.f.hidden)
        for flag in (QGraphicsItem.ItemIsSelectable, QGraphicsItem.ItemIsMovable):
            self.setFlag(flag, not (self.f.back or self.f.frozen))
        self.setAcceptedMouseButtons(
            Qt.NoButton
            if self.f.back or self.f.frozen
            else Qt.LeftButton | Qt.RightButton
        )
        if self.f.back:
            self.setZValue(-1)

    def changed(self):
        self.layout()
        self.owner.timer.start(300)

    def layout(self):
        f = self.f
        if f.source:
            self.setRect(0, 0, f.width, f.height)
            self.setTransformOriginPoint(self.rect().center())
            self.setRotation(f.angle)
            self.setOpacity(f.opacity / 100)
            self.update()
            return
        a = max(1, f.width - f.left - f.right)
        b = max(1, f.height - f.top - f.bottom)
        width = a if f.wrap else -1
        if self.label.textWidth() != width:
            self.label.setTextWidth(width)
        r = self.label.boundingRect()
        if f.fit == 1:
            f.height = max(f.height, r.height() + f.top + f.bottom)
            b = f.height - f.top - f.bottom
        scale = (
            min(1, a / max(1, r.width()), b / max(1, r.height())) if f.fit == 2 else 1
        )
        self.label.setScale(scale)
        self.label.setPos(
            f.left, f.top + max(0, b - r.height() * scale) * f.vertical / 2
        )
        self.setRect(0, 0, f.width, f.height)
        self.setTransformOriginPoint(self.rect().center())
        self.setRotation(f.angle)
        self.setOpacity(f.opacity / 100)
        self.update()

    def paint(self, p, *args):
        f = self.f
        if f.source:
            draw(self, p)
            p.setBrush(Qt.NoBrush)
        else:
            p.setBrush(QColor(f.fill))
        p.setPen(
            QPen(
                QColor(f.stroke),
                f.border,
                [Qt.SolidLine, Qt.DashLine, Qt.DotLine][f.style],
            )
            if f.border
            else Qt.NoPen
        )
        m = f.border / 2
        p.drawRoundedRect(self.rect().adjusted(m, m, -m, -m), f.radius, f.radius)

    def edit(self, yes):
        self.label.setAcceptedMouseButtons(Qt.LeftButton if yes else Qt.NoButton)
        self.label.setTextInteractionFlags(
            Qt.TextEditorInteraction if yes else Qt.NoTextInteraction
        )
        if yes:
            self.label.setFocus()
        else:
            cur = self.label.textCursor()
            cur.clearSelection()
            self.label.setTextCursor(cur)

    def mouseDoubleClickEvent(self, e):
        if self.f.source:
            self.owner.crop_image()
            return
        self.edit(True)
        cur = self.label.textCursor()
        cur.setPosition(
            max(
                0,
                self.label.document()
                .documentLayout()
                .hitTest(self.label.mapFromScene(e.scenePos()), Qt.FuzzyHit),
            )
        )
        self.label.setTextCursor(cur)
        e.accept()

    def handles(self, k):
        w, h = self.f.width, self.f.height
        return [
            self.mapToScene(QPointF(x, y))
            for y in (0, h / 2, h)
            for x in (0, w / 2, w)
            if (x, y) != (w / 2, h / 2)
        ] + [self.mapToScene(QPointF(w / 2, -24 * k))]


class View(QGraphicsView):
    def __init__(self, o):
        super().__init__(o.scene)
        self.o = o
        self.setAcceptDrops(True)
        self.drag = None
        self.guides = []
        self.zoom = 1
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        self.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.setBackgroundBrush(QColor(t.WINDOW_BG))
        self.setDragMode(QGraphicsView.RubberBandDrag)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.mimeData().hasImage():
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        self.dragEnterEvent(e)

    def dropEvent(self, e):
        if self.o.read_mime(e.mimeData(), self.mapToScene(e.position().toPoint())):
            e.acceptProposedAction()

    def contextMenuEvent(self, e):
        b = self.itemAt(e.pos())
        if b and b.parentItem():
            b = b.parentItem()
        menu = QMenu(self)
        if b and not b.f.back and not b.f.frozen:
            if not b.isSelected():
                self.scene().clearSelection()
                b.setSelected(True)
            self.o.object_menu(menu)
            if b.f.source and len(self.scene().selectedItems()) == 1:
                menu.addSeparator()
                menu.addAction("Περικοπή", self.o.crop_image)
                menu.addAction("Αντικατάσταση", lambda: self.o.choose(True))
                menu.addAction("Ορισμός ως φόντο σκηνής", lambda: self.o.background(b))
        elif b and b.f.frozen:
            menu.addAction(
                "Ξεκλείδωμα", lambda: self.o.flag(self.o.members(b), "frozen", False)
            )
        else:
            menu = self.o.scene_menu()
            menu.addAction("Επικόλληση", lambda: self.o.action("paste"))
        bg = next((x for x in self.o.boxes() if x.f.back), None)
        if bg:
            menu.addAction("Αποδέσμευση φόντου", lambda: self.o.release_background(bg))
        if not menu.isEmpty():
            menu.exec(e.globalPos())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit()

    def fit(self):
        self.resetTransform()
        s = (
            min(max(10, self.width() - 32) / W, max(10, self.height() - 32) / H)
            * self.zoom
        )
        self.scale(s, s)
        self.o.percent.setText(f"{s:.0%}")

    def drawBackground(self, p, r):
        super().drawBackground(p, r)
        p.fillRect(r, QColor(t.WINDOW_BG))
        p.setBrush(self.scene().backgroundBrush())
        p.setPen(QPen(QColor(t.CARD_BORDER), 0))
        p.drawRect(QRectF(0, 0, W, H))

    def drawForeground(self, p, r):
        k = 1 / self.transform().m11()
        p.setBrush(Qt.white)
        p.setPen(QPen(QColor(t.PRIMARY), 0))
        for b in self.scene().selectedItems():
            pts = b.handles(k)
            p.setBrush(Qt.NoBrush)
            p.drawPolygon(b.mapToScene(b.rect()))
            p.setBrush(Qt.white)
            if len(self.scene().selectedItems()) == 1:
                p.drawLine(pts[1], pts[-1])
                for point in pts[:-1]:
                    p.drawRect(
                        QRectF(point.x() - 4 * k, point.y() - 4 * k, 8 * k, 8 * k)
                    )
                p.drawEllipse(pts[-1], 4 * k, 4 * k)
        for line in self.guides:
            p.drawLine(*line)

    def mousePressEvent(self, e):
        if self.o.painter_button.isChecked():
            self.o.painter_button.setChecked(False)
            target = self.itemAt(e.position().toPoint())
            if target and target.parentItem():
                target = target.parentItem()
            if (
                e.button() == Qt.LeftButton
                and target
                and not target.f.frozen
                and not target.f.back
                and bool(target.f.source) == bool(self.o.brush[0].source)
            ):
                self.scene().clearSelection()
                target.setSelected(True)
                self.o.apply_style()
            return
        if e.button() == Qt.RightButton:
            e.accept()
            return
        pos = self.mapToScene(e.position().toPoint())
        sel = self.scene().selectedItems()
        if e.button() == Qt.LeftButton and len(sel) == 1:
            b = sel[0]
            k = 1 / self.transform().m11()
            for i, point in enumerate(b.handles(k)):
                if (point - pos).manhattanLength() < 10 * k:
                    self.drag = (
                        b,
                        i,
                        b.sceneTransform().inverted()[0],
                        b.rect(),
                        b.sceneTransform(),
                    )
                    return
        for b in sel:
            if not b.contains(b.mapFromScene(pos)):
                b.edit(False)
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.drag:
            b, i, inv, r, tr = self.drag
            point = inv.map(self.mapToScene(e.position().toPoint()))
            f = b.f
            if i == 8:
                d = point - r.center()
                f.angle = (
                    degrees(atan2(d.y(), d.x()))
                    + 90
                    + degrees(atan2(tr.m12(), tr.m11()))
                ) % 360
            else:
                q = QRectF(r)
                if i in (0, 3, 5):
                    q.setLeft(min(point.x(), r.right() - 40))
                if i in (2, 4, 7):
                    q.setRight(max(40, point.x()))
                if i < 3:
                    q.setTop(min(point.y(), r.bottom() - 32))
                if i > 4:
                    q.setBottom(max(32, point.y()))
                if f.source and f.locked:
                    ratio = r.width() / r.height()
                    if i in (1, 6):
                        width = q.height() * ratio
                        q.setLeft(r.center().x() - width / 2)
                        q.setRight(r.center().x() + width / 2)
                    else:
                        h = q.width() / ratio
                        if i in (0, 2):
                            q.setTop(r.bottom() - h)
                        elif i in (5, 7):
                            q.setBottom(h)
                        else:
                            q.setTop(r.center().y() - h / 2)
                            q.setBottom(r.center().y() + h / 2)
                f.width, f.height = q.width(), q.height()
                b.setPos(tr.map(q.center()) - QPointF(q.width() / 2, q.height() / 2))
            b.layout()
            self.o.sync()
            self.viewport().update()
            return
        super().mouseMoveEvent(e)
        self.guides = []
        sel = self.scene().selectedItems()
        if (
            e.buttons() & Qt.LeftButton
            and len(sel) == 1
            and self.scene().mouseGrabberItem() is sel[0]
        ):
            b = sel[0]
            xs, ys = [0, W / 2, W], [0, H / 2, H]
            for other in self.o.boxes():
                if other != b:
                    r = other.sceneBoundingRect()
                    xs.extend([r.left(), r.center().x(), r.right()])
                    ys.extend([r.top(), r.center().y(), r.bottom()])
            r = b.sceneBoundingRect()
            tol = 5 / self.transform().m11()
            x, g = snap(r.x(), r.width(), xs, tol)
            y, h = snap(r.y(), r.height(), ys, tol)
            b.moveBy(x - r.x(), y - r.y())
            if g is not None:
                self.guides.append((QPointF(g, 0), QPointF(g, H)))
            if h is not None:
                self.guides.append((QPointF(0, h), QPointF(W, h)))
            self.viewport().update()

    def mouseReleaseEvent(self, e):
        if not self.drag:
            super().mouseReleaseEvent(e)
        self.drag = None
        self.guides = []
        self.viewport().update()
        self.o.commit()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape and self.o.painter_button.isChecked():
            self.o.painter_button.setChecked(False)
            return
        if self.o.editing() and e.key() != Qt.Key_Escape:
            return super().keyPressEvent(e)
        keys = {
            Qt.Key_Left: (-1, 0),
            Qt.Key_Right: (1, 0),
            Qt.Key_Up: (0, -1),
            Qt.Key_Down: (0, 1),
        }
        if e.key() in keys:
            d = 10 if e.modifiers() & Qt.ShiftModifier else 1
            for b in self.scene().selectedItems():
                b.moveBy(*(v * d for v in keys[e.key()]))
            self.o.commit()
        elif e.key() == Qt.Key_Escape:
            self.scene().clearSelection()
        else:
            super().keyPressEvent(e)
