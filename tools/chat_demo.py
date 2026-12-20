"""Συνθετικές συνομιλίες για τα δύο εργαλεία επίδειξης."""

from datetime import datetime, timedelta

TEXT = [
    "Καλημέρα. Μπορείτε να μου στείλετε ως αύριο πόσα παιδιά έφεραν την υπεύθυνη δήλωση για την εκδρομή;",
    "Καλημέρα! Ως τώρα 19 από τα 22. Θα υπενθυμίσω στους υπόλοιπους.",
    "Καλημέρα. Υπάρχουν ακόμη 3 που δεν την έφεραν;",
    "Ναι, θα το φέρουν αύριο όλοι.",
    "Τέλεια, ευχαριστώ πολύ.",
]
GROUP = [
    "Καλημέρα σε όλους. Σήμερα στις 12:25 θα γίνει άσκηση σεισμού. Θα ακουστεί το κουδούνι του συναγερμού.",
    "Το Α2 είναι στη γυμναστική εκείνη την ώρα. Βγαίνουμε από την αυλή;",
    "Ναι, μαζεύεστε κατευθείαν στο σημείο συγκέντρωσης.",
    "Το Γ2 θα αργήσει 10 λεπτά να επιστρέψει από την εκκλησία.",
]


def messages(key, teacher, group=False):
    stamps = (
        ["08:10", "08:32", "08:35", "10:31"] if group else ["13:05", "13:20", "10:15", "10:42", "10:44"]
    )
    for i, text in enumerate(GROUP if group else TEXT):
        day = datetime.now() - timedelta(days=int(i < 2 and not group))
        sender = ("b" if i == 1 else "z") if group else teacher
        yield dict(
            id=key + str(i),
            conv=key,
            at=day.date().isoformat() + "T" + stamps[i] + ":00",
            name=("Βασιλείου Γιώργος" if i == 1 else "Ζαχαρίου Κώστας")
            if group and i % 2
            else "Αθανασίου Ελένη"
            if i % 2
            else "Διεύθυνση",
            text=text,
            **{"from": sender if i % 2 else "manager"},
        )


def client_demo(window, account, mode):
    chat = account.chat
    chat.me = "a"
    chat.ready = True
    view = window.account_panel.chat
    for key, title in (("direct", "Διεύθυνση"), ("group", "Υπεύθυνοι τμήματος")):
        thread = list(messages(key, "a", key == "group"))
        if key == "direct":
            thread = thread[-3:]
            chat.names[key] = {"manager": "Διεύθυνση", "a": "Αθανασίου Ελένη"}
            chat.read[key] = {"manager": thread[1]["id"]}
            chat.times[key] = {"manager": "10:43"}
        chat.pages[key] = thread
        chat.rows.append(
            dict(
                id=key,
                title=title,
                kind=key,
                members=12,
                summary="@Υπεύθυνοι τμήματος + Νικολάου Δήμητρα",
                last=thread[-1],
                unread=(
                    2
                    if key == "group" and mode != "group"
                    else 1
                    if key == "direct" and mode in ("list", "projector", "new", "account")
                    else 0
                ),
                auto_delete=True,
                cleared_at=None,
            )
        )
    from shared.ui.chat import badge

    window.who.setText("Α1 · Board1")
    total = sum(r["unread"] for r in chat.rows)
    window.account_panel.refresh()
    badge(window.tab_buttons["Μηνύματα"], total)
    view.outputs = lambda: 2 if mode == "projector" else 1
    view.panel.rows = []
    view.refresh()
    if mode in ("thread", "group"):
        view.panel.select("direct" if mode == "thread" else "group")
    if mode == "writing":
        view.panel.select("direct")
        view.panel.edit.setPlainText("Ευχαριστώ, καλή συνέχεια!")
        view.panel.edit.setFocus()
    if mode == "account":
        window.account_panel.switch(1)
    if mode == "new":
        window.show_tab("Ιστορικό")
        window.chat_bar.show()


def manager_demo(window, store):
    from director.teachers import Teachers
    from director.chats import section, conversation

    chat = window.accounts.chats

    def seed():
        with store.transaction:
            teachers = [p for p in Teachers(store).all() if p.active]
            data = store.load()
            # Συνθετικός κατάλογος για το αναπτυσσόμενο μενού του προτύπου.
            from director.teacher_roles import DEFAULT_ROLES

            data["teacher_roles"] = [
                dict(id=k, name=n)
                for k, n in DEFAULT_ROLES
                if k in ("english", "informatics", "physical", "inclusion", "french")
            ]
            chats = section(data)
            for i, teacher in enumerate([teachers[j] for j in (0, 3, 2, 6, 7)]):
                c = conversation(
                    "direct",
                    datetime.now(),
                    teacher_id=teacher.id,
                    title=teacher.full_name,
                )
                chats["conversations"].append(c)
                thread = list(messages(c["id"], teacher.id))
                if i:
                    sample = (
                        "",
                        "Μπορώ να έρθω στο γραφείο σας;",
                        "Ευχαριστώ!",
                        "Το έγγραφο είναι στη γραμματεία.",
                        "Ο προβολέας της αίθουσας δεν λειτουργεί.",
                    )
                    when = (datetime.now() - timedelta(days=(0, 0, 1, 4, 5)[i])).replace(
                        hour=9, minute=58
                    )
                    thread = [
                        dict(thread[1], at=when.isoformat(), name=teacher.full_name, text=sample[i])
                    ]
                    if i in (2, 3):
                        thread[0]["from"] = "manager"
                chats["messages"].extend(thread)
                chats["read"][c["id"]] = {"manager": thread[-1]["id"], teacher.id: thread[-1]["id"]}
            chats["read"][chats["conversations"][1]["id"]] = {}
            trip = conversation(
                "group",
                datetime.now(),
                roles=["@all"],
                people=[],
                title="Εκδρομή Ε΄ τάξης",
            )
            chats["conversations"].append(trip)
            chats["messages"].append(
                dict(
                    id="trip",
                    conv=trip["id"],
                    text="Η αναχώρηση είναι στις 08:15.",
                    name="Διεύθυνση",
                    at=(datetime.now() - timedelta(days=1)).replace(hour=12).isoformat(),
                    **{"from": "manager"},
                )
            )
            chats["seen_at"] = {chats["conversations"][0]["id"]: {teachers[0].id: "10:45"}}
            group = conversation(
                "group",
                datetime.now(),
                roles=["@section"],
                people=[teachers[12].id],
                title="Υπεύθυνοι τμήματος",
            )
            chats["conversations"].append(group)
            group_thread = list(messages(group["id"], "", True))
            chats["messages"].extend(group_thread)
            from director.chats import members

            group_ids = members(group, {t.id: t for t in teachers})
            ids = [p.id for p in teachers if p.id in group_ids]
            chats["read"][group["id"]] = {tid: group_thread[2]["id"] for tid in ids[:9]}
            store.save(data)
            chat.publish(data)
            window.accounts._view = (tuple((p.id, p.section, "Board1") for p in teachers[:4]), {})

    window.accounts.work.submit(seed).result()
    from PySide6.QtWidgets import QApplication

    QApplication.processEvents()
    window.messages_page.chats_panel.select(chat.view[0][0]["id"])
    window.refresh()


def manager_gallery(window, folder):
    """Λήψη των πραγματικών widgets. Το offscreen Qt δεν συνθέτει top-level παράθυρα."""
    from PySide6.QtWidgets import QApplication, QPushButton, QLabel, QLineEdit
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QPainter, QColor
    from director.qt_chats import GroupDialog, menu_offset, new_menu, thread_menu
    from shared.ui.chat import label, t

    app = QApplication.instance()
    page = window.messages_page
    panel = page.chats_panel
    service = panel.service
    panel.timer.stop()
    page.timer.stop()

    def settle():
        for _ in range(6):
            app.processEvents()

    def tooltip_overlay(painter, point, widget):
        # Ο offscreen compositor δεν προσθέτει τις σκιές παραθύρων του συστήματος.
        from PySide6.QtWidgets import QGraphicsDropShadowEffect, QGraphicsScene

        scene = QGraphicsScene()
        layer = scene.addPixmap(widget.grab())
        shadow = QGraphicsDropShadowEffect()
        shadow.setBlurRadius(22)
        shadow.setOffset(0, 5)
        shadow.setColor(QColor(31, 41, 55, 55))
        layer.setGraphicsEffect(shadow)
        bounds = scene.itemsBoundingRect().adjusted(-24, -24, 24, 30)
        scene.render(painter, bounds.translated(point), bounds)

    def grab(name, dialog=None, menu=None, anchor=None, tip=None):
        if dialog:
            dialog.show()
        settle()
        image = window.grab()
        painter = QPainter(image)
        parent = window
        origin = QPoint()
        if dialog:
            origin = window.rect().center() - dialog.rect().center()
            parent = dialog
            painter.drawPixmap(origin, dialog.grab())
        if menu:
            menu.ensurePolished()
            menu.resize(menu.sizeHint())
            offset = menu_offset(menu, anchor, anchor.objectName() != "add_people")
            point = origin + anchor.mapTo(parent, offset)
            point.setY(min(point.y(), window.height() - menu.height() - 10))
            menu.show()
            if name in ("menou", "menou-omadas"):
                menu.setActiveAction(next(a for a in menu.actions() if a.isCheckable()))
            settle()
            painter.drawPixmap(point, menu.grab())
            menu.hide()
        if tip:
            text = label(tip.toolTip(), size=14)
            text.setWordWrap(True)
            text.setFixedWidth(330)
            text.setStyleSheet(
                f"background:{t.CARD_BG};border:1px solid {t.CARD_BORDER};padding:10px;font-size:14px;"
            )
            text.adjustSize()
            text.setFixedHeight(text.heightForWidth(330))
            point = tip.mapTo(window, tip.rect().bottomRight()) - QPoint(
                330, tip.height() + text.height() + 4
            )
            point.setY(max(10, point.y()))
            tooltip_overlay(painter, point, text)
        painter.end()
        if dialog:
            dialog.hide()
        assert image.save(str(folder / f"syzitiseis-app-m-{name}.png"))

    online = tuple((p.id, p.section, "Board1") for p in list(service.view[2].values())[:4])

    def select(row):
        panel.select(row["id"])
        service.a.work.submit(lambda: None).result()
        service.a._view = (online, {})
        panel.refresh()
        window.refresh()
        settle()

    rows = service.view[0]
    direct = rows[0]
    group = next(r for r in rows if r["title"] == "Υπεύθυνοι τμήματος")
    select(direct)
    grab("lista")
    panel.edit.setPlainText("Θα σας περιμένω στο γραφείο στο διάλειμμα")
    panel.edit.setFocus()
    grab("grafei")
    panel.edit.clear()
    grab("nea", menu=new_menu(panel), anchor=panel.new)
    grab("nea-atomiki", panel.direct_dialog()[0])

    def options(name, row):
        anchor = panel.header.findChild(QPushButton, "chatOptions")
        grab(name, menu=thread_menu(panel, row), anchor=anchor)

    options("menou", direct)
    grab("diagrafi-periexomenou", panel.delete_dialog(direct, False))

    def change(op, row):
        assert service.submit(op, conv=row["id"]).result() is None
        select(row)

    change("auto", direct)
    grab("xoris-autodiagrafi")
    change("auto", direct)
    select(group)
    grab("omadiki")
    receipt = panel.thread.widget().findChild(QLabel, "receipt")
    assert receipt and "9/12" in receipt.text(), receipt.text() if receipt else "receipt"
    grab("diavastike-apo", tip=receipt)
    options("menou-omadas", group)
    grab("diagrafi-syzitisis", panel.delete_dialog(group, True))
    grab("meli", GroupDialog(*service.view[2:], group["source"], panel))
    dialog = GroupDialog(*service.view[2:], {}, panel)
    dialog.title.setText(group["title"])
    dialog.change("roles", "@section")
    settle()
    grab("nea-omada", dialog)
    for k, name in (("roles", "rolos"), ("people", "atomo")):
        popup = dialog.popup_menu(k)
        if k == "people":
            popup.actions()[0].defaultWidget().findChild(QLineEdit).setText("νικολ")
        grab(
            "nea-omada-" + name,
            dialog,
            popup,
            dialog.lines[k].itemAt(dialog.lines[k].count() - 2).widget(),
        )

    def change_members():
        with service.a.store.transaction:
            data = service.a.store.load()
            for r in data["teachers"]:
                if r["surname"] == "Ευαγγέλου":
                    r["section"] = ""
                if r["surname"] == "Κυριακίδης":
                    r.update(section="Γ1", surname="Παπαδοπούλου", first_name="Ειρήνη")
            service.a.store.save(data)
            # Το δείγμα τοποθετεί τις πραγματικές εγγραφές αλλαγής μελών
            # ανάμεσα στα μηνύματα των 08:32 και 08:35.
            from director.chats import section

            history = section(data)["messages"]
            for entry in history:
                if entry["conv"] == group["id"] and "event" in entry:
                    entry["at"] = entry["at"][:11] + "08:33:00"
            history.sort(key=lambda m: (m["at"], m.get("event", "")))
            service.a.store.save(data)
            service.publish(data)

    service.a.work.submit(change_members).result()
    select(group)
    grab("omadiki-allagi")
    change("clear", direct)
    grab("meta-diagrafi")
    page.lock()
    window.activateWindow()
    grab("kleidomeno")
    page.password.setText("demo-2026")
    page.try_unlock()
    service.a.work.submit(lambda: None).result()
    service.view = ([], {}, *service.view[2:])
    panel.select(None)
    panel.refresh()
    window.refresh()
    grab("keno")


def notification_preview(tray):
    """Προσομοίωση της επιφάνειας εργασίας. Η εμφάνιση του toast ανήκει στα Windows."""
    from PySide6.QtGui import QPixmap, QPainter, QLinearGradient, QColor, QFont
    from shared.ui import icons, theme
    from unittest.mock import patch

    tray.window.hide()
    tray.account.chat.notice = "direct"
    with patch.object(tray.tray, "showMessage") as toast:
        tray.chat_notice()
        title, message = toast.call_args.args[:2]
    canvas = QPixmap(1024, 740)
    p = QPainter(canvas)
    background = QLinearGradient(0, 0, 360, 800)
    background.setColorAt(0, QColor("#3c709f"))
    background.setColorAt(1, QColor("#24486f"))
    p.fillRect(canvas.rect(), background)
    p.fillRect(0, 696, 1024, 44, QColor(theme.SIDEBAR_BG))
    p.setBrush(QColor(theme.CARD_BG))
    p.setPen(QColor(theme.CARD_BORDER))
    p.drawRoundedRect(650, 614, 356, 68, 10, 10)
    p.drawPixmap(665, 627, icons.app_pixmap(28))
    p.drawPixmap(872, 705, tray.tray.icon().pixmap(24, 24))
    p.setPen(QColor(theme.TEXT))
    p.setFont(QFont("Sans", 11, QFont.Weight.Bold))
    p.drawText(704, 642, title)
    p.setFont(QFont("Sans", 11))
    p.drawText(704, 664, message)
    p.drawText(978, 643, "×")
    p.setFont(QFont("Sans", 9))
    p.drawText(905, 720, "ΕΛ")
    p.drawText(966, 714, "10:44")
    p.drawText(940, 731, "19/12/2026")
    p.end()
    return canvas


if __name__ == "__main__":
    import sys, subprocess
    from pathlib import Path
    from shared.ui.offscreen import use_offscreen

    use_offscreen()
    folder = Path(sys.argv[1])
    folder.mkdir(exist_ok=True, parents=True)
    subprocess.run(
        [sys.executable, "-m", "tools.security_demo", "--chat-gallery", str(folder)],
        check=True,
    )
    for mode, name in zip(
        ("list", "thread", "group", "projector", "account", "new", "writing", "notification"),
        (
            "lista",
            "synomilia",
            "omadiki",
            "provoleas",
            "logariasmos",
            "neo-minima",
            "grafei",
            "eidopoiisi",
        ),
    ):
        subprocess.run(
            [
                sys.executable,
                "-m",
                "tools.client_demo",
                "--chat",
                mode,
                "--screenshot",
                str(folder / f"syzitiseis-app-c-{name}.png"),
            ],
            check=True,
        )
