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
            chats = section(data)
            for i, teacher in enumerate([teachers[j] for j in (0, 3, 2, 6, 7)]):
                c = conversation(
                    "direct", datetime.now(), teacher_id=teacher.id, title=teacher.full_name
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
                "group", datetime.now(), roles=["@all"], people=[], title="Εκδρομή Ε΄ τάξης"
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
            chats["messages"].extend(messages(group["id"], "", True))
            store.save(data)
            chat.publish(data)
            window.accounts._view = (((teachers[0].id, "Α1", "Board1"),), {})

    window.accounts.work.submit(seed).result()
    from PySide6.QtWidgets import QApplication

    QApplication.processEvents()
    window.messages_page.chats_panel.select(chat.view[0][0]["id"])
    window.refresh()
