"""5C2 στον Manager: αιτήματα αλλαγής στο μητρώο και στη σελίδα Ασφάλεια.

(Η διόρθωση αιτήματος εγγραφής έφυγε με τον κωδικό εγκατάστασης, Δ 2/12/2026: η εγγραφή
εγκρίνεται αμέσως, οπότε δεν υπάρχει εκκρεμές αίτημα για διόρθωση.)"""
import unittest
import uuid

from shared.ui.offscreen import use_offscreen

use_offscreen()

from director.security import KIND_CHANGE, TAG_CHANGE, TEXT_OFFLINE  # noqa: E402
from shared import change_request as cr  # noqa: E402
from tests.test_security_page import SecurityFixture  # noqa: E402


class SecurityChangeTests(SecurityFixture, unittest.TestCase):
    def approved(self):
        client_id = self.submit()
        self.model.dismiss_all()  # μόνο το αίτημα αλλαγής στη στήλη «Αιτήσεις»
        self.sent = []
        self.broadcaster.send_change_status = lambda cid, status: self.sent.append(
            (cid, status["state"]))
        self.trust.attach(self.broadcaster)
        return client_id

    def test_change_card_and_approve_updates_registry(self):
        client_id = self.approved()
        self.assertEqual(self.trust.change_request(client_id, "C2627-Γ2", "Board1")["state"],
                         cr.PENDING)
        [view] = self.model.requests()
        self.assertEqual((view.kind, view.old_room, view.room), (KIND_CHANGE, "C2627-Γ1",
                                                                  "C2627-Γ2"))
        self.assertFalse(view.online)
        self.assertIn(TEXT_OFFLINE, view.meta(self.clock()))
        decision = self.model.approve_change(client_id)
        self.assertTrue(decision.ok)
        entry = self.registry.approved_entry(client_id)
        self.assertEqual(entry["room"], "C2627-Γ2")
        self.assertIn((client_id, "C2627-Γ2", "Board1"), self.broadcaster.updates)
        self.assertEqual(self.model.requests(), [])
        self.assertEqual(self.sent, [(client_id, cr.APPROVED)])

    def test_deny_keeps_registry(self):
        client_id = self.approved()
        self.trust.change_request(client_id, "C2627-Γ2", "Board1")
        self.assertFalse(self.model.deny_change(client_id).ok)
        self.assertEqual(self.registry.approved_entry(client_id)["room"], "C2627-Γ1")
        self.assertEqual(self.trust.changes.status_for(client_id)["state"], cr.DENIED)

    def test_unapproved_cannot_request_and_revoke_forgets(self):
        with self.assertRaises(ValueError):
            self.trust.change_request(str(uuid.uuid4()), "C2627-Γ2", "Board1")
        client_id = self.approved()
        self.trust.change_request(client_id, "C2627-Γ2", "Board1")
        self.trust.revoke(client_id, self.broadcaster)
        self.assertEqual(self.trust.changes.pending(), [])

    def test_change_card_in_security_page(self):
        from director.qt_gui import create_application
        from director.qt_security import SecurityPage
        create_application()
        client_id = self.approved()
        self.trust.change_request(client_id, "C2627-Γ2", "Board1")
        page = SecurityPage(self.model, clock=self.clock)
        self.addCleanup(page.deleteLater)
        page.refresh()
        row = page.request_rows[client_id]
        self.assertTrue(row.change)
        self.assertEqual(row.tag.text(), TAG_CHANGE)
        row.approve.click()
        self.assertEqual(self.registry.approved_entry(client_id)["room"], "C2627-Γ2")


if __name__ == "__main__":
    unittest.main()
