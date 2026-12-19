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
