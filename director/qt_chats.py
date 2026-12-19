"""Καρτέλα Manager και διάλογοι Συζητήσεων."""

from PySide6.QtCore import QTimer, Qt, QSize
from PySide6.QtWidgets import QMenu, QListWidget, QListWidgetItem, QHBoxLayout, QWidget, QWidgetAction
from director.chats import members
from director.teachers import last_login_text
from director.qt_maintenance import _Dialog, _line_edit
from shared.chat import FULL
from shared.ui.chat import ChatPanel, action, label, clear, t, pill, icons


class ChatDialog(_Dialog):
    def __init__(self, title, parent):
        super().__init__(title, parent)
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.setStyleSheet(
            f"QDialog#maintenanceDialog{{background:{t.WINDOW_BG};border:1px solid {t.CARD_BORDER};border-radius:8px;}}"
        )
        header = QHBoxLayout()
        header.addWidget(label(title, bold=True), 1)
        close = action("", "close")
        close.clicked.connect(self.reject)
        header.addWidget(close)
        self.body.addLayout(header)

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
        origin.setFixedWidth(180)
        origin.setToolTip(source)
        row.addWidget(origin)
    listing.setItemWidget(item, widget)


def chooser(people, parent, chosen):
    search = _line_edit()
    search.setPlaceholderText("Αναζήτηση")
    listing = QListWidget()
    listing.setMinimumSize(320, 260)
    for p in sorted(people.values(), key=lambda p: p.full_name):
        if p.active:
            person(listing, p)

    def filter_rows(text):
        for i in range(listing.count()):
            item = listing.item(i)
            item.setHidden(text.casefold() not in item.data(Qt.ItemDataRole.UserRole + 1).casefold())

    search.textChanged.connect(filter_rows)
    listing.itemClicked.connect(lambda item: chosen(item.data(Qt.ItemDataRole.UserRole)))
    parent.addWidget(search)
    parent.addWidget(listing)
    return listing


class GroupDialog(ChatDialog):
    def __init__(self, people, roles, source, parent):
        super().__init__("Μέλη" if source else "Νέα ομαδική συζήτηση", parent)
        self.body.addStrut(600)
        self.setMinimumWidth(640)
        self.people, self.roles = people, roles
        self.title = _line_edit()
        self.title.setMaxLength(60)
        self.title.setText(source.get("title", ""))
        self.body.addWidget(label("Τίτλος", t.TEXT_MUTED, 14))
        self.body.addWidget(self.title)
        self.selection = dict(
            kind="group", roles=list(source.get("roles", [])), people=list(source.get("people", []))
        )
        self.lines = {}
        for key, text in (("roles", "Ρόλοι"), ("people", "Εκπαιδευτικοί (ονομαστικά)")):
            self.body.addWidget(label(text, t.TEXT_MUTED, 14))
            self.lines[key] = QHBoxLayout()
            from PySide6.QtWidgets import QScrollArea

            area = QScrollArea()
            area.setFrameShape(QScrollArea.Shape.NoFrame)
            area.setWidgetResizable(True)
            area.setFixedSize(600, 47)
            area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            content = QWidget()
            content.setLayout(self.lines[key])
            self.lines[key].setContentsMargins(0, 0, 0, 0)
            area.setWidget(content)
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
        self.title.textChanged.connect(self.render)
        self.render()

    def change(self, key, value):
        values = self.selection[key]
        if value in values:
            values.remove(value)
        else:
            values.append(value)
        self.render()

    def popup(self, button, key):
        menu = QMenu(self)
        if key == "roles":
            for ident, name in self.roles.items():
                act = menu.addAction("@" + name + "    " + str(len(self.holders[ident])))
                act.setCheckable(True)
                act.setChecked(ident in self.selection[key])
                act.triggered.connect(lambda _, v=ident: self.change(key, v))
                if ident == "@all":
                    menu.addSeparator()
        else:
            from PySide6.QtWidgets import QVBoxLayout

            w = QWidget()
            box = QVBoxLayout(w)
            chooser(self.people, box, lambda v: (menu.close(), self.change(key, v)))
            a = QWidgetAction(menu)
            a.setDefaultWidget(w)
            menu.addAction(a)
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))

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
                tag = action(text + "  ×")
                tag.setStyleSheet(
                    f"background:{t.PRIMARY_LIGHT};color:{t.PRIMARY};border-radius:14px;padding:6px;"
                )
                tag.clicked.connect(lambda _, k=key, v=ident: self.change(k, v))
                line.addWidget(tag)
            add = action("Ρόλος  ⌄" if key == "roles" else "Εκπαιδευτικός  ⌄", "plus")
            add.setStyleSheet(
                f"background:{t.CARD_BG};color:{t.TEXT};border-radius:15px;border:1px solid {t.CONTROL_BORDER};padding:5px 13px;"
            )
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
        menu = QMenu(self)
        direct = menu.addAction("Μήνυμα σε εκπαιδευτικό…")
        group = menu.addAction("Ομαδική συζήτηση…")
        result = menu.exec(self.new.mapToGlobal(self.new.rect().bottomLeft()))
        if result is group:
            self.group({})
        elif result is direct:
            d = ChatDialog("Μήνυμα σε εκπαιδευτικό", self)
            d.body.addStrut(500)
            listing = chooser(self.service.view[2], d.body, lambda _: ok.setEnabled(True))
            _, ok = d.footer("Άνοιγμα")
            ok.setEnabled(False)
            ok.clicked.connect(d.accept)
            if self.page._show(d) and not self.page.locked:
                self.temp = listing.currentItem().data(Qt.ItemDataRole.UserRole)
                self.select("direct")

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
        menu = QMenu(self)
        group = row["kind"] == "group"
        if group:
            edit = menu.addAction("Μέλη…")
            rename = menu.addAction("Μετονομασία…")
        auto = menu.addAction("Αυτόματη διαγραφή μετά από 2 μήνες")
        auto.setCheckable(True)
        auto.setChecked(row["auto_delete"])
        menu.addAction("Διαγραφή περιεχομένου…")
        if group:
            delete = menu.addAction("Διαγραφή συζήτησης…")
        choice = menu.exec(button.mapToGlobal(button.rect().bottomLeft()))
        if not choice or self.page.locked:
            return
        if choice is auto:
            self.run("auto", conv=self.key)
        elif group and choice is edit:
            self.group(row["source"])
        elif group and choice is rename:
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
            entire = group and choice is delete
            d = ChatDialog(choice.text().rstrip("…"), self)
            n = len(self.service.view[1].get(self.key, []))
            text = (
                f"Θα διαγραφεί η συζήτηση «{row['title']}» και όλα τα μηνύματα για όλα τα μέλη."
                if entire
                else f"Θα διαγραφούν όλα τα μηνύματα ({n}) της συζήτησης «{row['title']}» για όλους. Η συζήτηση μένει."
            )
            note = label(text)
            note.setWordWrap(True)
            note.setFixedWidth(460)
            d.body.addWidget(note)
            d.body.addWidget(label("Η ενέργεια δεν αναιρείται.", t.LIVE))
            _, ok = d.footer("Διαγραφή")
            ok.setStyleSheet(f"background:{t.LIVE};color:{t.CARD_BG};")
            ok.clicked.connect(d.accept)
            if self.page._show(d) and not self.page.locked:
                self.run("delete" if entire else "clear", conv=self.key)
