"""«Σειρά αιθουσών» στη σελίδα «Αίθουσες» (mockup seira-aithouson v1, εγκρίθηκε 9/12/2026).

Οι κάρτες γίνονται γραμμές σε μία κεντρική στήλη (ORDER_COLUMN). Η σειρά αλλάζει με
σύρσιμο από τη λαβή ή με ↑ ↓· «Αυτόματη σειρά», «Άκυρο», «Αποθήκευση». Η λογική
(αυτόματη σειρά, νέες αίθουσες, αποθήκευση) είναι στο `director/room_order.py`.
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget)

from director import room_order
from director.qt_gui import ElidedLabel, StatusDot, px
from director.security import RoomView, computers_text
from shared.room_names import short_room
from shared.ui import icons, theme

TITLE = "Σειρά αιθουσών"
MODE_AUTO = "Αυτόματη"
MODE_MANUAL = "Χειροκίνητη"
AUTO_BUTTON = "Αυτόματη σειρά"
CANCEL = "Άκυρο"
SAVE = "Αποθήκευση"
GRIP_TIP = "Σύρετε για αλλαγή σειράς"


def _repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def _set_flag(widget: QWidget, name: str, value: bool) -> None:
    text = "true" if value else "false"
    if widget.property(name) != text:
        widget.setProperty(name, text)
        _repolish(widget)


def _arrow(name: str, tip: str) -> QToolButton:
    button = QToolButton()
    button.setObjectName("orderArrow")
    button.setIcon(icons.icon(name, theme.TEXT_MUTED, disabled_color=theme.CARD_BORDER,
                              size=px(theme.ICON), stroke_width=2.0))
    button.setIconSize(QSize(px(theme.ICON), px(theme.ICON)))
    button.setFixedSize(px(30), px(30))
    button.setToolTip(tip)
    button.setAccessibleName(tip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    return button


class OrderRow(QFrame):
    """Γραμμή 44px: λαβή, αριθμός, κουκκίδα, όνομα, «N υπολογιστές», ↑ ↓."""

    def __init__(self, room: str, view: "RoomOrderView"):
        super().__init__()
        self.setObjectName("orderRow")
        self.room = room
        self.view = view
        self.setFixedHeight(px(theme.ORDER_ROW))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(px(10), 0, px(8), 0)
        layout.setSpacing(px(10))
        self.grip = QLabel()
        self.grip.setPixmap(icons.pixmap("grip", theme.CONTROL_BORDER, px(theme.ICON)))
        self.grip.setCursor(Qt.CursorShape.OpenHandCursor)
        self.grip.setToolTip(GRIP_TIP)
        self.grip.setStyleSheet("background: transparent;")
        self.number = QLabel()
        self.number.setObjectName("small")
        self.number.setMinimumWidth(px(26))
        self.number.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.dot = StatusDot(theme.ROOM_DOT_OFFLINE)
        self.name = ElidedLabel(short_room(room), tooltip=room)
        self.name.setObjectName("orderName")
        self.count = QLabel()
        self.count.setObjectName("small")
        self.up = _arrow("chevron_up", "Μετακίνηση πάνω")
        self.down = _arrow("chevron_down", "Μετακίνηση κάτω")
        self.up.clicked.connect(lambda: view.move(self.room, -1))
        self.down.clicked.connect(lambda: view.move(self.room, +1))
        layout.addWidget(self.grip)
        layout.addWidget(self.number)
        layout.addWidget(self.dot)
        layout.addWidget(self.name, 1)
        layout.addWidget(self.count)
        layout.addSpacing(px(2))
        layout.addWidget(self.up)
        layout.addWidget(self.down)
        self.grip.mousePressEvent = self._grip_press
        self.grip.mouseMoveEvent = self._grip_move
        self.grip.mouseReleaseEvent = self._grip_release

    def update_state(self, index: int, total: int, view: RoomView | None) -> None:
        self.number.setText(f"{index + 1}.")
        self.up.setEnabled(index > 0)
        self.down.setEnabled(index < total - 1)
        online = bool(view and view.online)
        self.dot.set_color(theme.ROOM_DOT_ONLINE if online else theme.ROOM_DOT_OFFLINE)
        self.count.setText(computers_text(len(view.computers)) if view else "")

    # --- σύρσιμο από τη λαβή ---------------------------------------------------------
    def _grip_press(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.grip.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.view.drag_start(self.room)

    def _grip_move(self, event) -> None:
        self.view.drag_to(self.room, event.globalPosition().toPoint())

    def _grip_release(self, _event) -> None:
        self.grip.setCursor(Qt.CursorShape.OpenHandCursor)
        self.view.drag_end(self.room)


class RoomOrderView(QWidget):
    """Η λειτουργία σειράς: γραμμή εργαλείων και στήλη γραμμών.

    ``rooms()``: οι τρέχουσες αίθουσες (RoomView, ήδη στη σειρά της σελίδας)·
    ``store``: `room_order.RoomOrderStore` (None = η ενεργή της εφαρμογής)·
    ``on_close(saved)``: μετά από «Άκυρο» ή «Αποθήκευση».
    """

    changed = Signal()

    def __init__(self, rooms: Callable[[], list[RoomView]], *,
                 store: room_order.RoomOrderStore | None = None,
                 on_close: Callable[[bool], None] | None = None, parent=None):
        super().__init__(parent)
        self._rooms = rooms
        self._store = store
        self.on_close = on_close
        self.order: list[str] = []
        self.views: dict[str, RoomView] = {}
        self.rows: dict[str, OrderRow] = {}
        self.moved: str | None = None
        self.dragging: str | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(px(theme.CARD_SPACING))
        bar = QWidget()
        toolbar = QHBoxLayout(bar)
        toolbar.setContentsMargins(px(2), 0, px(2 + theme.SCROLL_GAP + theme.SCROLLBAR), 0)
        toolbar.setSpacing(px(10))
        self.title = QLabel(TITLE)
        self.title.setObjectName("orderTitle")
        self.mode = QLabel(MODE_AUTO)
        self.mode.setObjectName("orderMode")
        self.auto_button = QPushButton(AUTO_BUTTON)
        self.auto_button.setObjectName("pill")
        self.auto_button.setIcon(icons.icon("restore", theme.TEXT, disabled_color=theme.TEXT_MUTED,
                                            size=px(theme.ICON), stroke_width=1.8))
        self.auto_button.setIconSize(QSize(px(theme.ICON), px(theme.ICON)))
        self.cancel_button = QPushButton(CANCEL)
        self.cancel_button.setObjectName("secondaryAction")
        self.save_button = QPushButton(SAVE)
        self.save_button.setObjectName("primaryAction")
        for button in (self.auto_button, self.cancel_button, self.save_button):
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.auto_button.clicked.connect(self.reset_auto)
        self.cancel_button.clicked.connect(self.cancel)
        self.save_button.clicked.connect(self.save)
        toolbar.addWidget(self.title)
        toolbar.addWidget(self.mode, 0, Qt.AlignmentFlag.AlignVCenter)
        toolbar.addStretch(1)
        toolbar.addWidget(self.auto_button)
        toolbar.addWidget(self.cancel_button)
        toolbar.addWidget(self.save_button)
        layout.addWidget(bar)

        body = QWidget()
        body.setObjectName("orderBody")
        outer = QHBoxLayout(body)
        outer.setContentsMargins(0, 0, px(theme.SCROLL_GAP), px(8))
        outer.addStretch(1)
        self.column = QWidget()
        self.column.setObjectName("orderColumn")
        self.column.setMaximumWidth(px(theme.ORDER_COLUMN))
        self.column.setMinimumWidth(min(px(theme.ORDER_COLUMN), px(360)))
        self.column_layout = QVBoxLayout(self.column)
        self.column_layout.setContentsMargins(0, 0, 0, 0)
        self.column_layout.setSpacing(px(theme.ORDER_ROW_GAP))
        self.column_layout.addStretch(1)
        outer.addWidget(self.column, 100)
        outer.addStretch(1)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(body)
        layout.addWidget(self.scroll, 1)

    # --- δεδομένα ---------------------------------------------------------------------
    @property
    def store(self) -> room_order.RoomOrderStore | None:
        return self._store if self._store is not None else room_order.active()

    def _saved_order(self, names: list[str]) -> list[str]:
        store = self.store
        return store.sort(names) if store is not None else room_order.auto_order(names)

    def open(self) -> None:
        """Ξεκινά από την αποθηκευμένη σειρά."""
        rooms = self._rooms()
        self.views = {room.room: room for room in rooms}
        self.order = self._saved_order(list(self.views))
        self.moved = None
        self._rebuild()

    def refresh(self) -> None:
        """Ζωντανή ανανέωση: κουκκίδες/πλήθη· νέες αίθουσες στη θέση της αυτόματης σειράς,
        όσες χάθηκαν φεύγουν. Η σειρά του χρήστη μένει."""
        rooms = self._rooms()
        self.views = {room.room: room for room in rooms}
        order = room_order.merge(list(self.views), self.order)
        if order != self.order or set(order) != set(self.rows):
            self.order = order
            self._rebuild()
        else:
            self._update()

    def is_manual(self) -> bool:
        return self.order != room_order.auto_order(self.order)

    def is_dirty(self) -> bool:
        return self.order != self._saved_order(list(self.views))

    def _rebuild(self) -> None:
        for row in self.rows.values():
            self.column_layout.removeWidget(row)
            row.hide()
            row.deleteLater()
        self.rows = {}
        for room in self.order:
            row = OrderRow(room, self)
            self.rows[room] = row
            self.column_layout.insertWidget(self.column_layout.count() - 1, row)
        self._update()

    def _place(self) -> None:
        """Ξανατοποθετεί τις υπάρχουσες γραμμές στη σειρά ``order`` (χωρίς νέα widgets)."""
        for row in self.rows.values():
            self.column_layout.removeWidget(row)
        for index, room in enumerate(self.order):
            self.column_layout.insertWidget(index, self.rows[room])
        self._update()

    def _update(self) -> None:
        total = len(self.order)
        for index, room in enumerate(self.order):
            row = self.rows[room]
            row.update_state(index, total, self.views.get(room))
            _set_flag(row, "moved", room == self.moved)
            _set_flag(row, "lifted", room == self.dragging)
        manual = self.is_manual()
        self.mode.setText(MODE_MANUAL if manual else MODE_AUTO)
        _set_flag(self.mode, "manual", manual)
        self.auto_button.setEnabled(manual)
        self.save_button.setEnabled(self.is_dirty())
        self.changed.emit()

    # --- ενέργειες --------------------------------------------------------------------
    def move(self, room: str, step: int) -> None:
        if room not in self.order:
            return
        index = self.order.index(room)
        self.move_to(room, index + step)

    def move_to(self, room: str, target: int) -> None:
        index = self.order.index(room)
        target = max(0, min(len(self.order) - 1, target))
        if target == index:
            return
        self.order.insert(target, self.order.pop(index))
        self.moved = room
        self._place()
        row = self.rows[room]
        self.scroll.ensureWidgetVisible(row, 0, px(20))

    def reset_auto(self) -> None:
        self.order = room_order.auto_order(self.order)
        self.moved = None
        self._place()

    def cancel(self) -> None:
        self.dragging = None
        if self.on_close is not None:
            self.on_close(False)

    def save(self) -> None:
        store = self.store
        if store is not None:
            store.save(list(self.order), list(self.views))
        else:
            room_order.activate(room_order.RoomOrderStore(None))
            room_order.active().save(list(self.order), list(self.views))
        self.dragging = None
        if self.on_close is not None:
            self.on_close(True)

    # --- σύρσιμο -----------------------------------------------------------------------
    def drag_start(self, room: str) -> None:
        self.dragging = room
        self.moved = room
        row = self.rows.get(room)
        if row is not None:
            shadow = QGraphicsDropShadowEffect(row)
            shadow.setBlurRadius(px(22))
            shadow.setOffset(0, px(8))
            shadow.setColor(QColor(31, 41, 55, 56))
            row.setGraphicsEffect(shadow)
        self._update()

    def drag_to(self, room: str, global_pos) -> None:
        if self.dragging != room or not self.order:
            return
        local = self.column.mapFromGlobal(global_pos)
        pitch = px(theme.ORDER_ROW) + self.column_layout.spacing()
        target = int(local.y() // pitch) if local.y() >= 0 else 0
        self.move_to(room, target)
        # Αυτόματη κύλιση όταν η λαβή φτάνει στις άκρες της ορατής περιοχής.
        viewport = self.scroll.viewport()
        y = viewport.mapFromGlobal(global_pos).y()
        bar = self.scroll.verticalScrollBar()
        if y < px(30):
            bar.setValue(bar.value() - px(20))
        elif y > viewport.height() - px(30):
            bar.setValue(bar.value() + px(20))

    def drag_end(self, room: str) -> None:
        row = self.rows.get(room)
        if row is not None:
            row.setGraphicsEffect(None)
        self.dragging = None
        self._update()

    def names(self) -> list[str]:
        """Τα ονόματα των γραμμών όπως φαίνονται (για δοκιμές)."""
        return [self.rows[room].name.full_text for room in self.order]


__all__ = ["RoomOrderView", "OrderRow", "TITLE", "MODE_AUTO", "MODE_MANUAL"]
