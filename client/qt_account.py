"""Καρτέλα Μηνύματα του Client (syndesi/v3)."""
from PySide6.QtCore import Qt, QTimer, QEvent, QObject, QSize
from PySide6.QtWidgets import (QWidget, QFrame, QVBoxLayout, QHBoxLayout, QLabel,
                               QPushButton, QLineEdit, QDialog, QApplication, QGridLayout)
from shared.ui import icons, theme
from shared.confirm import countdown

ERRORS = {
    "wrong": "Λάθος όνομα χρήστη ή κωδικός",
    "locked": "Πολλές λάθος προσπάθειες. Δοκιμάστε ξανά σε 15 λεπτά.",
    "disabled": "Ο λογαριασμός είναι απενεργοποιημένος. Μιλήστε με τη διεύθυνση.",
    "rules": "Ο νέος κωδικός δεν πληροί τους κανόνες ή είναι ίδιος με τον προηγούμενο.",
    "unavailable": "Τα Μηνύματα δεν είναι διαθέσιμα",
    "busy": "Δοκιμάστε ξανά σε λίγο.",
}

def px(n):
    from client.qt_client import px
    return px(n / 1.23)

def label(text, name=None, center=False):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    if name:
        w.setObjectName(name)
    if center:
        w.setAlignment(Qt.AlignmentFlag.AlignCenter)
    w.setWordWrap(True)
    return w

def button(text, name="primaryAction", icon=None):
    b = QPushButton(text)
    b.setObjectName(name)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if name == "pill":
        b.setStyleSheet(f"QPushButton#pill {{min-height:{px(30)}px; max-height:{px(30)}px; padding: 0px 12px; border-radius:{px(15)}px; border: 1px solid {theme.CONTROL_BORDER}; background:{theme.CARD_BG}; color:{theme.TEXT};}}")
        b.setFixedHeight(px(32))
    if icon:
        b.setIcon(icons.icon(icon, theme.TEXT, size=px(18)))
        b.setIconSize(QSize(px(18),px(18)))
    return b

def card(top=18):
    w = QFrame()
    w.setObjectName("card")
    box = QVBoxLayout(w)
    box.setContentsMargins(px(top),px(top),px(top),px(top))
    box.setSpacing(px(12))
    return w, box

def emblem(icon, shade=theme.PRIMARY_LIGHT, color=theme.PRIMARY, size=56):
    w = QLabel()
    w.setFixedSize(px(size),px(size))
    w.setAlignment(Qt.AlignmentFlag.AlignCenter)
    w.setStyleSheet(f"background:{shade}; border-radius:{px(size)//2}px")
    w.setPixmap(icons.pixmap(icon,color,px(26 if size==56 else 18)))
    return w

def field(box, title, *, secret=False):
    group=QVBoxLayout();group.setSpacing(px(5))
    group.addWidget(label(title,"muted"))
    edit = QLineEdit()
    edit.setObjectName("field")
    edit.setMaxLength(256)
    edit.setMinimumHeight(px(38))
    if secret:
        edit.setEchoMode(QLineEdit.EchoMode.Password)
        eye=edit.addAction(icons.icon("eye",theme.TEXT_MUTED,size=px(18)),QLineEdit.ActionPosition.TrailingPosition)
        def toggle():
            showing = edit.echoMode()==QLineEdit.EchoMode.Normal
            edit.setEchoMode(QLineEdit.EchoMode.Password if showing else QLineEdit.EchoMode.Normal)
            eye.setIcon(icons.icon("eye" if showing else "eye-off",theme.TEXT_MUTED,size=px(18)))
        eye.triggered.connect(toggle)
    group.addWidget(edit)
    box.addLayout(group)
    return edit

def rules(box, new, repeat, submit, other=None):
    rows=[label(t,"muted") for t in ("Τουλάχιστον 6 χαρακτήρες","Τουλάχιστον ένα γράμμα","Ίδιος και στα δύο πεδία")]
    group=QVBoxLayout()
    group.setSpacing(px(3))
    for row in rows:
        group.addWidget(row)
    box.addLayout(group)
    def changed():
        value=new.text()
        checks=[len(value)>=6, any(c.isalpha() for c in value), bool(value) and value==repeat.text()]
        for row,ok in zip(rows,checks):
            text=row.text().removeprefix("✓ ").removeprefix("○ ")
            row.setText(("✓ " if ok else "○ ")+text)
            row.setStyleSheet("color:"+ (theme.CONNECTED if ok else theme.TEXT_MUTED))
        submit.setEnabled(all(checks) and (other is None or bool(other.text())))
    new.textChanged.connect(changed)
    repeat.textChanged.connect(changed)
    if other is not None:
        other.textChanged.connect(changed)
    changed()

class Activity(QObject):
    def __init__(self, window, state):
        super().__init__(window)
        self.window, self.state = window,state
    def eventFilter(self, watched,event):
        from shiboken6 import isValid
        if isValid(self.window) and isinstance(watched,QWidget) and (watched is self.window or self.window.isAncestorOf(watched)):
            if event.type() in (QEvent.Type.MouseMove,QEvent.Type.MouseButtonPress,QEvent.Type.KeyPress,QEvent.Type.Wheel):
                self.state.activity()
        return False

class AccountPanel(QWidget):
    def __init__(self,state,window):
        super().__init__()
        self.state,self.window=state,window
        self.box=QVBoxLayout(self)
        self.box.setContentsMargins(0,0,0,0)
        self.box.setSpacing(px(14))
        self.revision=None
        self.ask_key=None
        self.ask_text=None
        self.dialog=None
        self.username=""
        self.activity=Activity(window,state)
        QApplication.instance().installEventFilter(self.activity)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(250)
        self.refresh()

    def refresh(self):
        self.state.tick()
        d=self.state.snapshot()
        self.window.set_account_visible(d["enabled"])
        if self.dialog is not None and (not d["me"] or not d["available"]):
            self.dialog.reject()
        if self.revision != d["revision"]:
            self.revision = d["revision"]
            self.render(d)
        if getattr(self, "chat", None) is not None:
            n = sum(r["unread"] for r in self.state.chat.rows)
            from shared.ui.chat import badge

            button = self.chat_buttons[0]
            if button.property("unread") != bool(n):
                button.setProperty("unread", bool(n))
                button.style().unpolish(button)
                button.style().polish(button)
            self.chat_buttons[0].setMinimumWidth(162 if n else 136)
            badge(self.chat_buttons[0], n)
        ask = d["ask"]
        if ask and d["connected"]:
            if self.ask_key!=ask["deadline"]:
                self.ask_key=ask["deadline"]
                self.window.show_tab("Μηνύματα")
                if not self.window.isVisible():
                    self.window.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating,True)
                    self.window.show()
                    self.window.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating,False)
            if self.ask_text:
                when = f"και την {ask['next']} ώρα" if ask['next'] else "και μετά"
                self.ask_text.setText(f"Η {ask['period']} ώρα τελειώνει στις {ask['ends']}. Θα μείνετε μέσα {when};\nΧωρίς απάντηση, έξοδος σε {countdown(ask['deadline']-self.state.clock())}")
        else:
            self.ask_key=None

    def _remove(self):
        while self.box.count():
            item=self.box.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
            elif item.layout():
                item.layout().deleteLater()
        self.ask_text=None

    def _banner(self,text,ask=False):
        frame=QFrame()
        frame.setStyleSheet(f"QFrame {{background:{theme.PRIMARY_LIGHT if not ask else theme.PENDING_LIGHT};border:1px solid {theme.PRIMARY if not ask else theme.PENDING};border-radius:8px;}} QLabel {{border:none;background:transparent;}}")
        row=QHBoxLayout(frame)
        self.ask_text=label(text)
        row.addWidget(self.ask_text,1)
        if ask:
            out=button("Έξοδος","pill");stay=button("Παραμονή")
            out.clicked.connect(lambda:self.state.request("logout"))
            stay.clicked.connect(lambda:self.state.request("stay"))
            row.addWidget(out);row.addWidget(stay)
        self.box.addWidget(frame)

    def render(self,d):
        previous = getattr(self,"chat",None)
        current = previous.panel.key if previous else None
        tab = self.chat_tabs.currentIndex() if previous else 0
        self.chat = None
        self._remove()
        notice=d["notice"]
        if notice and not d["me"]:
            reason,me=notice
            if reason=="period" and me:
                text=f"Έγινε έξοδος {me['exit']['label']} ({me['exit']['at']})."
            else:
                text={"idle":"Έγινε έξοδος λόγω αδράνειας.","kicked":"Έγινε έξοδος από τον Manager.",
                      "password":"Ο κωδικός άλλαξε.","disabled":"Ο λογαριασμός απενεργοποιήθηκε.",
                      "deleted":"Ο λογαριασμός διαγράφηκε.","revoked":"Ο υπολογιστής ανακλήθηκε.",
                      "off":"Τα Μηνύματα απενεργοποιήθηκαν."}.get(reason,"Έγινε έξοδος.")
            self._banner(text)
        if d["connected"] and d["available"] and d["me"] and not d["first"]:
            self._inside(d)
            if previous:
                self.switch(tab)
                if current:
                    self.chat.panel.select(current)
            return
        self.box.addSpacing(px(42))
        w,box=card(30)
        w.setFixedWidth(px(420))
        self.box.addWidget(w,0,Qt.AlignmentFlag.AlignHCenter)
        self.box.addStretch(1)
        first=d["first"] and d["me"] and d["connected"] and d["available"]
        box.addWidget(emblem("key" if first else "user",
                             theme.PRIMARY_LIGHT if d["available"] else theme.WINDOW_BG,
                             theme.PRIMARY if d["available"] else theme.TEXT_MUTED),0,Qt.AlignmentFlag.AlignHCenter)
        if not d["connected"] or not d["available"]:
            title="Δεν υπάρχει σύνδεση με τον Manager" if not d["connected"] else "Τα Μηνύματα δεν είναι διαθέσιμα"
            note="Η είσοδος θα είναι δυνατή μόλις συνδεθεί ο υπολογιστής" if not d["connected"] else "Ο Manager δεν έχει ξεκλειδώσει ακόμη τα Μηνύματα. Δοκιμάστε ξανά σε λίγο."
            box.addWidget(label(title,"cardTitle",True));box.addWidget(label(note,"muted",True))
            return
        box.addWidget(label("Ορίστε δικό σας κωδικό" if first else "Είσοδος εκπαιδευτικού","cardTitle",True))
        if first:
            box.addWidget(label(d["me"]["name"]+" · "+d["me"]["username"],"muted",True))
        self.user=field(box,"Νέος κωδικός" if first else "Όνομα χρήστη",secret=bool(first))
        self.password=field(box,"Επανάληψη" if first else "Κωδικός",secret=True)
        if not first:
            self.user.setText(self.username)
        error=label(ERRORS.get(d["error"],""),"warnText")
        error.setVisible(bool(d["error"]));box.addWidget(error)
        if d["error"]:
            self.password.setStyleSheet(f"border:1px solid {theme.LIVE}")
        submit=button("Αποθήκευση και είσοδος" if first else "Είσοδος")
        if first:
            rules(box,self.user,self.password,submit)
        else:
            submit.setEnabled(not d["locked"] and not d["pending"])
        def send():
            if not submit.isEnabled():
                return
            if first:
                self.state.request("first",**{"pass":self.user.text()})
                self.user.clear()
            else:
                self.username=self.user.text()
                self.state.request("login",user=self.username,**{"pass":self.password.text()})
            self.password.clear()
        if d["pending"]:
            submit.setEnabled(False)
        submit.clicked.connect(send)
        self.user.returnPressed.connect(send)
        self.password.returnPressed.connect(send)
        box.addWidget(submit)
        if not first:
            box.addWidget(label("Έξοδος αυτόματα στο τέλος της διδακτικής ώρας", "muted", True))

    def _inside(self, d):
        me = d["me"]
        self.username = ""
        top = QWidget()
        row = QHBoxLayout(top)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(emblem("user", size=28))
        row.addWidget(label(me["name"], "cardTitle"))
        if me["section"]:
            row.addWidget(self.pill(me["section"]))
        row.addStretch(1)
        out = button("Έξοδος", "pill", "exit")
        out.clicked.connect(lambda: self.state.request("logout"))
        row.addWidget(out)
        self.box.addWidget(top)
        if d["ask"]:
            self._banner("", True)
        elif d["notice"] and d["notice"][0] == "stay":
            self._banner(
                "Μένετε μέσα μέχρι τις " + str(me["exit"]["at"] or "") + ", " + me["exit"]["label"] + "."
            )
        from client.qt_chat import ClientChats
        from PySide6.QtWidgets import QStackedWidget

        tabs = QHBoxLayout()
        self.chat_tabs = QStackedWidget()
        self.chat = ClientChats(self.state.chat)
        self.chat_tabs.addWidget(self.chat)
        self.chat_buttons = []
        for i, title in enumerate(("Συζητήσεις", "Ο λογαριασμός μου")):
            tab = button(title, "tab")
            tab.setCheckable(True)
            tab.setStyleSheet(
                f"QPushButton{{background:{theme.CARD_BG};border:1px solid {theme.CARD_BORDER};"
                f"border-radius:6px;padding:8px 20px;font-size:16px;}}"
                'QPushButton[unread="true"] {padding-right:42px;}'
                f"QPushButton:checked{{background:{theme.PRIMARY_LIGHT};color:{theme.PRIMARY};border-color:{theme.PRIMARY};}}"
            )
            tab.clicked.connect(lambda _, n=i: self.switch(n))
            tabs.addWidget(tab)
            self.chat_buttons.append(tab)
        tabs.addStretch()
        self.box.addLayout(tabs)
        self.box.addWidget(self.chat_tabs, 1)
        w, box = card()
        box.addWidget(label("Ο λογαριασμός μου", "cardTitle"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(px(20))
        grid.setVerticalSpacing(px(14))
        values = [
            ("Εκπαιδευτικός", me["name"]),
            ("Όνομα χρήστη", me["username"]),
            ("Τμήμα", me["section"] or "—"),
            ("Ρόλοι", " · ".join(me["roles"]) or "—"),
            ("Κωδικός", "••••••••"),
            ("Είσοδος", "σήμερα " + me["since"] + " από αυτόν τον υπολογιστή"),
            (
                "Έξοδος",
                ("στις " + me["exit"]["at"] + ", " if me["exit"]["at"] else "") + me["exit"]["label"],
            ),
        ]
        for i, (k, v) in enumerate(values):
            grid.addWidget(label(k, "muted"), i, 0)
            if i == 3 and me["roles"]:
                tags = QWidget()
                tags_layout = QHBoxLayout(tags)
                tags_layout.setContentsMargins(0, 0, 0, 0)
                for role in me["roles"]:
                    tag = label(role, center=True)
                    tag.setStyleSheet(
                        f"border:1px solid {theme.CARD_BORDER}; border-radius:10px; padding:0 10px; color:{theme.TEXT_MUTED};"
                    )
                    tags_layout.addWidget(tag)
                tags_layout.addStretch(1)
                grid.addWidget(tags, i, 1)
            elif i == 2 and me["section"]:
                grid.addWidget(self.pill(v), i, 1, Qt.AlignmentFlag.AlignLeft)
            else:
                value = label(v)
                value.setWordWrap(False)
                if i in (0, 1):
                    value.setStyleSheet("font-weight:600;")
                grid.addWidget(value, i, 1)
        change = button("Αλλαγή…", "pill", "edit")
        change.clicked.connect(self.change)
        grid.addWidget(change, 4, 2, Qt.AlignmentFlag.AlignRight)
        grid.setColumnMinimumWidth(0, px(150))
        grid.setColumnStretch(1, 1)
        box.addLayout(grid)
        account = QWidget()
        container = QVBoxLayout(account)
        container.setContentsMargins(0, 0, 0, 0)
        container.addWidget(w)
        container.addStretch()
        self.chat_tabs.addWidget(account)
        self.switch(0)
        if d["error"]:
            self.box.addWidget(label(ERRORS.get(d["error"], ""), "warnText"))

    def switch(self, index):
        self.chat_tabs.setCurrentIndex(index)
        for i, b in enumerate(self.chat_buttons):
            b.setChecked(i == index)

    def pill(self, text):
        w = label(text, center=True)
        w.setFixedHeight(px(22))
        w.setStyleSheet(
            f"color:{theme.PRIMARY};background:{theme.PRIMARY_LIGHT};border-radius:{px(11)}px;padding:0 12px;"
        )
        return w

    def change(self):
        dlg=QDialog(self.window);dlg.setWindowTitle("Αλλαγή κωδικού");dlg.setMinimumWidth(px(520))
        box=QVBoxLayout(dlg)
        old=field(box,"Τρέχων κωδικός",secret=True)
        new=field(box,"Νέος κωδικός",secret=True)
        repeat=field(box,"Επανάληψη",secret=True)
        ok=button("Αλλαγή");rules(box,new,repeat,ok,old)
        row=QHBoxLayout();row.addStretch(1);cancel=button("Άκυρο","secondaryAction")
        row.addWidget(cancel);row.addWidget(ok);box.addLayout(row)
        cancel.clicked.connect(dlg.reject)
        def send():
            self.state.request("change",old=old.text(),**{"pass":new.text()})
            old.clear();new.clear();repeat.clear();dlg.accept()
        ok.clicked.connect(send)
        self.dialog=dlg
        hook = getattr(self, "dialog_hook", None)
        if hook:
            hook(dlg, old, new, repeat)
        else:
            dlg.exec()
        self.dialog=None
