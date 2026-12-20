"""Κοινές κάρτες συζητήσεων του Manager και του Client."""

from datetime import datetime
from math import ceil
from PySide6.QtGui import QFontMetricsF
from PySide6.QtCore import Qt, QSize, Signal, QTimer
from PySide6.QtWidgets import (
    QWidget,
    QFrame,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QPushButton,
    QPlainTextEdit,
    QScrollArea,
    QLineEdit,
    QSizePolicy,
)
from shared.ui import theme as t, icons

CENTER = Qt.AlignmentFlag.AlignCenter
DAYS = ("Δευτέρα", "Τρίτη", "Τετάρτη", "Πέμπτη", "Παρασκευή", "Σάββατο", "Κυριακή")


def date_text(at, divider=False):
    dt = datetime.fromisoformat(at)
    diff = (datetime.now().date() - dt.date()).days
    if not diff:
        return "Σήμερα" if divider else dt.strftime("%H:%M")
    if diff == 1:
        return "Χθες" if divider else "χθες"
    day = DAYS[dt.weekday()]
    return (day + " " + dt.strftime("%d/%m")) if divider else (day if diff < 7 else dt.strftime("%d/%m"))


def label(text, color=t.TEXT, size=16, bold=False, *, spaced=False):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    spacing = "letter-spacing:0.35px;" if spaced else ""
    w.setStyleSheet(
        f"background:transparent;color:{color};font-size:{size}px;font-weight:{600 if bold else 400};{spacing}"
    )
    return w


def pill(text):
    w = label(text, t.PRIMARY, 14, True)
    w.setStyleSheet(
        f"background:{t.PRIMARY_LIGHT};color:{t.PRIMARY};border-radius:11px;padding:1px 9px;font-size:14px;font-weight:600;"
    )
    w.setAlignment(CENTER)
    w.setFixedHeight(22)
    return w


def badge(button, count):
    w = button.findChild(QLabel, "unread")
    if w is None:
        w = QLabel(button)
        w.setObjectName("unread")
        w.setAlignment(CENTER)
        w.setStyleSheet(
            f"background:{t.PRIMARY};color:{t.CARD_BG};border-radius:10px;font-size:13px;font-weight:600;"
        )
        w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    w.setText(str(count))
    w.setFixedSize(max(20, len(str(count)) * 9 + 6), 20)
    w.move(button.width() - w.width() - 12, (button.height() - 20) // 2)
    w.setVisible(bool(count))


def empty_icon():
    icon = label("")
    icon.setPixmap(icons.pixmap("messages", t.TEXT_MUTED, 26))
    return icon


def action(text, icon=None, primary=False):
    w = QPushButton(text)
    color = t.CARD_BG if primary else t.PRIMARY
    w.setStyleSheet(
        f"QPushButton{{background:{t.PRIMARY if primary else 'transparent'};color:{color};"
        f"border:none;border-radius:6px;padding:6px 12px;font-size:16px;font-weight:600;}}"
        f"QPushButton:hover{{background:{t.PRIMARY_DARK if primary else t.PRIMARY_LIGHT};}}"
    )
    if icon:
        w.setIcon(icons.icon(icon, color, size=18))
        w.setIconSize(QSize(18, 18))
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    return w


def emblem(group):
    w = QLabel()
    w.setFixedSize(40, 40)
    w.setAlignment(CENTER)
    w.setPixmap(icons.pixmap("users" if group else "user", t.OK_TEXT if group else t.PRIMARY, 18))
    w.setStyleSheet(f"background:{t.OK_LIGHT if group else t.PRIMARY_LIGHT};border-radius:20px;")
    return w


def membership_event(text, stamp, available):
    frame = QFrame()
    frame.setObjectName("membershipEvent")
    frame.setMinimumHeight(27)
    frame.setStyleSheet(
        f"QFrame#membershipEvent{{border:1px dashed {t.CARD_BORDER};border-radius:13px;}}"
    )
    row = QHBoxLayout(frame)
    row.setContentsMargins(12, 3, 12, 3)
    row.setSpacing(6)
    symbol = label("")
    symbol.setPixmap(icons.pixmap("users", t.TEXT_MUTED, 16))
    row.addWidget(symbol)
    detail = label(text + " · " + stamp, t.TEXT_MUTED, 14)
    detail.ensurePolished()
    width = max(120, available - 48)
    if detail.sizeHint().width() > width:
        detail.setFixedWidth(width)
        detail.setWordWrap(True)
    row.addWidget(detail)
    return frame


def card():
    w = QFrame()
    w.setObjectName("chatCard")
    w.setStyleSheet(
        f"QFrame#chatCard{{background:{t.CARD_BG};border:1px solid {t.CARD_BORDER};border-radius:9px;}}"
    )
    box = QVBoxLayout(w)
    box.setContentsMargins(10, 10, 10, 10)
    box.setSpacing(6)
    return w, box


def scroll():
    w = QScrollArea()
    w.setWidgetResizable(True)
    w.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    w.setStyleSheet(f"QScrollArea{{background:{t.CARD_BG};border:none;}}")
    return w


def clear(box):
    while box.count():
        item = box.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout():
            clear(item.layout())


class Editor(QPlainTextEdit):
    submit = Signal()

    def keyPressEvent(self, e):
        if (
            e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and not e.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            self.submit.emit()
        else:
            super().keyPressEvent(e)


class ChatPanel(QWidget):
    def __init__(self, manager=False):
        super().__init__()
        self.manager = manager
        self.key = None
        self.rows = []
        self.drafts = {}
        self.me = "manager"
        self.signature = None
        self.loading = False
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)
        self.left, left = card()
        if manager:
            root.addWidget(self.left)
        else:
            root.addWidget(self.left, 1, Qt.AlignmentFlag.AlignTop)
        self.search = QLineEdit()
        if manager:
            self.left.setFixedWidth(360)
            left.setContentsMargins(9, 14, 9, 10)
            left.setSpacing(10)
            head = QHBoxLayout()
            head.setContentsMargins(8, 0, 8, 0)
            head.addWidget(label("Συζητήσεις", size=18, bold=True, spaced=True), 1)
            self.new = action("Νέα", "plus", True)
            self.new.setMinimumSize(88, 34)
            head.addWidget(self.new)
            left.addLayout(head)
            self.search.setObjectName("field")
            self.search.setPlaceholderText("Αναζήτηση")
            self.search.addAction(
                icons.icon("search", t.TEXT_MUTED, size=18),
                QLineEdit.ActionPosition.LeadingPosition,
            )
            self.search.setStyleSheet(
                "QLineEdit#field{min-height:34px;max-height:34px;font-size:16px;padding-left:9px;}"
            )
            self.search.setFixedHeight(36)
            self.search.textChanged.connect(self.render_list)
            search_row = QHBoxLayout()
            search_row.setContentsMargins(8, 0, 8, 0)
            search_row.addWidget(self.search)
            left.addLayout(search_row)
        self.listing = scroll()
        left.addWidget(self.listing, 1)
        self.right, right = card()
        root.addWidget(self.right, 1)
        self.placeholder = QWidget()
        empty = QVBoxLayout(self.placeholder)
        empty.addStretch()
        empty.addWidget(empty_icon(), 0, CENTER)
        empty.addWidget(label("Επιλέξτε ή ξεκινήστε μια συζήτηση", t.TEXT_MUTED), 0, CENTER)
        empty.addStretch()
        right.addWidget(self.placeholder, 1)
        self.header = QWidget()
        self.head = QHBoxLayout(self.header)
        self.head.setContentsMargins(7, 3, 4, 9)
        self.header.setObjectName("chatHeader")
        self.header.setStyleSheet(f"QWidget#chatHeader{{border-bottom:1px solid {t.CARD_BORDER};}}")

        right.addWidget(self.header)
        self.thread = scroll()
        right.addWidget(self.thread, 1)
        self.thread.verticalScrollBar().valueChanged.connect(self.top)
        self.error = label("", t.LIVE, 14)
        self.error.setWordWrap(True)
        self.error.hide()
        right.addWidget(self.error)
        self.footer = QWidget()
        bar = QHBoxLayout(self.footer)
        bar.setContentsMargins(4, 10, 4, 2)
        self.footer.setObjectName("chatFooter")
        self.footer.setStyleSheet(f"QWidget#chatFooter{{border-top:1px solid {t.CARD_BORDER};}}")
        self.edit = Editor()
        self.edit.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.edit.setPlaceholderText("Γράψτε μήνυμα…")
        self.edit.setStyleSheet(
            f"QPlainTextEdit{{background:{t.CARD_BG};color:{t.TEXT};border:1px solid {t.CONTROL_BORDER};"
            f"border-radius:6px;padding:6px;font-size:16px;}}"
            f"QPlainTextEdit:focus{{border:2px solid {t.PRIMARY};padding:5px;}}"
        )
        bar.addWidget(self.edit, 1)
        self.count = label("", t.TEXT_MUTED, 13)
        bar.addWidget(self.count)
        self.send = action("Αποστολή", "send", True)
        self.send.setFixedSize(140, 42)
        bar.addWidget(self.send)
        self.edit.textChanged.connect(self.typing)
        self.edit.submit.connect(self.submit)
        self.send.clicked.connect(self.submit)
        right.addWidget(self.footer)
        self.typing()
        self.select(None)

    def typing(self):
        text = self.edit.toPlainText()
        if self.key:
            self.drafts[self.key] = text
        self.count.setText(f"{len(text)}/500" if text else "")
        self.count.setVisible(bool(text))
        self.edit.setFixedHeight(42 + min(3, text.count("\n")) * 22)
        self.send.setEnabled(0 < len(text.strip()) <= 500)

    def select(self, key):
        self.key = key
        self.signature = None
        self.left.setVisible(self.manager or not key)
        self.right.setVisible(self.manager or bool(key))
        self.placeholder.setVisible(not key)
        for w in (self.header, self.thread, self.footer):
            w.setVisible(bool(key))
        self.edit.setReadOnly(False)
        self.edit.setPlainText(self.drafts.get(key, ""))
        self.error.hide()
        self.render_list()

    def render_list(self):
        body = QWidget()
        box = QVBoxLayout(body)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        for row in self.rows:
            if self.search.text().casefold() not in row["title"].casefold():
                continue
            b = QPushButton()
            b.setFixedHeight(62)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(
                "QPushButton{border:none;border-radius:6px;background:"
                + (t.PRIMARY_LIGHT if self.key == row["id"] else t.CARD_BG)
                + ";}QPushButton:hover{background:"
                + t.CODE_BOX_BG
                + ";}"
            )
            b.clicked.connect(lambda _, k=row["id"]: self.select(k))
            line = QHBoxLayout(b)
            line.setContentsMargins(8, 7, 8, 7)
            line.setSpacing(10)
            icon = emblem(row["kind"] == "group")
            if self.key == row["id"]:
                icon.setStyleSheet(f"background:{t.CARD_BG};border-radius:20px;")
            line.addWidget(icon)
            col = QVBoxLayout()
            col.setSpacing(2)
            line.addLayout(col, 1)
            top = QHBoxLayout()
            title = label(row["title"], bold=True, spaced=True)
            title.ensurePolished()
            title.setMaximumWidth((149 if row.get("section") else 196) if self.manager else 410)
            title.setText(
                title.fontMetrics().elidedText(
                    row["title"], Qt.TextElideMode.ElideRight, title.maximumWidth()
                )
            )
            top.addWidget(title)
            if row.get("section"):
                top.addWidget(pill(row["section"]))
            top.addStretch()
            last = row["last"]
            if last:
                top.addWidget(label(date_text(last["at"]), t.TEXT_MUTED, 14))
            col.addLayout(top)
            bottom = QHBoxLayout()
            prefix = ""
            if last and last.get("from") == self.me:
                prefix = "Εσείς: "
            elif last and row["kind"] == "group" and last.get("name"):
                parts = last["name"].split()
                prefix = (parts[0] + " " + parts[-1][0] + "." if len(parts) > 1 else last["name"]) + ": "
            unread = row["unread"]
            preview = label(
                prefix + last["text"].replace("\n", " ") if last else "Δεν υπάρχουν μηνύματα",
                t.TEXT if unread else t.TEXT_MUTED,
                15,
                bool(unread),
                spaced=bool(unread),
            )
            preview.ensurePolished()
            preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            preview.setText(
                preview.fontMetrics().elidedText(
                    preview.text(),
                    Qt.TextElideMode.ElideRight,
                    (242 if unread else 270) if self.manager else 288,
                )
            )
            bottom.addWidget(preview, 1)
            if unread:
                badge = label(str(unread))
                badge.setAlignment(CENTER)
                badge.setFixedSize(max(22, len(str(unread)) * 10), 22)
                badge.setStyleSheet(
                    f"background:{t.PRIMARY};color:{t.CARD_BG};border-radius:11px;font-size:13px;"
                )
                bottom.addWidget(badge)
            col.addLayout(bottom)
            box.addWidget(b)
        if not box.count():
            box.addSpacing(34)
            box.addWidget(empty_icon(), 0, CENTER)
            box.addWidget(label("Δεν υπάρχουν συζητήσεις", t.TEXT_MUTED), 0, CENTER)
        box.addStretch()
        if not self.manager:
            self.left.setFixedHeight(min(max(90, 22 + 62 * len(self.rows)), max(120, self.height())))
        previous = self.listing.takeWidget()
        if previous:
            previous.hide()
            previous.deleteLater()
        self.listing.setWidget(body)
        body.setAutoFillBackground(False)

    def display(self, row, messages, read, names, detail, seen_at=None, older=False):
        clear(self.head)
        if not self.manager:
            back = action("", "back")
            back.clicked.connect(lambda: self.select(None))
            self.head.addWidget(back)
        group = row["kind"] == "group"
        self.head.addWidget(emblem(group))
        col = QVBoxLayout()
        col.setSpacing(2)
        heading = QHBoxLayout()
        heading.addWidget(label(row["title"], size=18, bold=True, spaced=self.manager))
        if row.get("section"):
            heading.addWidget(pill(row["section"]))
        if not row["auto_delete"]:
            tag = label("Χωρίς αυτόματη διαγραφή", t.TEXT_MUTED, 13)
            tag.setStyleSheet(
                f"background:{t.WINDOW_BG};color:{t.TEXT_MUTED};border-radius:11px;padding:4px 10px;font-size:13px;"
            )
            heading.addWidget(tag)
        heading.addStretch()
        col.addLayout(heading)
        if detail:
            line = label(detail, t.OK_TEXT if detail.startswith("●") else t.TEXT_MUTED, 14)
            line.setMinimumWidth(0)
            line.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            col.addWidget(line)
        self.head.addLayout(col, 1)
        if self.manager:
            menu = action("", "more")
            menu.setObjectName("chatOptions")
            menu.clicked.connect(lambda: self.menu(menu, row))
            self.head.addWidget(menu)
        self.footer.setEnabled(row.get("enabled", True))
        body = QWidget()
        box = QVBoxLayout(body)
        box.setContentsMargins(9, 4, 9, 4)
        box.setSpacing(6)
        box.addStretch()
        if not messages:
            box.addWidget(empty_icon(), 0, CENTER)
            empty = label("Δεν υπάρχουν μηνύματα", t.TEXT_MUTED)
            box.addWidget(empty, 0, CENTER)
            if row["cleared_at"]:
                stamp = row["cleared_at"]
                box.addWidget(
                    label(
                        "Το περιεχόμενο διαγράφηκε "
                        + date_text(stamp, True).lower()
                        + " "
                        + stamp[11:16],
                        t.TEXT_MUTED,
                        14,
                    ),
                    0,
                    CENTER,
                )
            box.addStretch()
        day = None
        pos = {m["id"]: i for i, m in enumerate(messages)}
        own = next((m for m in reversed(messages) if m.get("from") == self.me), None)
        for m in messages:
            if day != m["at"][:10]:
                day = m["at"][:10]
                if box.count() > 1:
                    box.addSpacing(6)
                box.addWidget(label(date_text(m["at"], True), t.TEXT_MUTED, 14), 0, CENTER)
            stamp = m["at"][11:16]
            if "event" in m:
                event = membership_event(m["text"], stamp, self.right.width() - 60)
                box.addWidget(event, 0, CENTER)
                continue
            mine = m["from"] == self.me
            bubble = QFrame()
            bubble.setObjectName("bubble")
            width = max(
                270,
                round((self.right.width() - 40) * (0.68 if self.manager else 0.775)),
            )
            bubble.setMaximumWidth(width)
            side = "right" if mine else "left"
            bubble.setStyleSheet(
                f"QFrame#bubble{{background:{t.PRIMARY_LIGHT if mine else t.WINDOW_BG};border:1px solid {t.CARD_BORDER};border-radius:12px;border-bottom-{side}-radius:2px;}}"
            )
            lines = QVBoxLayout(bubble)
            lines.setSpacing(4)
            lines.setContentsMargins(12, 10, 12, 10)
            if group and not mine:
                lines.addWidget(label(m["name"], t.PRIMARY, 14, True))
            line = QGridLayout()
            line.setSpacing(0)
            msg = label(m["text"])
            msg.ensurePolished()
            msg.setWordWrap(True)
            msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            clock = label(stamp, t.TEXT_MUTED, 14)
            clock.ensurePolished()
            gap = clock.sizeHint().width() + 10
            metrics = QFontMetricsF(msg.font())
            natural = max(metrics.horizontalAdvance(v) for v in m["text"].split("\n"))
            spaces = ceil(gap / max(1, metrics.horizontalAdvance("\u00a0")))
            reserve = "\u00a0" * spaces
            inner = min(width - 26, ceil(natural + metrics.horizontalAdvance(reserve)) + 2)
            msg.setFixedWidth(inner)
            # Η ώρα χρειάζεται χώρο μόνο στο τέλος της τελευταίας γραμμής.
            # Μετράμε με το ίδιο QLabel ώστε να ισχύουν τα ίδια όρια αναδίπλωσης.
            height = msg.heightForWidth(inner)
            msg.setText(m["text"] + reserve)
            extra = msg.heightForWidth(inner) > height
            msg.setText(m["text"])
            msg.setFixedHeight(height)
            line.addWidget(msg, 0, 0)
            line.addWidget(
                clock,
                int(extra),
                0,
                Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight,
            )
            lines.addLayout(line)
            box.addWidget(bubble, 0, Qt.AlignmentFlag.AlignRight if mine else Qt.AlignmentFlag.AlignLeft)
            if m is own:
                peers = {p: n for p, n in names.items() if p != self.me}
                seen = sorted(n for p, n in peers.items() if pos.get(read.get(p), -1) >= pos[m["id"]])
                missing = sorted(n for p, n in peers.items() if pos.get(read.get(p), -1) < pos[m["id"]])
                if seen or group:
                    text = (
                        f"από {len(seen)}/{len(peers)}"
                        if group
                        else next(((seen_at or {}).get(p, "") for p in peers), "")
                    )
                    receipt = label("✓ Διαβάστηκε " + text, t.TEXT_MUTED, 14)
                    receipt.setObjectName("receipt")
                    receipt.setToolTip(
                        f"Διαβάστηκε ({len(seen)}): "
                        + ", ".join(seen)
                        + f"\nΌχι ακόμη ({len(missing)}): "
                        + ", ".join(missing)
                    )
                    box.addWidget(receipt, 0, Qt.AlignmentFlag.AlignRight)
        bar = self.thread.verticalScrollBar()
        previous = bar.maximum() - bar.value()
        self.loading = True
        self.thread.setWidget(body)
        body.setAutoFillBackground(False)

        def position():
            bar.setValue(bar.maximum() - previous if older else bar.maximum())
            self.loading = False

        QTimer.singleShot(0, self, position)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.signature = None
        if not self.manager:
            self.left.setFixedHeight(min(max(90, 22 + 62 * len(self.rows)), max(120, self.height())))

    def top(self, value):
        pass
