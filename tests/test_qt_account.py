import unittest
from shared.ui.offscreen import use_offscreen
use_offscreen()
from client.account import AccountState
from client.qt_client import setup_application,ClientWindow
from PySide6.QtWidgets import QLineEdit

class AccountQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=setup_application()

    def test_tab_states(self):
        account=AccountState()
        window=ClientWindow(account=account)
        self.addCleanup(window.deleteLater)
        self.assertTrue(window.tab_buttons["Μηνύματα"].isHidden())
        account.message({"op":"state","enabled":True,"available":True})
        window.account_panel.refresh()
        window.show_tab("Μηνύματα");window.show()
        self.assertFalse(window.tab_buttons["Μηνύματα"].isHidden())
        self.assertEqual(len(window.account_panel.findChildren(QLineEdit)),2)
        window.hide()
        self.assertTrue(account.enabled)
        account.disconnect();window.account_panel.refresh()
        self.assertFalse(account.connected)
        account.message({"op":"state","enabled":False,"available":False})
        window.account_panel.refresh()
        self.assertEqual(window.current_tab,"Ιστορικό")

    def test_messages(self):
        from PySide6.QtWidgets import QLabel
        from client.qt_account import ERRORS
        account = AccountState()
        window = ClientWindow(account=account)
        self.addCleanup(window.deleteLater)
        panel = window.account_panel
        account.message(dict(op="state", enabled=True, available=True))
        window.show()
        panel.refresh()
        window.show_tab("Μηνύματα")

        def check(text):
            account.revision += 1
            panel.refresh()
            self.app.processEvents()
            self.assertIn(text, " ".join(w.text() for w in panel.findChildren(QLabel) if w.isVisible()))

        for error in ("wrong", "locked", "disabled"):
            account.error = error
            check(ERRORS[error])
        account.error = None
        account.me = dict(name="Demo", username="demo", section="", roles=[], since="12:44",
                          exit={"at":"13:15", "label":"στο τέλος της 6ης ώρας"})
        account.first = True
        check("Ορίστε δικό σας κωδικό")
        account.first = False
        account.ask = dict(period="6η", ends="13:15", next="", deadline=account.clock()+110)
        check("και μετά;")
        account.message(dict(op="out", reason="period"))
        check("Έγινε έξοδος")
        window.hide()

    def test_manager_hours(self):
        import tempfile
        from pathlib import Path
        from director.messages_store import MessagesStore
        from director.qt_teaching_hours import HoursCard, HoursDialog, HoursImportDialog
        from director.school_import import open_schapps
        from PySide6.QtWidgets import QToolButton
        with tempfile.TemporaryDirectory() as root:
            store = MessagesStore(Path(root))
            store.create("demo-test")
            card = HoursCard(store, lambda dialog: None)
            self.addCleanup(card.deleteLater)
            card.refresh()
            self.assertIsNotNone(card.findChild(QToolButton, "importButton"))
            dialog = HoursDialog(card.hours, card)
            self.assertEqual(len(dialog.rows), 6)
            source = open_schapps(Path(__file__).parent/"data"/"schapps-hours-demo.data", "example-password")
            imp = HoursImportDialog(card.hours, source, "2026-2027", card)
            self.assertTrue(imp.ok.isEnabled())
            imp.ok.click()
            self.assertEqual(card.hours.all(), [("08:15", "09:00")])
