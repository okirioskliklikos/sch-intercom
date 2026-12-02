"""Εγγραφή με κωδικό εγκατάστασης (πρωτόκολλο v3) και μεταδεδομένα του Manager."""
import socket
import tempfile
import ssl
from pathlib import Path
import unittest
import uuid

from director.main import RegistryTrust
from director.broadcast import AudioBroadcaster
from shared import install_code as ic
from shared.audio import (ControlMessage, MESSAGE_CLIENT_SETTINGS,
                          decode_client_settings, encode_client_settings,
                          receive_message)
from shared.client_hints import load_hints, save_hints
from shared.client_registry import SignedClientRegistry
from shared.device_identity import create_device_identity
from shared.enrollment import (BusyError, EnrollmentError, EnrollmentServer, SPONSOR_CLONE,
                               VIA_CODE, WrongCodeError, WrongCodeLimiter, _unsigned_request,
                               check_install_code, enroll_sponsored, enroll_with_code,
                               make_request, make_sponsor)
from tests.tls_support import LocalTLSFixture

CODE = "K7QF-M2XP-9ARD"


class EnrollmentProtocolTests(LocalTLSFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        root = Path(self._tls_temp.name)
        self.root = root
        self.manager_cert = root / "director.crt"
        self.manager_key = root / "director.key"
        self.registry = SignedClientRegistry(root / "registry.json",
                                             self.manager_cert, self.manager_key)
        self.trust = RegistryTrust(self.registry, self.manager_cert, self.manager_key)
        self.codes = ic.InstallCodeStore(root / "install-code.json", iterations=10_000)
        self.codes.regenerate(CODE)
        self.messages, self.approved = [], []
        self.now = [1000.0]
        self.server = EnrollmentServer(
            self.manager_cert, self.manager_key, self.trust, self.codes, host="127.0.0.1",
            port=0, log=self.messages.append, on_approved=self.approved.append,
            limiter=WrongCodeLimiter(limit=3, clock=lambda: self.now[0]))
        self.server.start()
        self.addCleanup(self.server.stop)
        self.client_id = str(uuid.uuid4())
        self.cert, self.key, self.password = create_device_identity(
            root / "client", self.client_id)
        self.request = self._request()

    def _request(self, room="C2627-Γ1", name="Board1", client=None):
        cert, key, password, cid = client or (self.cert, self.key, self.password,
                                              self.client_id)
        return make_request(cid, room, name, cert.read_bytes(), key.read_bytes(), password,
                            hostname="DESKTOP-7F3K2")

    def _enroll(self, code=CODE, request=None):
        return enroll_with_code("127.0.0.1", self.server.port, code, request or self.request)

    def test_check_with_correct_code_returns_manager_certificate(self):
        result = check_install_code("127.0.0.1", self.server.port, "k7qf m2xp 9ard")
        expected = ssl.PEM_cert_to_DER_cert(self.manager_cert.read_text())
        self.assertEqual(ssl.PEM_cert_to_DER_cert(result["cert_pem"]), expected)
        self.assertEqual(result["fingerprint"], ic.fingerprint(expected).hex())
        self.assertIsNone(self.registry.approved_entry(self.client_id))
        self.assertEqual(self.codes.info()["uses"], 0)  # ο έλεγχος δεν είναι χρήση

    def test_wrong_code_is_detected_by_client_before_it_proves_anything(self):
        with self.assertRaises(WrongCodeError):
            check_install_code("127.0.0.1", self.server.port, "K7QF-M2XP-9ARB")
        with self.assertRaises(WrongCodeError):
            self._enroll("AAAA-BBBB-CCCC")
        self.assertIsNone(self.registry.approved_entry(self.client_id))

    def test_correct_code_approves_immediately_with_hostname_and_log(self):
        result = self._enroll()
        self.assertEqual((result["room"], result["name"]), ("C2627-Γ1", "Board1"))
        entry = self.registry.approved_entry(self.client_id)
        self.assertEqual((entry["room"], entry["name"], entry["hostname"]),
                         ("C2627-Γ1", "Board1", "DESKTOP-7F3K2"))
        [record] = self.approved
        self.assertEqual((record["via"], record["hostname"], record["ip"]),
                         (VIA_CODE, "DESKTOP-7F3K2", "127.0.0.1"))
        info = self.codes.info()
        self.assertEqual((info["uses"], info["last_use"]["name"]), (1, "Board1"))

    def test_already_approved_client_is_rejected(self):
        self._enroll()
        with self.assertRaises((EnrollmentError, EOFError, OSError)):
            self._enroll(request=self._request(name="Other"))
        self.assertEqual(self.registry.approved_entry(self.client_id)["name"], "Board1")

    def test_regenerated_code_stops_old_one_immediately(self):
        self.codes.regenerate("ZZZZ-YYYY-XXXX")
        with self.assertRaises(WrongCodeError):
            self._enroll()
        self._enroll("ZZZZ-YYYY-XXXX")
        self.assertIsNotNone(self.registry.approved_entry(self.client_id))

    def test_wrong_client_proof_counts_and_blocks_for_a_minute(self):
        """Επιτιθέμενος που στέλνει τυχαίες αποδείξεις (δεν ξέρει τον κωδικό)."""
        from shared.enrollment import NETWORK_TIMEOUT, read_message, send_message
        from shared.transport_security import connect_tls
        from shared.enrollment import _unverified_context

        def attack():
            raw = socket.create_connection(("127.0.0.1", self.server.port), NETWORK_TIMEOUT)
            with raw, connect_tls(raw, _unverified_context()) as conn:
                send_message(conn, {"type": "hello", "version": 3,
                                    "client_nonce": ic.b64(bytes(32))})
                reply = read_message(conn)
                if reply["type"] == "rejected":
                    return reply["reason"]
                send_message(conn, {"type": "check", "proof": ic.b64(bytes(32))})
                return read_message(conn)["reason"]

        self.assertEqual([attack() for _ in range(3)], ["code"] * 3)
        self.assertEqual(attack(), "busy")
        with self.assertRaises(BusyError):
            self._enroll()
        self.now[0] += 61
        self._enroll()

    def test_signed_request_cannot_change_room_name_or_hostname(self):
        self.assertEqual(_unsigned_request(self.request)["client_id"], self.client_id)
        for field, value in (("room", "C2627-Γ2"), ("name", "Attacker"),
                             ("hostname", "OTHER")):
            altered = dict(self.request)
            altered[field] = value
            with self.subTest(field=field), self.assertRaises(EnrollmentError):
                _unsigned_request(altered)

    def test_enroll_proof_is_bound_to_request(self):
        """Η απόδειξη ενός αιτήματος δεν περνά με άλλο αίτημα στην ίδια σύνδεση."""
        from shared.enrollment import _CodeSession, request_digest
        session = _CodeSession("127.0.0.1", self.server.port, CODE, "school-intercom-director")
        other = self._request(name="Swapped")
        proof = ic.enroll_proof(*session.args, request_digest(other))
        with self.assertRaises(WrongCodeError):
            session.finish({"type": "enroll", "request": self.request, "proof": ic.b64(proof)},
                           "approved")
        self.assertIsNone(self.registry.approved_entry(self.client_id))

    def test_sponsored_clone_is_auto_approved_with_origin(self):
        self._enroll()
        clone_id = str(uuid.uuid4())
        cert, key, password = create_device_identity(self.root / "clone", clone_id)
        request = make_sponsor(self._request("C2627-Γ1", "PC05", (cert, key, password, clone_id)),
                               SPONSOR_CLONE, self.client_id, "", self.key.read_bytes(),
                               self.password)
        enroll_sponsored("127.0.0.1", self.server.port, self.manager_cert, request)
        entry = self.registry.approved_entry(clone_id)
        self.assertEqual((entry["origin"], entry["hostname"]), (self.client_id, "DESKTOP-7F3K2"))
        self.assertEqual([r["via"] for r in self.approved], [VIA_CODE, SPONSOR_CLONE])
        self.assertEqual(self.approved[1]["origin_name"], "Board1")

    def test_sponsor_from_revoked_identity_is_rejected(self):
        self._enroll()
        self.registry.revoke(self.client_id)
        clone_id = str(uuid.uuid4())
        cert, key, password = create_device_identity(self.root / "clone", clone_id)
        request = make_sponsor(self._request("C2627-Γ1", "PC05", (cert, key, password, clone_id)),
                               SPONSOR_CLONE, self.client_id, "", self.key.read_bytes(),
                               self.password)
        with self.assertRaises(EnrollmentError):
            enroll_sponsored("127.0.0.1", self.server.port, self.manager_cert, request)
        self.assertIsNone(self.registry.approved_entry(clone_id))

    def test_closed_port_refuses(self):
        self.server.stop()
        with self.assertRaises(OSError):
            check_install_code("127.0.0.1", self.server.port, CODE)


class ClientSettingsTests(unittest.TestCase):
    def test_broadcaster_sends_initial_and_live_manager_settings(self):
        broadcaster = AudioBroadcaster()
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        client = socket.create_connection(listener.getsockname(), timeout=2)
        accepted, _ = listener.accept()
        client.settimeout(3)
        try:
            client_id = str(uuid.uuid4())
            self.assertTrue(broadcaster.add_client(
                accepted, client_id, "Α1", name="PC"))
            first = receive_message(client)
            self.assertEqual(decode_client_settings(first.payload),
                             {"room": "Α1", "name": "PC"})
            broadcaster.update_client_info(client_id, "Α2", "Board")
            second = receive_message(client)
            self.assertEqual(decode_client_settings(second.payload),
                             {"room": "Α2", "name": "Board"})
            self.assertEqual(broadcaster.clients_snapshot(), [(client_id, "Α2")])
        finally:
            broadcaster.close()
            client.close()
            listener.close()

    def test_settings_control_wire_format(self):
        a, b = socket.socketpair()
        try:
            a.sendall(encode_client_settings("C2627-Γ3", "Board 2"))
            parsed = receive_message(b)
            self.assertIsInstance(parsed, ControlMessage)
            self.assertEqual(parsed.kind, MESSAGE_CLIENT_SETTINGS)
            self.assertEqual(decode_client_settings(parsed.payload),
                             {"room": "C2627-Γ3", "name": "Board 2"})
        finally:
            a.close()
            b.close()

    def test_last_used_hints_never_change_client_key(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "hints.json"
            save_hints(path, "C2627-Γ1", "PC")
            save_hints(path, "C2627-Γ2", "Board")
            self.assertEqual(load_hints(path),
                             {"room": "C2627-Γ2", "name": "Board"})

    def test_metadata_change_keeps_cert_key_and_identity(self):
        from cryptography import x509
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            client_id = str(uuid.uuid4())
            cert, key, password = create_device_identity(root / "client", client_id)
            before = cert.read_bytes()
            # The Manager-owned room/name is independent of this certificate.
            save_hints(root / "hints.json", "C2627-Γ3", "Board")
            self.assertEqual(cert.read_bytes(), before)
            self.assertEqual(x509.load_pem_x509_certificate(before).subject.rfc4514_string(),
                             "CN=" + client_id)


if __name__ == "__main__":
    unittest.main()
