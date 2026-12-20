"""Καρτέλα Manager και διάλογοι Συζητήσεων."""

from PySide6.QtCore import QEvent, QTimer, Qt, QSize, QRect
from PySide6.QtGui import QPainter, QColor
from PySide6.QtWidgets import (
    QDialog,
    QLayout,
    QVBoxLayout,
    QMenu,
    QFrame,
    QGraphicsDropShadowEffect,
    QListWidget,
    QListWidgetItem,
    QHBoxLayout,
    QWidget,
    QWidgetAction,
)
from director.qt_gui import px
from director.qt_security import ActionMenu
from director.chats import members
from director.teacher_roles import name_key
from director.teachers import last_login_text
from director.qt_maintenance import _line_edit
from shared.chat import FULL
from shared.ui.chat import ChatPanel, action, label, clear, t, pill, icons


class ChatMenu(ActionMenu):
    """Το QMenu χειρίζεται ποντίκι και πληκτρολόγιο. Χρώμα και εικονίδιο ανά πράξη."""

    def __init__(self, parent, width):
        super().__init__(parent)
        self.setMinimumWidth(width + 2 * px(t.MENU_SHADOW))
        self.setStyleSheet(
            "#actionMenu{padding:4px;}"
            "#actionMenu::item{padding:8px 36px;font-size:16px;}"
            "#actionMenu::separator{height:9px;margin:0px;}"
        )
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)

    def option(self, title, icon=None, *, danger=False, count=None, checked=None):
        item = self.addAction(title)
        item.setData((icon, danger, count))
        if checked is not None:
            item.setCheckable(True)
            item.setChecked(checked)
        return item

    def paintEvent(self, event):
        painter = QPainter(self)
        edge = px(t.MENU_SHADOW)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QColor(t.CARD_BG))
        painter.setPen(QColor(t.CARD_BORDER))
        painter.drawRoundedRect(self.rect().adjusted(edge, edge, -edge - 1, -edge - 1), 8, 8)
        font = self.font()
        font.setPixelSize(16)
        painter.setFont(font)
        for item in self.actions():
            rect = self.actionGeometry(item)
            y = rect.center().y()
            if item.isSeparator():
                painter.setPen(QColor(t.CARD_BORDER))
                painter.drawLine(rect.left(), y, rect.right(), y)
                continue
            icon, danger, count = item.data()
            color = t.LIVE if danger else t.TEXT_OFF if count == 0 else t.TEXT
            if self.activeAction() == item:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(t.ERROR_LIGHT if danger else t.WINDOW_BG))
                painter.drawRoundedRect(rect, 6, 6)
            if icon:
                painter.drawPixmap(
                    QRect(edge + 14, y - 9, 18, 18),
                    icons.pixmap(icon, t.LIVE if danger else t.TEXT_MUTED, 18),
                )
            if item.isChecked():
                x = edge + 14 if count is not None else self.width() - edge - 32
                painter.drawPixmap(QRect(x, y - 9, 18, 18), icons.pixmap("check", t.PRIMARY, 18))
            painter.setPen(QColor(color))
            painter.drawText(rect.adjusted(36, 0, -30, 0), Qt.AlignmentFlag.AlignVCenter, item.text())
            if count is not None:
                painter.setPen(QColor(t.TEXT_MUTED if count else t.TEXT_OFF))
                painter.drawText(
                    rect.adjusted(0, 0, -12, 0),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    str(count),
                )
        painter.end()


def new_menu(parent):
    menu = ChatMenu(parent, 290)
    menu.option("Μήνυμα σε εκπαιδευτικό…", "user")
    menu.option("Ομαδική συζήτηση…", "users")
    return menu


def thread_menu(parent, row):
    menu = ChatMenu(parent, 390)
    group = row["kind"] == "group"
    if group:
        menu.option("Μέλη…", "users")
        menu.option("Μετονομασία…", "edit")
        menu.addSeparator()
    menu.option("Αυτόματη διαγραφή μετά από 2 μήνες", "chat_clock", checked=row["auto_delete"])
    menu.addSeparator()
    menu.option("Διαγραφή περιεχομένου…", "eraser", danger=True)
    if group:
        menu.option("Διαγραφή συζήτησης…", "trash", danger=True)
    return menu


def menu_offset(menu, button, right=True):
    menu.ensurePolished()
    edge = px(t.MENU_SHADOW)
    point = button.rect().bottomLeft()
    point.setX(button.width() - menu.sizeHint().width() + edge if right else -edge)
    point.setY(button.height() - edge + 8)
    return point


def choose(menu, button):
    point = button.mapToGlobal(menu_offset(menu, button))
    result = menu.exec(point)
    menu.deleteLater()
    return result.text() if result else None


class ChatDialog(QDialog):
    def __init__(self, title, parent):
        super().__init__(parent)
        self.shade = None
        self.setWindowTitle(title)
        self.setModal(True)
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        outer = QVBoxLayout(self)
        outer.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        outer.setContentsMargins(24, 24, 24, 24)
        card = QFrame()
        card.setObjectName("chatDialogCard")
        outer.addWidget(card)
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 5)
        color = QColor(t.TEXT)
        color.setAlpha(63)
        shadow.setColor(color)
        card.setGraphicsEffect(shadow)
        self.body = QVBoxLayout(card)
        self.body.addStrut(480)
        self.body.setContentsMargins(20, 14, 20, 16)
        self.body.setSpacing(14)
        card.setStyleSheet(
            f"QFrame#chatDialogCard{{background:{t.CARD_BG};border:1px solid {t.CARD_BORDER};border-radius:8px;}}"
        )
        header = QHBoxLayout()
        header.addWidget(label(title, bold=True), 1)
        close = action("", "close")
        close.clicked.connect(self.reject)
        header.addWidget(close)
        self.body.addLayout(header)

    def showEvent(self, event):
        super().showEvent(event)
        if self.parentWidget() is None or self.shade is not None:
            return
        window = self.parentWidget().window()
        self.shade = QWidget(window)
        self.shade.setObjectName("chatShade")
        color = QColor(t.TEXT)
        self.shade.setStyleSheet(
            f"#chatShade{{background:rgba({color.red()},{color.green()},{color.blue()},80);}}"
        )
        self.shade.setGeometry(window.rect())
        self.shade.show()
        window.installEventFilter(self)

    def eventFilter(self, obj, event):
        if self.shade is not None and event.type() == QEvent.Type.Resize and obj is self.shade.parentWidget():
            self.shade.setGeometry(obj.rect())
        return super().eventFilter(obj, event)

    def hideEvent(self, event):
        if self.shade is not None:
            self.shade.parentWidget().removeEventFilter(self)
            self.shade.hide()
            self.shade.deleteLater()
            self.shade = None
        super().hideEvent(event)

    def footer(self, text):
        row = QHBoxLayout()
        row.addStretch()
        cancel = action("Άκυρο")
        cancel.setStyleSheet(
            f"background:{t.CARD_BG};border:1px solid {t.CONTROL_BORDER};border-radius:6px;padding:8px 18px;"
        )
        cancel.clicked.connect(self.reject)
        ok = action(text, primary=True)
        ok.setMinimumHeight(38)
        row.addWidget(cancel)
        row.addWidget(ok)
        self.body.addLayout(row)
        return cancel, ok


def person(listing, teacher, source=""):
    item = QListWidgetItem(listing)
    item.setSizeHint(QSize(0, 36))
    item.setData(Qt.ItemDataRole.UserRole, teacher.id)
    item.setData(Qt.ItemDataRole.UserRole + 1, teacher.full_name)
    widget = QWidget()
    widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    row = QHBoxLayout(widget)
    row.setContentsMargins(10, 2, 10, 2)
    icon = label("")
    icon.setPixmap(icons.pixmap("user", t.TEXT, 18))
    row.addWidget(icon)
    row.addWidget(label(teacher.full_name), 1)
    if teacher.section:
        row.addWidget(pill(teacher.section))
    if source:
        origin = label(source, t.TEXT_MUTED, 14)
        origin.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        origin.setMaximumWidth(180)
        origin.setToolTip(source)
        row.addWidget(origin)
    listing.setItemWidget(item, widget)


def chooser(people, parent, chosen, roles=None):
    search = _line_edit()
    search.setPlaceholderText("Αναζήτηση")
    listing = QListWidget()
    listing.setMinimumSize(320, 0 if roles is not None else 230)
    search.addAction(
        icons.icon("search", t.TEXT_MUTED, size=18),
        search.ActionPosition.LeadingPosition,
    )
    for p in sorted(people.values(), key=lambda p: p.full_name):
        if p.active:
            source = next((roles[r] for r in p.roles if r in roles), "") if roles else ""
            person(listing, p, source if not p.section else "")

    def filter_rows(text):
        query = name_key(text)
        for i in range(listing.count()):
            item = listing.item(i)
            item.setHidden(query not in name_key(item.data(Qt.ItemDataRole.UserRole + 1)))

        if roles is not None:
            count = sum(not listing.item(i).isHidden() for i in range(listing.count()))
            listing.setFixedHeight(2 + 36 * max(1, min(6, count)))
            menu = listing.window()
            if isinstance(menu, QMenu) and menu.isVisible():
                QTimer.singleShot(0, menu, menu.adjustSize)

    filter_rows("")
    search.textChanged.connect(filter_rows)
    listing.itemClicked.connect(lambda item: chosen(item.data(Qt.ItemDataRole.UserRole)))
    parent.addWidget(search)
    parent.addWidget(listing)
    search.setFocus()
    return listing


class GroupDialog(ChatDialog):
    def __init__(self, people, roles, source, parent):
        super().__init__("Μέλη · " + source["title"] if source else "Νέα ομαδική συζήτηση", parent)
        self.body.addStrut(600)
        self.body.setSpacing(11)
        self.people, self.roles = people, roles
        self.title = _line_edit()
        self.title.setMaxLength(60)
        self.title.setReadOnly(bool(source))
        self.title.setText(source.get("title", ""))
        self.body.addWidget(label("Τίτλος", t.TEXT_MUTED, 14))
        self.body.addWidget(self.title)
        self.selection = dict(
            kind="group",
            roles=list(source.get("roles", [])),
            people=list(source.get("people", [])),
        )
        self.lines = {}
        for key, text in (("roles", "Ρόλοι"), ("people", "Εκπαιδευτικοί (ονομαστικά)")):
            self.body.addWidget(label(text, t.TEXT_MUTED, 14))
            self.lines[key] = QHBoxLayout()
            from PySide6.QtWidgets import QScrollArea

            area = QScrollArea()
            area.setFrameShape(QScrollArea.Shape.NoFrame)
            area.setWidgetResizable(True)
            area.setFixedSize(600, 40)
            area.setStyleSheet("QScrollArea {background: transparent; border: none;}")
            area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            content = QWidget()
            content.setLayout(self.lines[key])
            self.lines[key].setContentsMargins(0, 0, 0, 0)
            area.setWidget(content)
            content.setAutoFillBackground(False)
            self.body.addWidget(area)
        note = label(
            "Όποιος αποκτήσει έναν από τους ρόλους μπαίνει αυτόματα στη συζήτηση, και όποιος τον χάσει βγαίνει (εκτός αν είναι και ονομαστικά μέλος).",
            t.TEXT_MUTED,
            14,
        )
        note.setWordWrap(True)
        note.setFixedWidth(600)
        self.body.addWidget(note)
        self.count = label("", t.TEXT_MUTED, 14)
        self.body.addWidget(self.count)
        self.listing = QListWidget()
        self.listing.setFixedHeight(220)
        self.body.addWidget(self.listing)
        _, self.ok = self.footer("Αποθήκευση" if source else "Δημιουργία")
        self.ok.clicked.connect(self.accept)
        self.title.textChanged.connect(
            lambda: self.ok.setEnabled(bool(self.title.text().strip() and self.listing.count()))
        )
        self.render()

    def change(self, key, value):
        values = self.selection[key]
        if value in values:
            values.remove(value)
        else:
            values.append(value)
        self.render()

    def popup_menu(self, key):
        menu = ChatMenu(self, 280) if key == "roles" else ActionMenu(self)
        if key == "roles":
            for ident, name in self.roles.items():
                act = menu.option(
                    "@" + name,
                    count=len(self.holders[ident]),
                    checked=ident in self.selection[key],
                )
                act.triggered.connect(lambda _, v=ident: self.change(key, v))
                if ident == "@all":
                    menu.addSeparator()
        else:
            w = QWidget()
            box = QVBoxLayout(w)
            box.setContentsMargins(6, 6, 6, 6)
            chooser(
                self.people,
                box,
                lambda v: (menu.close(), self.change(key, v)),
                self.roles,
            )
            menu.setStyleSheet("#actionMenu{padding:0px;}")
            a = QWidgetAction(menu)
            a.setDefaultWidget(w)
            menu.addAction(a)
        return menu

    def popup(self, button, key):
        menu = self.popup_menu(key)
        point = button.mapToGlobal(menu_offset(menu, button, key == "roles"))
        menu.exec(point)
        menu.deleteLater()

    def render(self):
        self.holders = {
            r: members(dict(kind="group", roles=[r], people=[]), self.people) for r in self.roles
        }
        for key, line in self.lines.items():
            clear(line)
            for ident in self.selection[key]:
                if key == "roles":
                    text = "@" + self.roles.get(ident, "") + " " + str(len(self.holders.get(ident, ())))
                elif ident in self.people:
                    text = self.people[ident].full_name
                else:
                    continue
                tag = action(text + "  ×", "user" if key == "people" else None)
                tag.setStyleSheet(
                    f"background:{t.PRIMARY_LIGHT};color:{t.PRIMARY};border-radius:14px;padding:6px;"
                )
                tag.clicked.connect(lambda _, k=key, v=ident: self.change(k, v))
                line.addWidget(tag)
            add = action("Ρόλος  ⌄" if key == "roles" else "Εκπαιδευτικός  ⌄", "plus")
            add.setStyleSheet(
                f"background:{t.CARD_BG};color:{t.TEXT};border-radius:15px;border:1px solid {t.CONTROL_BORDER};padding:5px 13px;"
            )
            add.setObjectName("add_" + key)
            add.clicked.connect(lambda _, w=add, k=key: self.popup(w, k))
            line.addWidget(add)
            line.addStretch()
        current = members(self.selection, self.people)
        self.count.setText(f"Μέλη τώρα ({len(current)})")
        self.listing.clear()
        for tid in sorted(current, key=lambda p: self.people[p].full_name):
            teacher = self.people[tid]
            source = (
                "ονομαστικά"
                if tid in self.selection["people"]
                else ", ".join(
                    "@" + self.roles[r]
                    for r in self.selection["roles"]
                    if tid in self.holders.get(r, ())
                )
            )
            person(self.listing, teacher, source)
        self.ok.setEnabled(bool(current and self.title.text().strip()))


class ManagerChats(ChatPanel):
    def __init__(self, page):
        self.page = page
        self.service = getattr(page.accounts, "chats", None)
        self.limit = 50
        self.pending = None
        self.seen = None
        self.temp = None
        super().__init__(True)
        self.new.clicked.connect(self.create)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(200)

    def select(self, key):
        self.limit = 50
        super().select(key)
        self.seen = None
        if key:
            self.refresh()

    def top(self, value):
        if not value and not self.loading and self.key and self.service:
            if len(self.service.view[1].get(self.key, ())) > self.limit:
                self.limit += 50
                self.signature = None
                self.loading = True

    def run(self, op, **args):
        if not self.pending:
            self.pending = (op, self.key, self.service.submit(op, **args))

    def submit(self):
        if self.key and self.send.isEnabled() and not self.pending:
            self.run("send", conv=self.key, text=self.edit.toPlainText(), teacher_id=self.temp)
            self.edit.setReadOnly(True)

    def refresh(self):
        if not self.service or not self.isVisible() or self.page.locked:
            return
        s = self.service
        rows, threads, people, roles = s.view
        if self.pending and self.pending[2].done():
            op, key, future = self.pending
            self.pending = None
            self.edit.setReadOnly(False)
            error = "unavailable" if future.exception() else future.result()
            if error:
                self.error.setText(FULL if error == "full" else "Η αλλαγή δεν αποθηκεύτηκε.")
                self.error.show()
            elif op == "send":
                self.drafts.pop(key, None)
                if self.key == key:
                    self.edit.clear()
            elif op == "group":
                groups = [r for r in rows if r["kind"] == "group"]
                if groups:
                    self.select(max(groups, key=lambda r: r["source"]["created"])["id"])
                    return
        if rows is not self.rows:
            self.rows = rows
            self.render_list()
        if not s.full and self.error.text() == FULL:
            self.error.hide()
        if getattr(s, "full", False):
            self.error.setText(FULL)
            self.error.show()
        if self.key == "direct":
            actual = next((r["id"] for r in rows if r["source"].get("teacher_id") == self.temp), None)
            if actual:
                self.select(actual)
                return
        row = next((r for r in rows if r["id"] == self.key), None)
        if not row and self.key == "direct" and self.temp in people:
            teacher = people[self.temp]
            row = dict(
                id="direct",
                kind="direct",
                title=teacher.full_name,
                section=teacher.section,
                source=dict(kind="direct", teacher_id=teacher.id),
                auto_delete=True,
                cleared_at=None,
            )
        if not row:
            if self.key:
                self.select(None)
            return
        ids = members(row["source"], people)
        names = {p: people[p].full_name for p in ids}
        online = [v for p in ids for v in s.a.online(p)]
        if row["kind"] == "group":
            detail = f"{len(ids)} μέλη · {row['summary']} · {len(online)} μέσα τώρα"
        else:
            teacher = people.get(row["source"]["teacher_id"])
            detail = (
                "● τώρα · " + " · ".join(online[0])
                if online
                else last_login_text(teacher.last_login)
                if teacher and teacher.last_login
                else ""
            )
        thread = threads.get(self.key, [])
        signature = (id(rows), self.key, detail)
        if self.signature != signature:
            self.signature = signature
            self.display(
                row,
                thread[-self.limit :],
                s.read.get(self.key, {}),
                names,
                detail,
                s.times.get(self.key),
                older=self.loading,
            )
        if thread and not self.window().isMinimized() and self.seen != thread[-1]["id"]:
            self.seen = thread[-1]["id"]
            s.submit("seen", conv=self.key, upto=self.seen)

    def create(self):
        if not self.service:
            return
        result = choose(new_menu(self), self.new)
        if self.page.locked:
            return
        if result == "Ομαδική συζήτηση…":
            self.group({})
        elif result == "Μήνυμα σε εκπαιδευτικό…":
            d, listing = self.direct_dialog()
            if self.page._show(d) and not self.page.locked:
                self.temp = listing.currentItem().data(Qt.ItemDataRole.UserRole)
                self.select("direct")

    def direct_dialog(self):
        d = ChatDialog("Μήνυμα σε εκπαιδευτικό", self)
        d.body.addStrut(520)
        d.body.setSpacing(16)
        listing = chooser(self.service.view[2], d.body, lambda _: ok.setEnabled(True))
        listing.setFixedHeight(326)

        d.body.addWidget(
            label("Αν υπάρχει ήδη συζήτηση με τον εκπαιδευτικό, ανοίγει αυτή.", t.TEXT_MUTED, 14)
        )
        _, ok = d.footer("Άνοιγμα")
        ok.setEnabled(False)
        ok.clicked.connect(d.accept)
        return d, listing

    def group(self, source):
        d = GroupDialog(*self.service.view[2:], source, self)
        if self.page._show(d) and not self.page.locked:
            self.run(
                "edit" if source else "group",
                conv=source.get("id", ""),
                title=d.title.text(),
                roles=d.selection["roles"],
                people=d.selection["people"],
            )

    def menu(self, button, row):
        if self.key == "direct":
            return
        group = row["kind"] == "group"
        choice = choose(thread_menu(self, row), button)
        if not choice or self.page.locked:
            return
        if choice == "Αυτόματη διαγραφή μετά από 2 μήνες":
            self.run("auto", conv=self.key)
        elif group and choice == "Μέλη…":
            self.group(row["source"])
        elif group and choice == "Μετονομασία…":
            d = ChatDialog("Μετονομασία", self)
            title = _line_edit()
            title.setMaxLength(60)
            title.setText(row["title"])
            d.body.addWidget(title)
            _, ok = d.footer("Αποθήκευση")
            ok.clicked.connect(d.accept)
            if self.page._show(d) and not self.page.locked:
                self.run("rename", conv=self.key, title=title.text())
        else:
            entire = group and choice == "Διαγραφή συζήτησης…"
            d = self.delete_dialog(row, entire)
            if self.page._show(d) and not self.page.locked:
                self.run("delete" if entire else "clear", conv=row["id"])

    def delete_dialog(self, row, entire):
        d = ChatDialog("Διαγραφή συζήτησης" if entire else "Διαγραφή περιεχομένου", self)
        n = len(self.service.view[1].get(row["id"], []))
        text = (
            f"Θα διαγραφεί η συζήτηση «{row['title']}» και όλα τα μηνύματα ({n}) για όλα τα μέλη."
            if entire
            else f"Θα διαγραφούν όλα τα μηνύματα ({n}) της συζήτησης με {row['title']}, και για τον παραλήπτη. Η συζήτηση μένει."
            if row["kind"] == "direct"
            else f"Θα διαγραφούν όλα τα μηνύματα ({n}) της συζήτησης «{row['title']}» για όλα τα μέλη. Η συζήτηση μένει."
        )
        note = label(text)
        note.setWordWrap(True)
        note.setFixedWidth(480)
        d.body.addWidget(note)
        d.body.addWidget(label("Η ενέργεια δεν αναιρείται.", t.LIVE))
        _, ok = d.footer("Διαγραφή")
        ok.setIcon(icons.icon("trash" if entire else "eraser", t.CARD_BG, size=18))
        ok.setStyleSheet(f"background:{t.LIVE};color:{t.CARD_BG};border-radius:6px;padding:8px 18px;")
        ok.clicked.connect(d.accept)
        return d
