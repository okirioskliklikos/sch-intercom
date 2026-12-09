"""Κεντρική → πλαίσιο «Κείμενο» της ανακοίνωσης (Α4, PySide6).

Mockup Α4 (``docs/mockups/live-announcement-a4.html`` #m-with/#m-live/#m-closed), ui-style.md §12:

- Κεφαλίδα «Κείμενο» με βέλος ανάπτυξης· συμπτυγμένο δείχνει δεξιά την επιλογή.
- «Προβολή:» Χωρίς κείμενο / Μαζί με την ανακοίνωση / Στο τέλος (σε μία γραμμή, ποτέ
  αναδίπλωση). Με «Χωρίς κείμενο» το πεδίο είναι κλειδωμένο.
- Χωρίς μετρητή χαρακτήρων· όριο ασφαλείας 5.000 (shared.announcement_text).
- Όσο διαρκεί η ανακοίνωση όλα κλειδώνουν (γκρι)· μετά επιστρέφει στο «Χωρίς κείμενο» και
  αδειάζει (απόφαση χρήστη).
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QLayout,
                               QPlainTextEdit, QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from shared import announcement_text as at
from shared.ui import icons, theme

TITLE = "Κείμενο"
LABEL = "Προβολή:"
UNAVAILABLE = "Μη διαθέσιμο όσο εκτελείται σενάριο"
PLACEHOLDER = "Προαιρετικό κείμενο για τις οθόνες των αιθουσών"
ORDER = (at.MODE_NONE, at.MODE_WITH, at.MODE_END)


def _px(value: float) -> int:
    from director.qt_gui import px
    return px(value)


def _repolish(widget: QWidget, **properties) -> None:
    from director.qt_gui import _repolish as repolish
    repolish(widget, **properties)


class FlowLayout(QLayout):
    """Στοιχεία στη σειρά· όσα δεν χωρούν πάνε στην επόμενη γραμμή (στενή κάρτα).

    Τα κουμπιά δεν αναδιπλώνουν ποτέ το κείμενό τους· αναδιπλώνεται μόνο η σειρά τους, ώστε
    η κάρτα «Ανακοίνωση» να μη φαρδαίνει πάνω από το ``ANNOUNCE_MIN_WIDTH``.
    """

    def __init__(self, parent=None, spacing: int = 0):
        super().__init__(parent)
        self._items = []
        self._spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:   # noqa: N802 (Qt)
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index):   # noqa: N802 (Qt)
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):   # noqa: N802 (Qt)
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):   # noqa: N802 (Qt)
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:   # noqa: N802 (Qt)
        return True

    def heightForWidth(self, width: int) -> int:   # noqa: N802 (Qt)
        return self._arrange(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect: QRect) -> None:   # noqa: N802 (Qt)
        super().setGeometry(rect)
        self._arrange(rect, apply=True)

    def sizeHint(self) -> QSize:   # noqa: N802 (Qt)
        width = sum(item.sizeHint().width() for item in self._items) \
            + self._spacing * max(0, len(self._items) - 1)
        height = max((item.sizeHint().height() for item in self._items), default=0)
        return QSize(width, height)

    def minimumSize(self) -> QSize:   # noqa: N802 (Qt)
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _arrange(self, rect: QRect, *, apply: bool) -> int:
        x, y, line = rect.x(), rect.y(), 0
        for item in self._items:
            hint = item.sizeHint()
            if x > rect.x() and x + hint.width() > rect.right() + 1:
                x, y, line = rect.x(), y + line + self._spacing, 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._spacing
            line = max(line, hint.height())
        return y + line - rect.y()


class AnnouncementTextBox(QWidget):
    """``value()`` → {"text", "mode"} ή None· ``set_locked`` κατά την ανακοίνωση· ``reset``."""

    def __init__(self, *, expanded: bool = True,
                 on_expanded: Callable[[bool], None] | None = None, parent=None):
        super().__init__(parent)
        from director.qt_gui import fit_tab_text
        self.on_expanded = on_expanded
        self.locked = False
        #: k14/k15: όσο τρέχει σενάριο το κείμενο δεν είναι διαθέσιμο (γκρι, κλειστό).
        self.unavailable = False
        self.mode = at.MODE_NONE
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(_px(10))
        line = QFrame()
        line.setObjectName("dialogSeparator")
        line.setFixedHeight(1)
        outer.addWidget(line)
        outer.addSpacing(_px(4))

        # Κεφαλίδα: βέλος + εικονίδιο + «Κείμενο», δεξιά η επιλογή όταν είναι συμπτυγμένο.
        self.header = QPushButton()
        self.header.setObjectName("textBoxToggle")
        self.header.setFlat(True)
        self.header.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header.setStyleSheet("QPushButton#textBoxToggle { border: none; background: "
                                  "transparent; padding: 0; text-align: left; }")
        row = QHBoxLayout(self.header)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(_px(8))
        self.chevron = QLabel()
        self.icon = QLabel()
        self.icon.setPixmap(icons.pixmap("text_lines", theme.TEXT, _px(theme.ICON)))
        title = QLabel(TITLE)
        title.setObjectName("textBoxHeader")
        self.title = title
        self.summary = QLabel()
        self.summary.setObjectName("muted")
        row.addWidget(self.chevron)
        row.addWidget(self.icon)
        row.addWidget(title)
        row.addStretch(1)
        row.addWidget(self.summary)
        self.header.clicked.connect(lambda: self.set_expanded(not self.expanded))
        outer.addWidget(self.header)
        self.header.setFixedHeight(max(title.sizeHint().height(), _px(theme.ICON)) + _px(4))

        self.body = QWidget()
        body = QVBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(_px(10))
        choices_host = QWidget()
        choices = FlowLayout(choices_host, spacing=_px(8))
        label = QLabel(LABEL)
        label.setObjectName("muted")
        choices.addWidget(label)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QPushButton] = {}
        for mode in ORDER:
            button = QPushButton(at.MODE_LABELS[mode])
            button.setObjectName("tab")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            # Ποτέ αναδίπλωση (απόφαση χρήστη στο mockup): πλάτος για το έντονο κείμενο.
            fit_tab_text(button)
            button.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            button.clicked.connect(lambda _=False, m=mode: self.set_mode(m))
            self.group.addButton(button)
            self.buttons[mode] = button
            choices.addWidget(button)
        label.setFixedHeight(self.buttons[at.MODE_NONE].sizeHint().height())
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        host_policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        host_policy.setHeightForWidth(True)
        choices_host.setSizePolicy(host_policy)
        body.addWidget(choices_host)
        self.edit = QPlainTextEdit()
        self.edit.setObjectName("announceText")
        self.edit.setPlaceholderText(PLACEHOLDER)
        self.edit.setTabChangesFocus(True)
        self.edit.setFixedHeight(_px(96))     # ~3 γραμμές· περισσότερο κείμενο με κύλιση
        self.edit.textChanged.connect(self._limit)
        body.addWidget(self.edit)
        outer.addWidget(self.body)

        self.expanded = expanded
        self.set_mode(at.MODE_NONE)
        self._apply_expanded()

    # --- κατάσταση ----------------------------------------------------------------------
    def value(self) -> dict | None:
        if self.mode == at.MODE_NONE or self.unavailable:
            return None
        text = at.normalize(self.edit.toPlainText())
        if not text:
            return None
        return {"text": text, "mode": self.mode}

    def set_mode(self, mode: str) -> None:
        if self.locked and mode != self.mode:
            self.buttons[self.mode].setChecked(True)
            return
        self.mode = mode
        self.buttons[mode].setChecked(True)
        self._apply_lock()
        if mode != at.MODE_NONE and self.isVisible() and not self.locked:
            self.edit.setFocus()

    def set_text(self, text: str) -> None:
        self.edit.setPlainText(text)

    def set_locked(self, locked: bool) -> None:
        if locked == self.locked:
            return
        self.locked = locked
        self._apply_lock()

    def reset(self) -> None:
        """Μετά από κάθε ανακοίνωση: «Χωρίς κείμενο» και κενό πεδίο."""
        self.locked = False
        self.edit.clear()
        self.set_mode(at.MODE_NONE)

    def set_unavailable(self, unavailable: bool) -> None:
        """k14/k15: γκρι γραμμή «Κείμενο», δεν ανοίγει, δεξιά «Μη διαθέσιμο όσο…»."""
        if unavailable == self.unavailable:
            return
        self.unavailable = unavailable
        self.header.setEnabled(not unavailable)
        self.header.setCursor(Qt.CursorShape.ArrowCursor if unavailable
                              else Qt.CursorShape.PointingHandCursor)
        _repolish(self.title, unavailable="true" if unavailable else "false")
        self._apply_expanded()

    def set_expanded(self, expanded: bool) -> None:
        if expanded == self.expanded:
            return
        self.expanded = expanded
        self._apply_expanded()
        if self.on_expanded is not None:
            self.on_expanded(expanded)

    # --- εσωτερικά ----------------------------------------------------------------------
    def _apply_lock(self) -> None:
        for mode, button in self.buttons.items():
            button.setEnabled(not self.locked or mode == self.mode)
        editable = not self.locked and self.mode != at.MODE_NONE
        self.edit.setReadOnly(not editable)
        self.edit.setFocusPolicy(Qt.FocusPolicy.StrongFocus if editable
                                 else Qt.FocusPolicy.NoFocus)
        _repolish(self.edit, locked="false" if editable else "true")
        self._update_summary()

    def _apply_expanded(self) -> None:
        open_ = self.expanded and not self.unavailable
        self.body.setVisible(open_)
        grey = theme.CONTROL_BORDER if self.unavailable else None
        self.chevron.setPixmap(icons.pixmap("chevron_down" if open_ else "chevron_right",
                                            grey or theme.TEXT_MUTED, _px(16)))
        self.icon.setPixmap(icons.pixmap("text_lines", grey or theme.TEXT, _px(theme.ICON)))
        self._update_summary()

    def _update_summary(self) -> None:
        if self.unavailable:
            self.summary.setText(UNAVAILABLE)
            return
        self.summary.setText("" if self.expanded else at.MODE_LABELS[self.mode])

    def _limit(self) -> None:
        text = self.edit.toPlainText()
        if len(text) > at.MAX_TEXT_CHARS:
            cursor = self.edit.textCursor()
            position = min(cursor.position(), at.MAX_TEXT_CHARS)
            self.edit.blockSignals(True)
            self.edit.setPlainText(text[:at.MAX_TEXT_CHARS])
            self.edit.blockSignals(False)
            cursor = self.edit.textCursor()
            cursor.setPosition(position)
            self.edit.setTextCursor(cursor)

    def dump(self) -> dict:
        return {"mode": self.mode, "text": self.edit.toPlainText(), "locked": self.locked,
                "expanded": self.expanded, "unavailable": self.unavailable,
                "enabled": [mode for mode, button in self.buttons.items()
                            if button.isEnabled()]}


__all__ = ["AnnouncementTextBox"]
