"""5C3: «Νέα ταυτότητα στο <IP>» από τον Manager και κλώνοι με σύσταση (phase5.md §6.6, §6.7).

Δ (2/12/2026): η σύσταση εγκρίνεται αυτόματα και γίνεται κάρτα «Εγκρίθηκε αυτόματα»."""
from pathlib import Path
import socket
import tempfile
import time
import unittest
import uuid

from shared.ui.offscreen import use_offscreen

use_offscreen()

from client import status as st  # noqa: E402
from client.identity_reset import old_identity  # noqa: E402
from director.broadcast import AudioBroadcaster  # noqa: E402
from director.security import TAG_AUTO, new_identity_action  # noqa: E402
from shared.audio import (MESSAGE_NEW_IDENTITY, decode_new_identity,  # noqa: E402
                          encode_new_identity, receive_message)
from shared.client_registry import RegistryError  # noqa: E402
from shared.device_identity import create_device_identity  # noqa: E402
from shared.enrollment import (SPONSOR_CLONE, SPONSOR_RESET, EnrollmentError,  # noqa: E402
                               enroll_sponsored, make_request, make_sponsor)
from tests.test_security_page import SecurityFixture  # noqa: E402

TOKEN = "0123456789abcdef0123456789abcdef"


class SponsorFixture(SecurityFixture):
    """Μία εγκεκριμένη ταυτότητα «Πρότυπο» και υποβολή νέων αιτημάτων με σύσταση."""

    def setUp(self):
        super().setUp()
        self.origin_id = self.submit("C2627-Εργ", "Πρότυπο", device="origin")
        self.model.dismiss_all()
        _cid, self.origin_cert, self.origin_key, self.origin_password = self.devices["origin"]

    def sponsored(self, kind=SPONSOR_CLONE, *, token="", room="C2627-Εργ", name="HOST-7",
                  key=None, password=None, origin=None):
        client_id = str(uuid.uuid4())
        cert, keyfile, pw = create_device_identity(self.root / client_id[:8], client_id)
        request = make_request(client_id, room, name, cert.read_bytes(), keyfile.read_bytes(), pw,
                               hostname="DESKTOP-Q81LM")
        request = make_sponsor(request, kind, origin or self.origin_id, token,
                               (key or self.origin_key).read_bytes(),
                               password or self.origin_password)
        result = enroll_sponsored("127.0.0.1", self.enrollment.port, self.cert, request)
        return client_id, result


class EncodingTests(unittest.TestCase):
    def test_new_identity_message_roundtrip_and_validation(self):
        frame = encode_new_identity("C2627-Γ1", "Board2", TOKEN)
        a, b = socket.socketpair()
        try:
            a.sendall(frame)
            message = receive_message(b)
        finally:
            a.close()
            b.close()
        self.assertEqual(message.kind, MESSAGE_NEW_IDENTITY)
        self.assertEqual(decode_new_identity(message.payload),
                         {"room": "C2627-Γ1", "name": "Board2", "token": TOKEN})
        for room, name, token in (("C2627-Γ1", "", TOKEN), ("C2627-Γ1", "B", "short"),
                                  ("", "B", TOKEN)):
            with self.assertRaises(ValueError):
                encode_new_identity(room, name, token)

    def test_pump_frames_calls_new_identity(self):
        from client.main import pump_frames
        from shared.audio import BLOCK_BYTES
        from shared.jitter import DelayTracker, JitterBuffer
        a, b = socket.socketpair()
        received = []
        try:
            a.sendall(encode_new_identity("C2627-Γ1", "Board2", TOKEN))
            a.close()
            with self.assertRaises(EOFError):
                pump_frames(b, JitterBuffer(12, BLOCK_BYTES, prefill_blocks=6), DelayTracker(),
                            report=None, new_identity=received.append)
        finally:
            b.close()
        self.assertEqual(received, [{"room": "C2627-Γ1", "name": "Board2", "token": TOKEN}])


class CloneSponsorTests(SponsorFixture, unittest.TestCase):
    def test_clone_approved_automatically_and_origin_recorded(self):
        client_id, result = self.sponsored(name="PC05")
        self.assertEqual((result["room"], result["name"]), ("C2627-Εργ", "PC05"))
        entry = self.registry.approved_entry(client_id)
        self.assertEqual((entry["room"], entry["name"], entry["origin"], entry["hostname"]),
                         ("C2627-Εργ", "PC05", self.origin_id, "DESKTOP-Q81LM"))
        self.assertEqual([e["client_id"] for e in self.registry.derived(self.origin_id)],
                         [client_id])
        [view] = self.model.requests()
        self.assertTrue(view.auto)
        self.assertEqual(view.reason(), "Κλώνος του C2627-Εργ · Πρότυπο · "
                                         "όνομα Windows <b>DESKTOP-Q81LM</b>")
        [room] = self.model.rooms()
        [clone] = [c for c in room.computers if c.client_id == client_id]
        self.assertEqual(clone.clone_text, "κλώνος · DESKTOP-Q81LM")

    def test_revoked_origin_cannot_sponsor(self):
        self.model.revoke(self.origin_id)
        with self.assertRaises(EnrollmentError):
            self.sponsored()
        self.assertEqual(self.model.requests(), [])

    def test_forged_sponsor_signature_rejected(self):
        other = str(uuid.uuid4())
        _cert, okey, opass = create_device_identity(self.root / "other", other)
        with self.assertRaises(EnrollmentError):
            self.sponsored(key=okey, password=opass)
        self.assertEqual(self.model.requests(), [])

    def test_revoke_origin_keeps_clone(self):
        # Απόφαση χρήστη 2/12/2026: η ανάκληση αφορά μόνο αυτόν τον υπολογιστή.
        client_id, _result = self.sponsored()
        self.model.revoke(self.origin_id)
        self.assertIsNotNone(self.registry.approved_entry(client_id))


class ResetTests(SponsorFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.broadcaster.send_new_identity = lambda *args: self.sent.append(args) or True
        self.sent = []

    def test_reset_needs_token_from_this_manager_once(self):
        with self.assertRaises(EnrollmentError):
            self.sponsored(SPONSOR_RESET, token=TOKEN)
        self.assertTrue(self.model.new_identity(self.origin_id, "192.168.1.47",
                                                "C2627-Γ1", "Board2"))
        [(cid, ip, room, name, token)] = self.sent
        self.assertEqual((cid, ip, room, name), (self.origin_id, "192.168.1.47",
                                                 "C2627-Γ1", "Board2"))
        client_id, _result = self.sponsored(SPONSOR_RESET, token=token,
                                            room="C2627-Γ1", name="Board2")
        [view] = self.model.requests()
        self.assertEqual((view.title, view.reason()),
                         ("C2627-Γ1 · Board2", "Νέα ταυτότητα του C2627-Εργ · Πρότυπο · "
                                               "όνομα Windows <b>DESKTOP-Q81LM</b>"))
        self.assertEqual(self.registry.approved_entry(client_id)["origin"], self.origin_id)
        # Το token δεν ξαναχρησιμοποιείται μετά την έγκριση.
        with self.assertRaises(EnrollmentError):
            self.sponsored(SPONSOR_RESET, token=token)

    def test_new_identity_only_for_approved(self):
        with self.assertRaises(ValueError):
            self.model.new_identity(str(uuid.uuid4()), "10.0.0.1", "C2627-Γ1", "B")


class BroadcasterTests(unittest.TestCase):
    def make_session(self, broadcaster, client_id, ip):
        # Πραγματικό TCP (το socketpair δεν δέχεται TCP_NODELAY)· η IP του Client δηλώνεται.
        with socket.create_server(("127.0.0.1", 0)) as server:
            client = socket.create_connection(server.getsockname())
            director, _address = server.accept()
        self.addCleanup(client.close)
        broadcaster.add_client(director, client_id, "C2627-Γ1", (ip, 50000), name="Board1")
        return client

    def read_kinds(self, connection, wanted, timeout=3.0):
        connection.settimeout(timeout)
        kinds = []
        while wanted not in kinds:
            kinds.append(receive_message(connection).kind)
        return kinds

    def test_command_goes_only_to_that_ip(self):
        broadcaster = AudioBroadcaster()
        self.addCleanup(broadcaster.close)
        client_id = str(uuid.uuid4())
        first = self.make_session(broadcaster, client_id, "192.168.1.21")
        self.assertFalse(broadcaster.send_new_identity(client_id, "192.168.1.47", "C2627-Γ1",
                                                       "Board2", TOKEN))
        # Η 192.168.1.47 «κλέβει» τη σύνδεση: τότε παίρνει την εντολή.
        second = self.make_session(broadcaster, client_id, "192.168.1.47")
        self.assertIn(MESSAGE_NEW_IDENTITY, self.read_kinds(second, MESSAGE_NEW_IDENTITY))
        first.settimeout(0.3)
        kinds = []
        try:
            while True:
                kinds.append(receive_message(first).kind)
        except (OSError, EOFError, ValueError):
            pass
        self.assertNotIn(MESSAGE_NEW_IDENTITY, kinds)
        self.assertEqual(broadcaster.duplicate_identities(), [])

    def test_command_sent_now_when_ip_connected(self):
        broadcaster = AudioBroadcaster()
        self.addCleanup(broadcaster.close)
        client_id = str(uuid.uuid4())
        connection = self.make_session(broadcaster, client_id, "192.168.1.47")
        self.assertTrue(broadcaster.send_new_identity(client_id, "192.168.1.47", "C2627-Γ1",
                                                      "Board2", TOKEN))
        self.assertIn(MESSAGE_NEW_IDENTITY, self.read_kinds(connection, MESSAGE_NEW_IDENTITY))


class ClientStatusTests(unittest.TestCase):
    def test_old_identity_reads_key_before_archive(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            client_id = str(uuid.uuid4())
            (folder / "client.json").write_text(
                f'{{"client_id": "{client_id}", "room": "C2627-Εργ"}}', encoding="utf-8")
            create_device_identity(folder / "credentials", client_id)
            info = old_identity(folder / "client.json", folder / "credentials",
                                folder / "hints.json", SPONSOR_CLONE)
            self.assertEqual((info["origin"], info["room"], info["kind"]),
                             (client_id, "C2627-Εργ", SPONSOR_CLONE))
            self.assertTrue(info["key"].startswith(b"-----BEGIN"))
            self.assertIsNone(old_identity(folder / "missing.json", folder / "credentials",
                                           folder / "hints.json", SPONSOR_CLONE))


class GuiTests(SponsorFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        from director.qt_gui import create_application
        create_application()
        self.dialogs = []

    def page(self, answer=True, kind="rooms"):
        """Σελίδα «Αίθουσες» (υπολογιστές) ή, με kind="security", «Ασφάλεια» (αιτήσεις)."""
        from director.qt_security import RoomsPage, SecurityPage

        def hook(dialog):
            self.dialogs.append(dialog)
            return answer(dialog) if callable(answer) else answer
        cls = SecurityPage if kind == "security" else RoomsPage
        page = cls(self.model, clock=self.clock, dialog_hook=hook)
        self.addCleanup(page.deleteLater)
        page.refresh()
        return page

    def test_clone_card_and_clone_note(self):
        client_id, _result = self.sponsored(name="PC05")
        [row] = self.page(kind="security").request_rows.values()
        self.assertEqual(row.tag.text(), TAG_AUTO)
        self.assertIn("Κλώνος του C2627-Εργ · Πρότυπο", row.reason.text())
        page = self.page()
        computer = page.computer_rows[client_id]
        self.assertFalse(computer.clone.isHidden())
        self.assertEqual(computer.clone.full_text, "κλώνος · DESKTOP-Q81LM")
        self.assertTrue(page.computer_rows[self.origin_id].clone.isHidden())

    def test_identity_menu_only_on_duplicate(self):
        page = self.page()
        row = page.computer_rows[self.origin_id]
        self.assertEqual(row.identity_actions, {})
        self.broadcaster.duplicate_identities = lambda: [
            (self.origin_id, "C2627-Εργ", ("192.168.1.21", "192.168.1.47"))]
        page.refresh()
        self.assertEqual([a.text() for a in row.identity_actions.values()],
                         [new_identity_action("192.168.1.21"),
                          new_identity_action("192.168.1.47")])
        # Όπως στο mockup: Αλλαγή αίθουσας, Μετονομασία | Νέα ταυτότητα ×2 | Ανάκληση.
        texts = [a.text() or "|" for a in row.menu_button.menu().actions()]
        self.assertEqual(texts, ["Αλλαγή αίθουσας…", "Μετονομασία…", "|",
                                 new_identity_action("192.168.1.21"),
                                 new_identity_action("192.168.1.47"), "|", "Ανάκληση…"])
        sent = []
        self.broadcaster.send_new_identity = lambda *args: sent.append(args) or True

        def edit(dialog):
            dialog.name.setText("Board2")
            dialog._accept()
            return dialog.result() == dialog.DialogCode.Accepted
        page.dialog_hook = lambda dialog: (self.dialogs.append(dialog), edit(dialog))[1]
        row.identity_actions["192.168.1.47"].trigger()
        [(cid, ip, room, name, _token)] = sent
        self.assertEqual((cid, ip, room, name),
                         (self.origin_id, "192.168.1.47", "C2627-Εργ", "Board2"))
        self.assertIn("192.168.1.21", " ".join(
            w.text() for w in self.dialogs[-1].findChildren(type(row.state))))
        # Με όνομα Windows (mockup aithouses/v2): «IP · όνομα» στο ⋮, στο tooltip, στον διάλογο.
        hosts = {"192.168.1.21": "LAB-PC05", "192.168.1.47": "LAB-PC07"}
        self.broadcaster.host_for = lambda cid, ip: hosts[ip]
        page.refresh()
        self.assertEqual([a.text() for a in row.identity_actions.values()],
                         ["Νέα ταυτότητα στο 192.168.1.21 · LAB-PC05…",
                          "Νέα ταυτότητα στο 192.168.1.47 · LAB-PC07…"])
        self.assertIn("<b>192.168.1.21</b> · <b>LAB-PC05</b>", row.state.toolTip())
        page.dialog_hook = lambda dialog: (self.dialogs.append(dialog), False)[1]
        row.identity_actions["192.168.1.47"].trigger()
        texts = " ".join(w.text() for w in self.dialogs[-1].findChildren(type(row.state)))
        self.assertIn("192.168.1.47 · <b>LAB-PC07</b>", texts)
        self.assertIn("(192.168.1.21 · LAB-PC05) συνεχίζει", texts)
        self.assertEqual(self.dialogs[-1].windowTitle(),
                         "Νέα ταυτότητα στο 192.168.1.47 · LAB-PC07")
        self.broadcaster.duplicate_identities = lambda: []
        page.refresh()
        self.assertEqual(row.identity_actions, {})
        self.assertEqual([a.text() or "|" for a in row.menu_button.menu().actions()],
                         ["Αλλαγή αίθουσας…", "Μετονομασία…", "|", "Ανάκληση…"])

    def test_revoke_only_this_computer(self):
        client_id, _result = self.sponsored()
        page = self.page(answer=True)
        page.revoke(self.origin_id)
        self.assertFalse(hasattr(self.dialogs[-1], "also"))
        self.assertIsNone(self.registry.approved_entry(self.origin_id))
        self.assertIsNotNone(self.registry.approved_entry(client_id))


class RegistryOriginTests(SponsorFixture, unittest.TestCase):
    def test_invalid_origin_rejected(self):
        client_id = str(uuid.uuid4())
        cert, _key, _pw = create_device_identity(self.root / "x", client_id)
        with self.assertRaises((RegistryError, ValueError)):
            self.registry.approve(client_id, "C2627-Γ1", cert.read_bytes(), name="X",
                                  origin=client_id)


if __name__ == "__main__":
    unittest.main()


def _plain_text(text: str) -> str:
    return text.replace("<b>", "").replace("</b>", "")


class CloneNamingTests(unittest.TestCase):
    """5C3 (mockup c3-clone-name): κλώνος περιμένει όνομα στο παράθυρο, αυτόματα στη λήξη."""

    def naming_status(self, deadline: float = 1000.0) -> st.ClientStatus:
        status = st.ClientStatus(clock=lambda: 700.0, client_id=str(uuid.uuid4()))
        status.update(naming={"origin_room": "C2627-Γ1", "origin_name": "Board1",
                              "room": "C2627-Γ1", "name": "PC-ΓΡΑΦΕΙΟ", "deadline": deadline})
        status.set_state(st.NAMING)
        return status

    def test_texts_mode_and_rows(self):
        snap = self.naming_status().snapshot()
        self.assertEqual(st.status_label(snap), "Αναμονή ονόματος")
        self.assertEqual(st.tone(snap), "wait")
        self.assertEqual(st.change_mode(snap), st.MODE_NAME)
        self.assertEqual(st.title(snap), st.NEW_COMPUTER)
        self.assertEqual(_plain_text(st.window_bars(snap)[1]),
                         "Αυτός ο υπολογιστής είναι αντίγραφο του C2627-Γ1 · Board1 και χρειάζεται "
                         "δικό του όνομα. Ο Manager τον εγκρίνει αυτόματα.")
        rows = {row["label"]: row for row in st.info_rows(snap, now=700.0)}
        self.assertNotIn("Κλίμακα", rows)
        self.assertEqual(rows["Υπολογιστής"]["action"], "")
        self.assertEqual(st.naming_countdown(1000.0, now=728.0),
                         "Αποστέλλεται αυτόματα σε <b>4:32</b> με αυτά τα στοιχεία")
        self.assertIn("<b>0:00</b>", st.naming_countdown(10.0, now=20.0))
        self.assertEqual(st.CLONE_NAME_SECONDS, 300)

    def test_window_opens_on_info_with_fields_and_sends(self):
        from PySide6.QtWidgets import QApplication
        from client.qt_client import ClientTray, setup_application
        setup_application()
        status = self.naming_status(deadline=time.time() + 300)
        sent = []
        tray = ClientTray(status, st.History(Path(tempfile.mkdtemp()) / "h.jsonl"),
                          tray_available=True, on_change=lambda r, n: sent.append((r, n)))
        QApplication.processEvents()
        window = tray.window
        self.assertTrue(window.isVisible())
        self.assertEqual(window.current_tab, "Πληροφορίες")
        dump = window.dump()
        self.assertEqual((dump["naming"]["room"], dump["naming"]["name"]),
                         ("C2627-Γ1", "PC-ΓΡΑΦΕΙΟ"))
        self.assertRegex(dump["naming"]["countdown"],
                         r"^Αποστέλλεται αυτόματα σε [45]:\d\d με αυτά τα στοιχεία$")
        self.assertIsNone(dump["enroll"])
        card = window.naming_card
        card.name.setText("PC-07")
        status.update(detail="x")                       # νέο render: δεν σβήνει ό,τι γράφτηκε
        QApplication.processEvents()
        self.assertEqual(card.name.text(), "PC-07")
        card.name.setText("")
        card.send.click()
        self.assertFalse(card.error.isHidden())
        self.assertEqual(sent, [])
        card.name.setText("PC-07")
        card.send.click()
        self.assertEqual(sent, [("C2627-Γ1", "PC-07")])
        self.assertFalse(card.send.isEnabled())
        status.update(naming=None)
        status.set_state(st.CONNECTING)
        QApplication.processEvents()
        self.assertTrue(card.isHidden())
        self.assertFalse(card.timer.isActive())
        tray.tray.hide()
        window.hide_on_close = False
        window.close()
