import unittest
from shared.ui.offscreen import use_offscreen

use_offscreen()
from client.account import AccountState
from client.qt_chat import ClientChats
from client.qt_client import setup_application
from director.qt_chats import GroupDialog
from director.teachers import Teacher


class ChatQt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = setup_application()

    def test_projection(self):
        chat = AccountState().chat
        chat.rows = [
            dict(
                kind="direct",
                title="Διεύθυνση",
                id="direct",
                last=None,
                unread=0,
                auto_delete=True,
                cleared_at=None,
            )
        ]
        view = ClientChats(chat)
        self.addCleanup(view.deleteLater)
        view.show()
        view.panel.select("direct")
        view.panel.edit.setPlainText("δοκιμή")
        for n in (2, 0, 1):
            view.outputs = lambda: n
            view.refresh()
            self.assertEqual(view.panel.isVisible(), n == 1)
            self.assertEqual(view.panel.edit.toPlainText(), "δοκιμή")
        view.hide()

    def test_members(self):
        teacher = Teacher.from_record(dict(id="a", username="demo", surname="Δοκιμή", section="Α1"))
        dialog = GroupDialog({"a": teacher}, {"@section": "Υπεύθυνοι τμήματος"}, {}, None)
        self.addCleanup(dialog.deleteLater)
        dialog.title.setText("Ομάδα")
        self.assertFalse(dialog.ok.isEnabled())
        dialog.change("roles", "@section")
        self.assertTrue(dialog.ok.isEnabled())
        dialog.change("people", "a")
        self.assertEqual(dialog.listing.count(), 1)

    def test_menus(self):
        from director.qt_chats import thread_menu, new_menu
        from PySide6.QtWidgets import QWidget

        parent = QWidget()
        self.addCleanup(parent.deleteLater)
        self.assertEqual(len(new_menu(parent).actions()), 2)
        for group in (True, False):
            menu = thread_menu(parent, dict(kind="group" if group else "direct", auto_delete=group))
            actions = [item for item in menu.actions() if not item.isSeparator()]
            self.assertEqual(
                [a.data()[0] for a in actions],
                ["users", "edit", "chat_clock", "eraser", "trash"]
                if group
                else ["chat_clock", "eraser"],
            )
            self.assertEqual(sum(a.data()[1] for a in actions), 2 if group else 1)
            self.assertEqual(next(a for a in actions if a.isCheckable()).isChecked(), group)
            menu.resize(menu.sizeHint())
            self.assertFalse(menu.grab().isNull())

    def test_dialog_shade_tracks_parent_and_closes(self):
        from PySide6.QtWidgets import QWidget
        from director.qt_chats import ChatDialog

        parent = QWidget()
        self.addCleanup(parent.deleteLater)
        parent.show()
        dialog = ChatDialog("Δοκιμή", parent)
        dialog.show()
        self.app.processEvents()
        shade = dialog.shade
        self.assertTrue(shade.isVisible())
        parent.resize(900, 600)
        self.app.processEvents()
        self.assertEqual(shade.geometry(), parent.rect())
        dialog.reject()
        self.assertFalse(shade.isVisible())
        self.assertIsNone(dialog.shade)
        parent.hide()

    def test_membership_notice_wraps(self):
        from shared.ui.chat import membership_event

        short = membership_event("Μπήκε μέλος", "08:33", 360)
        long = membership_event("Αλλαγή τμήματος " * 7, "08:33", 360)
        for notice in (short, long):
            self.addCleanup(notice.deleteLater)
            notice.adjustSize()
            self.assertLessEqual(notice.width(), 360)
        self.assertGreater(long.height(), short.height())

    def test_role_popup(self):
        teacher = Teacher.from_record(dict(id="a", username="demo", surname="Δοκιμή", section="Α1"))
        dialog = GroupDialog(
            {"a": teacher},
            {"@all": "Όλοι", "@section": "Υπεύθυνοι τμήματος", "test": "Δοκιμή"},
            {},
            None,
        )
        self.addCleanup(dialog.deleteLater)
        menu = dialog.popup_menu("roles")
        first, separator, section, empty = menu.actions()
        self.assertEqual(first.text(), "@Όλοι")
        self.assertTrue(separator.isSeparator())
        self.assertEqual(section.data()[2], 1)
        self.assertTrue(empty.isEnabled())
        self.assertEqual(empty.data()[2], 0)
        empty.trigger()
        self.assertEqual(dialog.selection["roles"], ["test"])

    def test_people_popup_tracks_filtered_rows(self):
        from PySide6.QtWidgets import QLineEdit, QListWidget

        people = {
            str(i): Teacher.from_record(dict(id=str(i), username=f"demo{i}", surname=name))
            for i, name in enumerate(("Δοκιμή", "Δείγμα", "Άλλο"))
        }
        dialog = GroupDialog(people, {}, {}, None)
        self.addCleanup(dialog.deleteLater)
        widget = dialog.popup_menu("people").actions()[0].defaultWidget()
        search = widget.findChild(QLineEdit)
        listing = widget.findChild(QListWidget)
        full = listing.height()
        search.setText("δοκιμη")
        self.assertEqual(listing.height(), 38)
        self.assertEqual(sum(not listing.item(i).isHidden() for i in range(3)), 1)
        search.clear()
        self.assertEqual(listing.height(), full)

    def test_conversation_geometry(self):
        from PySide6.QtWidgets import QFrame
        from shared.ui.chat import ChatPanel

        class Panel(ChatPanel):
            def submit(self):
                pass

        for manager, width, limit in ((True, 1076, 450), (False, 734, 538)):
            panel = Panel(manager)
            self.addCleanup(panel.deleteLater)
            panel.resize(width, 560)
            panel.select("thread")
            panel.show()
            self.app.processEvents()
            if manager:
                self.assertEqual(panel.left.width(), 360)
                self.assertEqual(panel.search.x() - panel.listing.x(), 8)
            row = dict(kind="direct", title="Δοκιμή", auto_delete=True)
            data = [
                dict(
                    id="1",
                    at="2026-12-20T08:10:00",
                    text="Δοκιμή " * 28,
                    **{"from": "a"},
                )
            ]
            panel.display(row, data, {}, {}, "")
            self.app.processEvents()
            bubble = panel.thread.widget().findChild(QFrame, "bubble")
            self.assertAlmostEqual(bubble.width(), limit, delta=2)
            panel.hide()

    def test_gallery_matches_reference_states_and_sizes(self):
        from pathlib import Path
        from PySide6.QtGui import QImageReader

        root = Path(__file__).resolve().parents[1] / "docs" / "mockups"
        references = {
            p.name.replace("syzitiseis-", "syzitiseis-app-"): p
            for p in root.glob("syzitiseis-[cm]-*.png")
        }
        self.assertEqual(set(references), {p.name for p in root.glob("syzitiseis-app-*.png")})
        for name, reference in references.items():
            with self.subTest(name=name):
                self.assertEqual(
                    QImageReader(str(root / name)).size(),
                    QImageReader(str(reference)).size(),
                )
