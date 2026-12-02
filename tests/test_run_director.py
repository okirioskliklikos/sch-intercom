"""tools/run_director: εύρεση πιστοποιητικού/κλειδιού TLS από το περιεχόμενο, παράμετροι."""
from pathlib import Path
import tempfile
import unittest

from tools import run_director as rd
from tools.build_client_live_test import make_certificate

ROOT = Path(rd.ROOT)


class RunDirectorTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.tls = Path(self.folder.name) / "tls"
        self.tls.mkdir()
        both = Path(self.folder.name) / "both.pem"
        make_certificate(both, "director", with_key=True)
        text = both.read_text()
        cut = text.index("-----BEGIN PRIVATE KEY-----")
        (self.tls / "my-cert.crt").write_text(text[:cut])
        (self.tls / "secret.key").write_text(text[cut:])
        (self.tls / "secret.key.pass").write_bytes(b"\x01\x02 not pem")

    def tearDown(self):
        self.folder.cleanup()

    def test_finds_by_content_not_name(self):
        cert, key = rd.find_tls(self.tls)
        self.assertEqual((cert.name, key.name), ("my-cert.crt", "secret.key"))

    def test_encrypted_key_counts_as_key(self):
        self.assertEqual(rd.classify(self.tls / "secret.key"), "key")
        enc = self.tls / "enc"
        enc.write_text("-----BEGIN ENCRYPTED PRIVATE KEY-----\nAAA\n-----END ENCRYPTED PRIVATE KEY-----\n")
        self.assertEqual(rd.classify(enc), "key")

    def test_missing_or_duplicate_stops(self):
        with self.assertRaisesRegex(rd.SetupError, "Δεν υπάρχει"):
            rd.find_tls(self.tls / "nope")
        (self.tls / "copy.pem").write_text((self.tls / "my-cert.crt").read_text())
        with self.assertRaisesRegex(rd.SetupError, "2 αρχεία"):
            rd.find_tls(self.tls)
        (self.tls / "copy.pem").unlink()
        (self.tls / "secret.key").unlink()
        with self.assertRaisesRegex(rd.SetupError, "ιδιωτικό κλειδί"):
            rd.find_tls(self.tls)

    def test_args(self):
        args = rd.director_args(["--device", "3"], self.tls)
        self.assertEqual(args[:3], ["--gui", "--device", "3"])
        self.assertEqual(args[3::2], ["--tls-cert", "--tls-key"])
        given = rd.director_args(["--tls-cert", "a", "--tls-key", "b", "--gui"], self.tls / "nope")
        self.assertEqual(given, ["--gui", "--tls-cert", "a", "--tls-key", "b"])

    def test_wrappers(self):
        cmd = (ROOT / "run-director.cmd").read_bytes()
        cmd.decode("ascii")
        self.assertIn(b"\r\n", cmd)
        self.assertIn(b"tools\\run_director.py %*", cmd)
        self.assertIn(b".venv\\Scripts\\python.exe", cmd)
        sh = (ROOT / "run-director.sh").read_text()
        self.assertIn('tools/run_director.py "$@"', sh)
        self.assertIn(".venv/bin/python", sh)


if __name__ == "__main__":
    unittest.main()
