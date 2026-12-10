"""Σελίδα «Ασφάλεια»: λογική (χωρίς Qt) και παράθυρο PySide6 offscreen.

Χρησιμοποιούνται πραγματικά EnrollmentServer, υπογεγραμμένο μητρώο και RegistryTrust
σε προσωρινό φάκελο· ψεύτικος είναι μόνο ο broadcaster (ποιος είναι online).
Τα Qt tests παραλείπονται αν δεν υπάρχει PySide6.
"""
import json
import os
from pathlib import Path
import socket
import tempfile
import time
import unittest
import uuid
from unittest import mock

from shared.ui.offscreen import use_offscreen
use_offscreen()  # offscreen· στα Windows και γραμματοσειρές του συστήματος

from director.auto_approvals import AutoApprovals, path_for
from director.main import RegistryTrust
from director.security import (CODE_MASKED, LAST_SEEN_SAVE_SECONDS, TAG_AUTO,
                               TEXT_JUST_NOW, TEXT_NEVER, TEXT_OK_ALL,
                               LastSeenStore, SecurityModel, ago_text, code_usage_text,
                               day_time_text, expires_text, last_seen_path, requests_text)
from shared import install_code as ic
from shared.client_registry import SignedClientRegistry
from shared.device_identity import create_device_identity
from shared.enrollment import EnrollmentServer, enroll_with_code, make_request
from tests.tls_support import LocalTLSFixture

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from director.qt_gui import DirectorWindow, create_application, release_window
    from PySide6.QtWidgets import QLabel, QPushButton
    from director.qt_security import RevokeDialog
except ImportError as exc:  # pragma: no cover - εξαρτάται από το περιβάλλον
    QT_ERROR = str(exc)
else:
    QT_ERROR = None


class FakeBroadcaster:
    """Μόνο ό,τι χρειάζεται η σελίδα: κατάσταση online και ενημερώσεις Manager."""

    def __init__(self):
        self.online: dict[str, tuple[str, float]] = {}
        self.offline: dict[str, tuple[str, float]] = {}
        self.updates = []
        self.disconnected = []

    def status_snapshot(self):
        rows = [(cid, room, True, age) for cid, (room, age) in self.online.items()]
        rows += [(cid, room, False, age) for cid, (room, age) in self.offline.items()]
        return sorted(rows)

    def update_client_info(self, client_id, room, name):
        self.updates.append((client_id, room, name))

    def disconnect_client(self, client_id):
        self.disconnected.append(client_id)
        if client_id in self.online:
            self.offline[client_id] = self.online.pop(client_id)

    def forget_client(self, client_id):
        self.disconnect_client(client_id)
        self.offline.pop(client_id, None)


class Clock:
    def __init__(self, now=1_800_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


class TextTests(unittest.TestCase):
    def test_ago_matches_mockup_wording(self):
        self.assertEqual(ago_text(20), TEXT_JUST_NOW)  # όχι μέτρημα ανά δευτερόλεπτο
        self.assertEqual(ago_text(59), "μόλις τώρα")
        self.assertEqual(ago_text(60), "πριν 1 λεπτό")
        self.assertEqual(ago_text(180), "πριν 3 λεπτά")
        self.assertEqual(ago_text(3600), "πριν 1 ώρα")
        self.assertEqual(ago_text(7200), "πριν 2 ώρες")
        self.assertEqual(ago_text(86400), "πριν 1 ημέρα")
        self.assertEqual(ago_text(3 * 86400 + 5), "πριν 3 ημέρες")
        self.assertEqual(ago_text(-5), TEXT_JUST_NOW)

    def test_expiry_says_today_tomorrow_or_date(self):
        now = time.mktime((2026, 11, 22, 7, 12, 0, 0, 0, -1))
        self.assertEqual(day_time_text(now - 86400, now), "χθες 07:12")
        self.assertEqual(expires_text(now + 3600, now), "λήγει σήμερα 08:12")
        self.assertEqual(expires_text(now + 86400, now), "λήγει αύριο 07:12")
        self.assertEqual(expires_text(now + 2 * 86400, now), "λήγει 24/11 07:12")


class LastSeenTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = last_seen_path(Path(self.temp.name) / "clients-registry.json")
        self.clock = Clock()
        self.logs = []

    def store(self):
        return LastSeenStore(self.path, clock=self.clock, log=self.logs.append)

    def saved(self):
        return json.loads(self.path.read_text(encoding="utf-8"))["clients"]

    def test_file_lives_next_to_registry(self):
        self.assertEqual(self.path.name, "clients-last-seen.json")
        self.assertEqual(self.path.parent, Path(self.temp.name))

    def test_connect_and_disconnect_are_saved_immediately_and_survive_restart(self):
        store = self.store()
        store.update([("a", "Γ1", True, 0.5)])
        self.assertEqual(self.saved(), {"a": self.clock.now - 0.5})
        self.clock.now += 30
        # Αποσύνδεση: κρατιέται η ώρα του τελευταίου heartbeat, όχι το «τώρα».
        store.update([("a", "Γ1", False, 4.0)])
        self.assertEqual(self.saved(), {"a": self.clock.now - 4.0})
        again = self.store()
        self.assertEqual(again.get("a"), self.clock.now - 4.0)
        self.assertIsNone(again.get("b"))

    def test_short_connection_seen_only_as_offline_is_saved(self):
        # Σύνδεση μικρότερη από έναν γύρο ελέγχου: φαίνεται μόνο ως αποσύνδεση.
        store = self.store()
        store.update([("a", "Γ1", False, 0.4)])
        self.assertEqual(self.saved(), {"a": self.clock.now - 0.4})

    def test_steady_online_saves_at_most_once_per_interval(self):
        store = self.store()
        store.update([("a", "Γ1", True, 0.0)])
        first = self.saved()["a"]
        self.clock.now += 10
        store.update([("a", "Γ1", True, 0.0)])
        self.assertEqual(self.saved()["a"], first)
        self.assertEqual(store.get("a"), self.clock.now)  # στη μνήμη ενημερωμένο
        self.clock.now += LAST_SEEN_SAVE_SECONDS
        store.update([("a", "Γ1", True, 0.0)])
        self.assertEqual(self.saved()["a"], self.clock.now)

    def test_flush_writes_pending_changes(self):
        store = self.store()
        store.update([("a", "Γ1", True, 0.0)])
        self.clock.now += 5
        store.update([("a", "Γ1", True, 0.0)])
        store.flush()
        self.assertEqual(self.saved()["a"], self.clock.now)

    def test_never_moves_backwards(self):
        store = self.store()
        store.update([("a", "Γ1", True, 0.0)])
        store.update([("a", "Γ1", False, 100.0)])
        self.assertEqual(store.get("a"), self.clock.now)

    def test_corrupt_or_unknown_file_is_ignored(self):
        for content in ("{", "[]", json.dumps({"version": 99, "clients": {"a": 1}}),
                        json.dumps({"version": 1, "clients": {"a": "x", "b": True}})):
            with self.subTest(content=content):
                self.path.write_text(content, encoding="utf-8")
                self.assertIsNone(self.store().get("a"))
                self.assertIsNone(self.store().get("b"))


CODE = "K7QF-M2XP-9ARD"


class SecurityFixture(LocalTLSFixture):
    def setUp(self):
        super().setUp()
        self.root = Path(self._tls_temp.name)
        self.cert = self.root / "director.crt"
        self.key = self.root / "director.key"
        self.registry_file = self.root / "clients-registry.json"
        self.registry = SignedClientRegistry(self.registry_file, self.cert, self.key)
        self.trust = RegistryTrust(self.registry, self.cert, self.key)
        self.clock = Clock(time.time())
        self.codes = ic.InstallCodeStore(ic.store_path(self.registry_file), clock=self.clock,
                                         iterations=10_000)
        self.codes.regenerate(CODE)
        self.approvals = AutoApprovals(path_for(self.registry_file), clock=self.clock,
                                       log=lambda _m: None)
        self.enrollment = EnrollmentServer(self.cert, self.key, self.trust, self.codes,
                                           host="127.0.0.1", port=0, log=lambda _m: None,
                                           on_approved=self.approvals.add)
        self.addCleanup(self.enrollment.stop)
        self.assertTrue(self.enrollment.open())  # όπως στον Manager: πάντα ανοιχτή
        self.broadcaster = FakeBroadcaster()
        self.last_seen = LastSeenStore(last_seen_path(self.registry_file), clock=self.clock,
                                       log=lambda _m: None)
        self.model = SecurityModel(self.enrollment, self.trust, self.broadcaster,
                                   self.last_seen, approvals=self.approvals, clock=self.clock)
        self.devices = {}

    def submit(self, room="C2627-Γ1", name="Board1", device="d1", hostname="DESKTOP-7F3K2"):
        """Πραγματική εγγραφή «συσκευής» με τον κωδικό εγκατάστασης· επιστρέφει το UUID."""
        if device not in self.devices:
            client_id = str(uuid.uuid4())
            self.devices[device] = (client_id, *create_device_identity(
                self.root / device, client_id))
        client_id, cert, key, password = self.devices[device]
        request = make_request(client_id, room, name, cert.read_bytes(), key.read_bytes(),
                               password, hostname=hostname)
        enroll_with_code("127.0.0.1", self.enrollment.port, self.codes.code(), request)
        return client_id

    approve = approved = submit


class SecurityModelTests(SecurityFixture, unittest.TestCase):
    def test_registration_always_open_without_notice(self):
        # Απόφαση χρήστη 22/11/2026: εγγραφές πάντα ανοιχτές, χωρίς κουμπί θύρας.
        self.assertTrue(self.enrollment.is_open)
        self.assertIsNone(self.model.port_notice())
        self.assertFalse(hasattr(self.model, "set_port_open"))

    def test_busy_port_reports_notice(self):
        self.enrollment.stop()
        with socket.socket() as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen(1)
            self.enrollment.port = busy.getsockname()[1]
            self.assertFalse(self.enrollment.open())
        notice = self.model.port_notice()
        self.assertIn(f"Η θύρα εγγραφής {self.enrollment.port} δεν άνοιξε", notice)

    def test_requests_text(self):
        self.assertEqual(requests_text(0), "")
        self.assertEqual(requests_text(1), "1 αίτηση")
        self.assertEqual(requests_text(3), "3 αιτήσεις")

    def test_auto_approval_cards_newest_first_with_reason(self):
        # Δ (απόφαση χρήστη 2/12/2026): κάθε έγκριση χωρίς κλικ γίνεται κάρτα.
        self.submit(name="Board1", device="d1", hostname="BOARD-G1")
        self.clock.now += 120
        self.submit(room="C2627-Δ1", name="PC", device="d2", hostname="DESKTOP-4H2KX")
        requests = self.model.requests()
        self.assertEqual([r.title for r in requests], ["C2627-Δ1 · PC", "C2627-Γ1 · Board1"])
        self.assertTrue(all(r.auto for r in requests))
        self.assertEqual(requests[0].reason(),
                         "Με κωδικό εγκατάστασης · όνομα Windows <b>DESKTOP-4H2KX</b>")
        self.assertEqual(requests[1].meta(self.clock.now), "")
        self.assertEqual(requests[1].ago(self.clock.now), "127.0.0.1 · πριν 2 λεπτά")
        self.assertNotIn(CODE, repr(requests))
        # Τα αρχεία καταγραφής επιβιώνουν επανεκκίνηση, μέχρι το «Εντάξει».
        again = AutoApprovals(path_for(self.registry_file))
        self.assertEqual(len(again.records()), 2)

    def test_dismiss_and_dismiss_all(self):
        self.submit(name="A", device="a")
        self.submit(name="B", device="b")
        self.submit(name="C", device="c")
        first = self.model.requests()[0]
        self.model.dismiss(first.request_id)
        self.assertEqual(len(self.model.requests()), 2)
        self.assertEqual(self.model.dismiss_all(), 2)
        self.assertEqual(self.model.requests(), [])
        self.assertEqual(AutoApprovals(path_for(self.registry_file)).records(), [])

    def test_revoke_with_new_code_changes_only_the_code(self):
        a = self.submit(name="A", device="a")
        b = self.submit(name="B", device="b")
        self.assertIsNone(self.model.revoke(a))
        self.assertEqual(self.codes.code(), CODE)
        new = self.model.revoke(b, new_code=True)
        self.assertNotEqual(new, CODE)
        self.assertEqual(self.codes.code(), new)
        self.assertEqual(self.model.rooms(), [])

    def test_code_usage_text(self):
        now = time.mktime((2026, 12, 2, 18, 0, 0, 0, 0, -1))
        self.assertEqual(code_usage_text({"uses": 0, "last_use": None}, now), "—")
        last = {"at": now - 1680, "room": "Γραφείο", "name": "Board1"}
        self.assertEqual(code_usage_text({"uses": 14, "last_use": last}, now),
                         "14 φορές · τελευταία σήμερα 17:32 (Γραφείο · Board1)")
        self.assertEqual(code_usage_text({"uses": 1, "last_use": None}, now), "1 φορά")
        self.submit()
        info = self.codes.info()
        self.assertEqual((info["uses"], info["last_use"]["name"]), (1, "Board1"))

    def test_rooms_grouped_sorted_with_online_and_last_seen(self):
        a = self.approve("C2627-Γ1", "PC", "a")
        b = self.approve("C2627-Γ1", "Board1", "b")
        c = self.approve("C2627-Δ1", "Board1", "c")
        d = self.approve("Γραφείο", "Διευθυντής-PC", "d")
        self.broadcaster.online[b] = ("C2627-Γ1", 0.2)
        self.broadcaster.offline[a] = ("C2627-Γ1", 7200.0)
        self.last_seen.update(self.broadcaster.status_snapshot())
        self.last_seen.update([(c, "C2627-Δ1", False, 3 * 86400)])
        rooms = self.model.rooms()
        self.assertEqual([r.room for r in rooms], ["C2627-Γ1", "C2627-Δ1", "Γραφείο"])
        self.assertEqual([c.name for c in rooms[0].computers], ["Board1", "PC"])
        now = self.clock.now
        self.assertEqual([c.state(now) for c in rooms[0].computers], ["Online", "πριν 2 ώρες"])
        self.assertTrue(rooms[0].online)
        self.assertEqual(rooms[1].state(now), "πριν 3 ημέρες")
        self.assertFalse(rooms[1].online)
        self.assertEqual(rooms[2].computers[0].client_id, d)
        self.assertEqual(rooms[2].state(now), TEXT_NEVER)
        self.assertEqual(self.model.totals(rooms), "4 υπολογιστές · 3 αίθουσες · 1 online")

    def test_live_status_counts_before_store_catches_up(self):
        a = self.approve("Γ1", "PC", "a")
        self.broadcaster.offline[a] = ("Γ1", 30.0)  # ο LastSeenStore δεν το έχει δει ακόμη
        [room] = self.model.rooms()
        self.assertEqual(room.computers[0].state(self.clock.now), TEXT_JUST_NOW)

    def test_room_last_seen_is_most_recent_computer(self):
        a = self.approve("Γ1", "PC", "a")
        b = self.approve("Γ1", "Board1", "b")
        self.last_seen.update([(a, "Γ1", False, 3600.0), (b, "Γ1", False, 600.0)])
        [room] = self.model.rooms()
        self.assertEqual(room.state(self.clock.now), "πριν 10 λεπτά")

    def test_change_room_rename_and_revoke(self):
        client_id = self.approve("C2627-Γ1", "Board1", "a")
        self.model.change_room(client_id, " C2627-Γ2 ")
        self.model.rename(client_id, "Board 2")
        self.assertEqual(self.broadcaster.updates[-1], (client_id, "C2627-Γ2", "Board 2"))
        [room] = self.model.rooms()
        self.assertEqual((room.room, room.computers[0].name), ("C2627-Γ2", "Board 2"))
        self.broadcaster.online[client_id] = ("C2627-Γ2", 0.1)
        self.model.revoke(client_id)
        self.assertEqual(self.broadcaster.disconnected, [client_id])
        self.assertEqual(self.model.rooms(), [])
        self.assertIsNone(self.registry.approved_entry(client_id))

    def test_invalid_metadata_gives_greek_error(self):
        client_id = self.approve("C2627-Γ1", "Board1", "a")
        with self.assertRaisesRegex(ValueError, "Μη έγκυρη αίθουσα"):
            self.model.change_room(client_id, "   ")
        with self.assertRaisesRegex(ValueError, "Μη έγκυρο όνομα"):
            self.model.rename(client_id, "x" * 65)
        with self.assertRaisesRegex(ValueError, "Η μετονομασία απέτυχε"):
            self.model.rename(str(uuid.uuid4()), "Board")


@unittest.skipIf(QT_ERROR is not None, f"PySide6 μη διαθέσιμο: {QT_ERROR}")
class SecurityPageTests(SecurityFixture, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_application()

    def setUp(self):
        super().setUp()
        from director.gui import DirectorMicrophone
        from tests.test_director_microphone import FakeStream
        self.asked = []
        self.answers = []
        self.warnings = []
        self.confirm_answer = True
        self.dialogs = []
        self.dialog_answer = True
        options = {"clock": self.clock, "ask_text": self.ask, "confirm": self.confirm,
                   "warn": self.warnings.append, "dialog_hook": self.dialog}
        mic_broadcaster = _MicBroadcaster(self.broadcaster)
        self.window = DirectorWindow(mic_broadcaster, DirectorMicrophone(FakeStream(),
                                                                         mic_broadcaster),
                                     security=self.model, security_options=options)
        self.window.timer.stop()
        self.addCleanup(lambda: (self.window.close(), release_window(self.window)))
        self.window.resize(1400, 800)
        self.window.show()
        self.window.show_page("security")
        self.page = self.window.security_page
        self.rooms = self.window.rooms_page

    def ask(self, title, label, value):
        self.asked.append((title, value))
        return self.answers.pop(0)

    def confirm(self, title, text, action):
        self.asked.append((title, text))
        return self.confirm_answer

    def dialog(self, dialog):
        self.dialogs.append(dialog)
        return self.dialog_answer

    def test_selected_tab_text_fits_in_bold(self):
        # Windows 24/11/2026: το έντονο «Υπολογιστές» κοβόταν αριστερά-δεξιά.
        from PySide6.QtGui import QFont, QFontMetrics
        for tab in (self.page.tab_requests, self.page.tab_certificates):
            bold = QFont(tab.font())
            bold.setWeight(QFont.Weight.DemiBold)
            needed = QFontMetrics(bold).horizontalAdvance(tab.text())
            self.assertGreaterEqual(tab.width(), needed + 2 * 16, tab.text())

    def test_menu_switches_page_and_title(self):
        window = self.window
        self.assertTrue(window.nav_buttons["security"].isEnabled())
        self.assertTrue(window.nav_buttons["security"].isChecked())
        self.assertFalse(window.nav_buttons["home"].isChecked())
        self.assertEqual(window.page_title.text(), "Ασφάλεια")
        self.assertIs(window.pages.currentWidget(), self.page)
        window.nav_buttons["home"].click()
        self.assertEqual((window.current_page, window.page_title.text()),
                         ("home", "Κεντρική λειτουργία"))
        self.assertFalse(window.nav_buttons["security"].isChecked())
        for key in ("scenarios", "logs", "settings"):
            self.assertFalse(window.nav_buttons[key].isEnabled())
        # Χωρίς «Ανακοινώσεις» (απόφαση χρήστη 07/12/2026): Κεντρική, Καταγραφές, Ρυθμίσεις → Ήχοι.
        self.assertNotIn("announcements", window.nav_buttons)
        # Αίθουσες: οι εγγεγραμμένοι υπολογιστές (απόφαση χρήστη 3/12/2026).
        window.nav_buttons["rooms"].click()
        self.assertEqual((window.current_page, window.page_title.text()), ("rooms", "Αίθουσες"))
        self.assertIs(window.pages.currentWidget(), self.rooms)
        keys = list(window.nav_buttons)
        self.assertEqual(keys.index("security") + 1, keys.index("settings"))

    def test_tabs_and_no_port_controls(self):
        page = self.page
        self.assertTrue(page.tab_requests.isChecked())
        self.assertFalse(page.tab_certificates.isEnabled())
        for name in ("port_button", "port_label", "port_dot", "toggle_port"):
            self.assertFalse(hasattr(page, name), name)
        self.assertFalse(page.port_notice.isVisible())
        self.assertEqual(page.port_notice.text(), "")
        # Χωρίς τίτλο (το tab λέει «Αιτήσεις»): μόνο ένδειξη πλήθους, κενή χωρίς αιτήματα.
        head = page.request_count.parentWidget()
        visible = [w.text() for w in head.findChildren(QLabel) if w.isVisibleTo(page)]
        self.assertEqual(visible, [""])
        self.assertEqual(page.tab_requests.text(), "Αιτήσεις")
        self.assertFalse(page.no_requests.isHidden())
        self.assertTrue(page.dismiss_all_button.isHidden())

    def test_auto_card_shows_how_and_ok_dismisses(self):
        # Mockup kodikos-egkatastasis/aitiseis: πράσινη ετικέτα, έντονος υπολογιστής,
        # «Με κωδικό εγκατάστασης · όνομα Windows …», χρόνος · IP και «Εντάξει».
        client_id = self.submit(hostname="DESKTOP-4H2KX")
        self.page.refresh()
        [row] = self.page.request_rows.values()
        self.assertEqual((row.tag.text(), row.tag.property("tone")), (TAG_AUTO, "ok"))
        self.assertEqual(row.title.text(), "C2627-Γ1 · Board1")
        self.assertIn("DESKTOP-4H2KX", row.reason.text())
        self.assertEqual(row.meta.text(), "")
        self.assertEqual(row.ago.text(), "127.0.0.1 · μόλις τώρα")   # πάνω δεξιά
        self.assertEqual(self.page.request_count.text(), "1 αίτηση")
        self.rooms.refresh()
        self.assertIn(client_id, self.rooms.computer_rows)  # ήδη εγκεκριμένος
        self.assertFalse(any(CODE in text for text in self.page.visible_texts()))
        row.ok.click()
        self.assertEqual(self.page.request_rows, {})
        self.assertFalse(self.page.no_requests.isHidden())
        self.rooms.refresh()
        self.assertIn(client_id, self.rooms.computer_rows)

    def test_ok_all_only_with_more_than_one_card(self):
        self.submit(name="A", device="a")
        self.page.refresh()
        self.assertTrue(self.page.dismiss_all_button.isHidden())
        self.submit(name="B", device="b")
        self.page.refresh()
        self.assertFalse(self.page.dismiss_all_button.isHidden())
        self.assertEqual(self.page.dismiss_all_button.text(), TEXT_OK_ALL)
        self.page.dismiss_all_button.click()
        self.assertEqual(self.page.request_rows, {})
        self.assertTrue(self.page.dismiss_all_button.isHidden())

    def test_computers_grouped_with_indent_and_state(self):
        a = self.approved("C2627-Γ1", "Board1", "a")
        b = self.approved("C2627-Γ1", "PC", "b")
        self.broadcaster.online[a] = ("C2627-Γ1", 0.1)
        self.broadcaster.offline[b] = ("C2627-Γ1", 7200.0)
        self.last_seen.update(self.broadcaster.status_snapshot())
        self.window.show_page("rooms")
        self.rooms.refresh()
        header = self.rooms.room_headers["C2627-Γ1"]
        self.assertFalse(hasattr(header, "count"))   # χωρίς «N υπολογιστές» (4/12/2026)
        rows = self.rooms.computer_rows
        QApplication.processEvents()
        self.assertEqual((rows[a].state.text(), rows[b].state.text()), ("Online", "πριν 2 ώρες"))
        self.assertGreater(rows[a].dot.mapTo(self.rooms, rows[a].dot.rect().topLeft()).x(),
                           header.dot.mapTo(self.rooms, header.dot.rect().topLeft()).x() + 15)
        self.assertEqual(self.rooms.totals.text(), "2 υπολογιστές · 1 αίθουσα · 1 online")

    def test_room_check_when_online_computer_has_current_version(self):
        # O kirios Kliklikos 27/11/2026: ✓ δίπλα στην αίθουσα αν ≥1 online έχει την τρέχουσα έκδοση.
        a = self.approved("C2627-Γ1", "Board1", "a")
        b = self.approved("C2627-Γ1", "PC", "b")
        c = self.approved("C2627-Γ2", "Board1", "c")
        versions = {a: "1.0.6", b: "1.0.6", c: "1.0.6"}
        target = ["1.0.6"]
        self.model.update_versions = lambda: (target[0], dict(versions))
        self.broadcaster.online[a] = ("C2627-Γ1", 0.1)
        self.broadcaster.offline[b] = ("C2627-Γ1", 60.0)
        self.broadcaster.offline[c] = ("C2627-Γ2", 60.0)  # μόνο offline → χωρίς ✓
        self.window.show_page("rooms")
        self.rooms.refresh()
        g1, g2 = self.rooms.room_headers["C2627-Γ1"], self.rooms.room_headers["C2627-Γ2"]
        self.assertFalse(g1.updated.isHidden())
        self.assertEqual(g1.updated.toolTip(), "Ενημερωμένη: 1.0.6 (Board1)")
        self.assertTrue(g2.updated.isHidden())
        # Δεξιά από το όνομα.
        QApplication.processEvents()
        self.assertGreaterEqual(g1.updated.geometry().left(), g1.name.geometry().right())
        # ✓ τέρμα δεξιά, αμέσως αριστερά από το ⋮ (4/12/2026).
        self.assertLess(g1.updated.geometry().right(), g1.menu_button.geometry().left())
        self.assertLess(g1.menu_button.geometry().left() - g1.updated.geometry().right(), 20)
        # Δύο online με την έκδοση: και τα δύο ονόματα στο tooltip.
        self.broadcaster.online[b] = self.broadcaster.offline.pop(b)
        self.rooms.refresh()
        self.assertEqual(g1.updated.toolTip(), "Ενημερωμένη: 1.0.6 (Board1, PC)")
        # Νεότερη έκδοση από την τρέχουσα μετρά ως ενημερωμένη· παλαιότερη όχι.
        versions[a], versions[b] = "1.0.7", "1.0.5"
        self.rooms.refresh()
        self.assertEqual(g1.updated.toolTip(), "Ενημερωμένη: 1.0.6 (Board1)")
        versions[a] = "1.0.5"
        self.rooms.refresh()
        self.assertTrue(g1.updated.isHidden())
        # Χωρίς εισαγωγή πακέτου: τίποτα.
        versions[a] = "1.0.6"
        target[0] = None
        self.rooms.refresh()
        self.assertTrue(g1.updated.isHidden())

    def test_room_check_hidden_without_updates(self):
        a = self.approved("C2627-Γ1", "Board1", "a")
        self.broadcaster.online[a] = ("C2627-Γ1", 0.1)
        self.rooms.refresh()
        self.assertIsNone(self.model.update_versions)
        self.assertTrue(self.rooms.room_headers["C2627-Γ1"].updated.isHidden())

    def test_menu_actions_change_room_rename_and_revoke(self):
        client_id = self.approved("C2627-Γ1", "Board1", "a")
        self.rooms.refresh()
        self.answers = ["C2627-Γ2"]
        self.rooms.computer_rows[client_id].actions["room"].trigger()
        self.assertIn("C2627-Γ2", self.rooms.room_headers)
        self.answers = ["Board 2"]
        self.rooms.computer_rows[client_id].actions["rename"].trigger()
        self.assertEqual(self.rooms.computer_rows[client_id].name.full_text, "Board 2")
        self.answers = [None]  # Ακύρωση
        self.rooms.computer_rows[client_id].actions["rename"].trigger()
        self.dialog_answer = False
        self.rooms.computer_rows[client_id].actions["revoke"].trigger()
        self.assertIsNotNone(self.registry.approved_entry(client_id))
        self.dialog_answer = True
        self.rooms.computer_rows[client_id].actions["revoke"].trigger()
        dialog = self.dialogs[-1]
        self.assertIsInstance(dialog, RevokeDialog)
        self.assertTrue(dialog.new_code.isChecked())  # προεπιλογή: νέος κωδικός
        self.assertIsNone(self.registry.approved_entry(client_id))
        self.assertNotEqual(self.codes.code(), CODE)
        self.assertEqual(self.rooms.computer_rows, {})
        self.assertEqual(self.warnings, [])

    def test_request_cards_full_width_two_lines(self):
        # Mockup aithouses/v1 #requests: σε όλο το πλάτος, δύο γραμμές, τίποτα κομμένο.
        self.submit(room="Αίθουσα Μουσικής", name="Laptop", hostname="LAPTOP-MOUS")
        self.page.refresh()
        for _ in range(3):
            QApplication.processEvents()
        [row] = self.page.request_rows.values()
        viewport = self.page.scroll.viewport()
        self.assertGreater(row.width(), viewport.width() - 40)
        self.assertEqual(row.title.text(), "Αίθουσα Μουσικής · Laptop")   # όχι «…»
        # Πάνω: ετικέτα, υπολογιστής, δεξιά «IP · χρόνος»· κάτω: πώς εγκρίθηκε και «Εντάξει».
        top = row.tag.mapTo(row, row.tag.rect().topLeft()).y()
        self.assertLess(abs(row.ago.mapTo(row, row.ago.rect().center()).y()
                            - row.tag.mapTo(row, row.tag.rect().center()).y()), 4)
        self.assertGreater(row.reason.mapTo(row, row.reason.rect().topLeft()).y(), top)
        ok = row.ok.mapTo(row, row.ok.rect().topLeft())
        self.assertGreater(ok.y(), top)
        self.assertGreater(ok.x(), row.reason.mapTo(row, row.reason.rect().topLeft()).x())
        self.assertGreater(row.ago.x(), row.title.x())

    def test_room_cards_fill_rows_and_never_clipped(self):
        for index, room in enumerate(("C2627-Α1", "C2627-Β1", "C2627-Γ1", "C2627-Δ1")):
            self.approved(room, "PC", f"r{index}")
        self.window.show_page("rooms")
        columns = {}
        for width in (900, 1366, 1680, 1920):
            self.window.resize(width, 800)
            for _ in range(3):
                QApplication.processEvents()
            page = self.rooms
            with self.subTest(width=width):
                cards = list(page.room_cards.values())
                card_min = page._room_card_minimum()
                spacing = page.room_grid.horizontalSpacing()
                expected = max(1, (page._available_width() + spacing) // (card_min + spacing))
                self.assertEqual(page.room_columns, expected)
                columns[width] = page.room_columns
                tops = [card.mapTo(page, card.rect().topLeft()).y() for card in cards]
                self.assertEqual(len(set(tops[:page.room_columns])), 1)  # μία γραμμή
                for card in cards:
                    self.assertGreaterEqual(card.width(), card_min - 1)
                    self.assertLessEqual(card.mapTo(page.scroll.viewport(),
                                                    card.rect().topRight()).x(),
                                         page.scroll.viewport().width())
        self.assertEqual(columns[1366], 2)   # +30% πλάτος (4/12/2026)· ήταν 3 (aithouses/v1)
        self.assertGreater(columns[1920], columns[1366])
        self.assertTrue(all(columns[a] <= columns[b]
                            for a, b in ((900, 1366), (1366, 1680), (1680, 1920))))

    def test_state_right_aligned_and_menu_button_is_icon(self):
        # Απόφαση χρήστη 22/11/2026: κατάσταση δεξιά, μικρό κουμπί ⋮, εικονίδια στα μενού.
        a = self.approved("C2627-Γ1", "Board1", "a")
        self.rooms.refresh()
        QApplication.processEvents()
        row = self.rooms.computer_rows[a]
        self.assertTrue(row.state.alignment() & Qt.AlignmentFlag.AlignRight)
        state_right = row.state.mapTo(row, row.state.rect().topRight()).x()
        self.assertLessEqual(row.menu_button.x() - state_right, row.layout().spacing() + 2)
        header = self.rooms.room_headers["C2627-Γ1"]
        for button in (row.menu_button, header.menu_button):
            self.assertEqual(button.text(), "")
            self.assertFalse(button.icon().isNull())
            self.assertEqual(button.width(), button.height())
        for action in [*row.actions.values(), *header.actions.values()]:
            self.assertFalse(action.icon().isNull(), action.text())
        # Μεγαλύτερα εικονίδια, κείμενο μενού ίδιο με των καρτών (απόφαση 22/11/2026).
        from director.qt_gui import px
        from shared.ui import theme
        menu = row.menu_button.menu()
        self.assertEqual(menu.objectName(), "actionMenu")
        # Εξωτερική σκιά από την εφαρμογή, όχι από το λειτουργικό (απόφαση 22/11/2026).
        self.assertTrue(menu.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
        self.assertIsNotNone(menu.graphicsEffect())
        self.assertTrue(menu.windowFlags() & Qt.WindowType.NoDropShadowWindowHint)
        self.assertEqual(menu.style().pixelMetric(menu.style().PixelMetric.PM_SmallIconSize),
                         px(theme.MENU_ICON))
        self.assertEqual(menu.font().pointSizeF(), row.name.font().pointSizeF())
        self.assertEqual([a.text() for a in header.menu_button.menu().actions()],
                         ["Μετονομασία αίθουσας…"])

    def test_rename_room_moves_all_its_computers(self):
        a = self.approved("C2627-Γ1", "Board1", "a")
        b = self.approved("C2627-Γ1", "PC", "b")
        self.rooms.refresh()
        self.answers = ["C2627-Γ9"]
        self.rooms.room_headers["C2627-Γ1"].actions["rename_room"].trigger()
        self.assertEqual(set(self.rooms.room_headers), {"C2627-Γ9"})
        self.assertEqual({self.registry.approved_entry(cid)["room"] for cid in (a, b)},
                         {"C2627-Γ9"})
        self.assertEqual(self.asked[-1][0], "Μετονομασία αίθουσας")  # χωρίς επιβεβαίωση
        self.answers = [None]  # Ακύρωση
        self.rooms.room_headers["C2627-Γ9"].actions["rename_room"].trigger()
        self.assertEqual(set(self.rooms.room_headers), {"C2627-Γ9"})
        self.assertEqual(self.warnings, [])

    def test_rename_room_to_existing_asks_to_merge(self):
        a = self.approved("C2627-Γ1", "Board1", "a")
        b = self.approved("C2627-Γ2", "PC", "b")
        self.rooms.refresh()
        self.confirm_answer = False
        self.answers = ["C2627-Γ2"]
        self.rooms.room_headers["C2627-Γ1"].actions["rename_room"].trigger()
        self.assertEqual(self.asked[-1][0], "Συγχώνευση αιθουσών")
        self.assertEqual(set(self.rooms.room_headers), {"C2627-Γ1", "C2627-Γ2"})
        self.confirm_answer = True
        self.answers = ["C2627-Γ2"]
        self.rooms.room_headers["C2627-Γ1"].actions["rename_room"].trigger()
        self.assertEqual(set(self.rooms.room_headers), {"C2627-Γ2"})
        self.assertEqual({self.registry.approved_entry(cid)["room"] for cid in (a, b)},
                         {"C2627-Γ2"})
        self.assertEqual(len(self.rooms.room_cards["C2627-Γ2"].rows), 2)

    def test_rename_room_tells_scenarios(self):
        """Εύρημα review 10/12/2026: τα σενάρια ακολουθούν τη μετονομασία/συγχώνευση."""
        self.approved("C2627-Γ1", "Board1", "a")
        self.rooms.refresh()
        renamed = []
        self.rooms.room_renamed = lambda old, new: renamed.append((old, new))
        self.answers = ["C2627-Γ9"]
        self.rooms.room_headers["C2627-Γ1"].actions["rename_room"].trigger()
        self.assertEqual(renamed, [("C2627-Γ1", "C2627-Γ9")])

    def test_logs_click_opens_rooms_when_request_gone(self):
        # Καταγραφές → η κάρτα στις «Αιτήσεις» αν υπάρχει, αλλιώς ο υπολογιστής στις Αίθουσες.
        client_id = self.submit()
        self.page.refresh()
        [ref] = self.page.request_rows
        self.window.show_page("home")
        self.assertEqual(self.window.open_computer(ref, client_id), "request")
        self.assertEqual(self.window.current_page, "security")
        self.assertEqual(self.page.request_rows[ref].property("focused"), "true")
        self.page.dismiss(ref)
        self.assertEqual(self.window.open_computer(ref, client_id), "computer")
        self.assertEqual(self.window.current_page, "rooms")
        self.assertEqual(self.rooms.computer_rows[client_id].property("focused"), "true")
        self.assertIsNone(self.window.open_computer(ref, "άγνωστος"))

    def test_invalid_rename_shows_warning(self):
        client_id = self.approved("C2627-Γ1", "Board1", "a")
        self.rooms.refresh()
        self.answers = ["x" * 70]
        self.rooms.computer_rows[client_id].actions["rename"].trigger()
        self.assertEqual(len(self.warnings), 1)
        self.assertIn("Μη έγκυρο όνομα", self.warnings[0])


class _MicBroadcaster:
    """Ο broadcaster της κεντρικής σελίδας: κατάσταση από τον ψεύτικο, στόχοι αγνοούνται."""

    def __init__(self, fake):
        self.fake = fake

    def status_snapshot(self):
        return self.fake.status_snapshot()

    def set_targets(self, **_kwargs):
        pass

    def publish(self, *_args):
        pass


if __name__ == "__main__":
    unittest.main()
