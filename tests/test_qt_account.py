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
