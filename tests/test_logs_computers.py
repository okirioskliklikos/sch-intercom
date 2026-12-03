"""Καταγραφές: γεγονότα υπολογιστών στην ίδια λίστα με τις ανακοινώσεις (απόφαση χρήστη 3/12/2026).

Mockup ``kodikos-egkatastasis/v3`` (#logs-pcs, click-target): αυτόματες εγκρίσεις, αιτήσεις
αλλαγής και ανακλήσεις, χωρίς κατηγορίες· κλικ → Ασφάλεια → Υπολογιστές με την κάρτα τονισμένη.
"""
import json
import unittest

from shared.ui.offscreen import use_offscreen

use_offscreen()

from director import announcement_log as al  # noqa: E402
from director.computer_events import ComputerEvents, approved_hook  # noqa: E402
from shared import change_request as cr  # noqa: E402
from tests.test_security_page import SecurityFixture, _MicBroadcaster  # noqa: E402


class LogTextTests(unittest.TestCase):
    def entry(self, **fields):
        return {"id": "x", "kind": al.KIND_PC, "start": 1764700000.0, "end": 1764700000.0,
                **fields}

    def test_texts(self):
        self.assertEqual(al.pc_text(self.entry(event="approved", via="code",
                                               hostname="DESKTOP-1", ip="10.0.0.5"))[0],
                         "Εγκρίθηκε αυτόματα · κωδικός εγκατάστασης · DESKTOP-1 · 10.0.0.5")
        self.assertEqual(al.pc_text(self.entry(event="approved", via="clone",
                                               origin_room="Εργαστήριο",
                                               origin_name="Πρότυπο"))[0],
                         "Εγκρίθηκε αυτόματα · κλώνος του Εργαστήριο · Πρότυπο")
        self.assertEqual(al.pc_text(self.entry(event="revoked", new_code=True))[0],
                         "Ανακλήθηκε · νέος κωδικός εγκατάστασης")
        change = self.entry(event="change", client_id="c", to_room="Α2", to_name="PC",
                            state="pending", created=5.0)
        self.assertEqual(al.pc_text(change), ("Αίτηση αλλαγής σε Α2 · PC · εκκρεμεί", "pending"))
        # Η αίτηση δεν περιμένει πια (έληξε ή αντικαταστάθηκε): «χωρίς απάντηση».
        self.assertEqual(al.pc_text(change, pending=lambda cid, created: False)[1], "expired")
        self.assertEqual(al.pc_text(change, pending=lambda cid, created: True)[1], "pending")

    def test_mixed_with_announcements_newest_first(self):
        log = al.AnnouncementLog.__new__(al.AnnouncementLog)
        rows = al.groups([
            {"id": "a", "kind": "live", "start": 100.0, "end": 160.0, "rooms": ["Α1"]},
            self.entry(id="p", start=200.0, end=200.0, event="revoked", room="Α1", name="PC"),
        ], now=200.0)[0]["rows"]
        self.assertEqual([(r["id"], r["kind"]) for r in rows], [("p", "pc"), ("a", "live")])
        self.assertEqual(rows[0]["rooms"], "Α1 · PC")
        del log


class ComputerEventsTests(SecurityFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.log = al.AnnouncementLog(al.log_path(self.root), clock=self.clock).load()
        self.events = ComputerEvents(self.log)
        self.enrollment.on_approved = approved_hook(self.approvals, self.events)
        self.trust.events = self.events

    def attach(self):
        self.broadcaster.send_change_status = lambda cid, status: None
        self.trust.attach(self.broadcaster)

    def pcs(self):
        return [e for e in self.log.all() if e["kind"] == al.KIND_PC]

    def lines(self):
        return [json.loads(line) for line in al.log_path(self.root).read_text(
            encoding="utf-8").splitlines()]

    def test_install_code_approval_logged_with_card_id(self):
        client_id = self.submit(hostname="DESKTOP-7F3K2")
        [entry] = self.pcs()
        [card] = self.approvals.records()
        self.assertEqual((entry["event"], entry["via"], entry["client_id"], entry["ref"]),
                         ("approved", "code", client_id, card["id"]))
        self.assertEqual(entry["hostname"], "DESKTOP-7F3K2")
        self.assertEqual(self.lines()[-1]["id"], entry["id"])   # στον δίσκο αμέσως

    def test_change_request_pending_then_decided(self):
        client_id = self.submit()
        self.attach()
        self.trust.change_request(client_id, "C2627-Γ2", "Board1")
        change = [e for e in self.pcs() if e["event"] == "change"][0]
        self.assertEqual((change["room"], change["to_room"], change["state"], change["ref"]),
                         ("C2627-Γ1", "C2627-Γ2", cr.PENDING, client_id))
        self.assertTrue(self.trust.changes.is_pending(client_id, change["created"]))
        self.assertTrue(self.model.approve_change(client_id).ok)
        change = [e for e in self.pcs() if e["event"] == "change"][0]
        self.assertEqual(change["state"], cr.APPROVED)
        self.assertEqual([e.get("state") for e in self.lines() if e.get("event") == "change"],
                         [cr.APPROVED])   # ξαναγράφτηκε, μία γραμμή
        self.assertFalse(self.trust.changes.is_pending(client_id, change["created"]))

    def test_revoke_logged_with_new_code(self):
        client_id = self.submit(room="Εργαστήριο", name="PC03")
        self.model.revoke(client_id, new_code=True)
        revoked = [e for e in self.pcs() if e["event"] == "revoked"]
        self.assertEqual([(e["room"], e["name"], e.get("new_code")) for e in revoked],
                         [("Εργαστήριο", "PC03", True)])

    def test_reload_keeps_pc_entries(self):
        self.submit()
        reloaded = al.AnnouncementLog(al.log_path(self.root), clock=self.clock).load()
        self.assertEqual([e["event"] for e in reloaded.all()], ["approved"])
        self.assertFalse(reloaded.all()[0].get("interrupted"))


class LogsNavigationTests(ComputerEventsTests):
    @classmethod
    def setUpClass(cls):
        from director.qt_gui import create_application
        cls.app = create_application()

    def window(self):
        from director.gui import DirectorMicrophone
        from director.qt_gui import DirectorWindow, release_window
        from tests.test_director_microphone import FakeStream
        mic = _MicBroadcaster(self.broadcaster)
        window = DirectorWindow(mic, DirectorMicrophone(FakeStream(), mic), security=self.model,
                                security_options={"clock": self.clock},
                                announcement_log=self.log)
        window.timer.stop()
        self.addCleanup(release_window, window)   # κλείνει και σβήνει, αν ζει ακόμη
        window.show_page("logs")
        return window

    def test_row_click_focuses_request_card_then_computer(self):
        client_id = self.submit()
        window = self.window()
        [row] = [r for r in window.logs_page.rows if r["kind"] == al.KIND_PC]
        self.assertEqual(row["rooms"], "C2627-Γ1 · Board1")
        widget = window.logs_page.row_widgets[row["id"]]
        self.assertFalse(widget.expandable)
        window.logs_page.open_computer(row)
        self.assertEqual(window.current_page, "security")
        card = window.security_page.request_rows[row["ref"]]
        self.assertEqual(card.property("focused"), "true")
        # Μετά το «Εντάξει» η κάρτα φεύγει: τονίζεται ο υπολογιστής στις «Αίθουσες».
        self.model.dismiss(row["ref"])
        window.show_page("logs")
        self.assertEqual(window.open_computer(row["ref"], client_id), "computer")
        self.assertEqual(window.current_page, "rooms")
        self.assertEqual(window.rooms_page.computer_rows[client_id].property("focused"),
                         "true")

    def test_close_right_after_click_no_error(self):
        # Windows 3/12/2026: «Internal C++ object … already deleted» όταν το παράθυρο
        # κλείνει πριν τρέξουν οι καθυστερημένες κλήσεις (κύλιση, σβήσιμο τονισμού).
        import sys
        from PySide6.QtCore import QTimer
        from director.qt_gui import release_window
        self.submit()
        window = self.window()
        [row] = [r for r in window.logs_page.rows if r["kind"] == al.KIND_PC]
        window.logs_page.open_computer(row)
        window.show_page("security")
        window.security_page.show_tab("Πιστοποιητικά")
        errors = []
        hook, sys.excepthook = sys.excepthook, lambda *exc: errors.append(exc[1])
        self.addCleanup(setattr, sys, "excepthook", hook)
        window.close()
        release_window(window)
        done = []
        QTimer.singleShot(50, lambda: done.append(True))
        while not done:
            self.app.processEvents()
        self.assertEqual(errors, [])

    def test_card_has_no_title_and_pending_shown(self):
        client_id = self.submit()
        self.attach()
        self.trust.change_request(client_id, "C2627-Γ2", "Board1")
        window = self.window()
        change = [r for r in window.logs_page.rows if r.get("event") == "change"][0]
        self.assertEqual(change["state"], "pending")
        self.assertIn("εκκρεμεί", window.logs_page.row_widgets[change["id"]].text.text())


if __name__ == "__main__":
    unittest.main()
