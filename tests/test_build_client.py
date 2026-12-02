"""build-client: σύνταξη, έλεγχος πιστοποιητικού, ISCC με ενσωματωμένο πιστοποιητικό, .iss."""
from pathlib import Path
import tempfile
import unittest

from tools import build_client as bc
from tools import build_release
from tools.build_client_live_test import make_certificate

ROOT = Path(bc.ROOT)


class BuildClientTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.base = Path(self.folder.name)
        self.cert = self.base / "manager-ca.pem"
        make_certificate(self.cert, "test")

    def tearDown(self):
        self.folder.cleanup()

    def run_main(self, *argv):
        calls = []
        code = bc.main(list(argv), build=lambda args: calls.append(args) or 0)
        return code, calls

    def test_two_arguments_call_build_check_with_cert(self):
        code, calls = self.run_main(str(self.cert), "1.0.1")
        self.assertEqual(code, 0)
        self.assertEqual(calls, [["--version", "1.0.1", "--manager-cert", str(self.cert.resolve())]])

    def test_wrong_usage_is_rejected_before_build(self):
        bad_cert = self.base / "bad.pem"
        bad_cert.write_text("hello")
        with_key = self.base / "with-key.pem"
        make_certificate(with_key, "k", with_key=True)
        double = self.base / "double.pem"
        double.write_bytes(self.cert.read_bytes() * 2)
        for argv in ([], [str(self.cert), "1.0.1", "x"], [str(self.cert), "1.0"],
                     ["1.0.1", str(self.cert)], [str(self.base / "missing.pem"), "1.0.1"],
                     [str(bad_cert), "1.0.1"], [str(with_key), "1.0.1"], [str(double), "1.0.1"]):
            with self.subTest(argv=argv):
                code, calls = self.run_main(*argv)
                self.assertEqual(code, 2)
                self.assertEqual(calls, [])

    def test_without_version_builds_next_and_remembers_it(self):
        state = self.base / ".build-client-version"
        dist = self.base / "dist"
        dist.mkdir()
        calls = []
        build = lambda args: calls.append(args) or 0
        # Πρώτη φορά, χωρίς αρχείο και χωρίς setup.exe: από την APP_VERSION.
        self.assertEqual(bc.main([str(self.cert)], build=build, state_file=state, dist=dist), 0)
        self.assertEqual(calls[-1][1], bc.next_version(None))
        self.assertEqual(state.read_text().strip(), calls[-1][1])
        # Μετά: η επόμενη από την αποθηκευμένη.
        state.write_text("1.0.7\n")
        bc.main([str(self.cert)], build=build, state_file=state, dist=dist)
        self.assertEqual(calls[-1][1], "1.0.8")
        self.assertEqual(state.read_text().strip(), "1.0.8")
        # Ρητή μικρότερη: φτιάχνεται, αλλά η μέτρηση δεν γυρίζει πίσω.
        bc.main([str(self.cert), "1.0.2"], build=build, state_file=state, dist=dist)
        self.assertEqual(calls[-1][1], "1.0.2")
        self.assertEqual(state.read_text().strip(), "1.0.8")
        # Αποτυχημένο build: δεν αποθηκεύεται.
        bc.main([str(self.cert), "2.0.0"], build=lambda args: 1, state_file=state, dist=dist)
        self.assertEqual(state.read_text().strip(), "1.0.8")

    def test_first_time_uses_largest_setup_in_dist(self):
        dist = self.base / "dist"
        dist.mkdir()
        for name in ("sch-intercom-client-1.0.3-setup.exe", "sch-intercom-client-1.0.10-setup.exe",
                     "sch-intercom-client-1.0.3.sicu", "other.exe"):
            (dist / name).write_bytes(b"")
        self.assertEqual(bc.last_version(self.base / "none", dist), "1.0.10")
        self.assertEqual(bc.next_version("1.0.10"), "1.0.11")

    def test_no_remember_env(self):
        import os
        from unittest import mock
        state = self.base / "state"
        with mock.patch.dict(os.environ, {bc.NO_REMEMBER_ENV: "1"}):
            bc.main([str(self.cert), "3.0.0"], build=lambda args: 0, state_file=state,
                    dist=self.base)
        self.assertFalse(state.exists())

    def test_state_file_is_gitignored(self):
        self.assertIn(".build-client-version", (ROOT / ".gitignore").read_text().splitlines())

    def test_stamp_version_in_package_copy(self):
        target = self.base / "version.py"
        original = (ROOT / "shared" / "version.py").read_text(encoding="utf-8")
        target.write_text(original, encoding="utf-8")
        build_release.stamp_version(target, "1.2.3")
        text = target.read_text(encoding="utf-8")
        self.assertIn('APP_VERSION = "1.2.3"', text)
        self.assertEqual(text.count("APP_VERSION = "), 1)
        self.assertEqual((ROOT / "shared" / "version.py").read_text(encoding="utf-8"), original)

    def test_private_key_message(self):
        with_key = self.base / "with-key.pem"
        make_certificate(with_key, "k", with_key=True)
        with self.assertRaisesRegex(bc.CertificateError, "ΙΔΙΩΤΙΚΟ ΚΛΕΙΔΙ"):
            bc.check_manager_cert(with_key)

    def test_fingerprint_matches_manager_format(self):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes
        expected = x509.load_pem_x509_certificate(self.cert.read_bytes()).fingerprint(
            hashes.SHA256()).hex(":").upper()
        fingerprint = bc.check_manager_cert(self.cert)
        self.assertEqual(fingerprint, expected)
        lines = bc.fingerprint_text(fingerprint).splitlines()
        self.assertEqual([len(line.split(":")) for line in lines], [16, 16])

    def test_iscc_command_embeds_cert_only_when_given(self):
        tree = self.base / "tree"
        plain = build_release.iscc_command(Path("ISCC.exe"), tree, "1.0.1", self.base)
        self.assertFalse(any(arg.startswith("/DManagerCert=") for arg in plain))
        embedded = build_release.iscc_command(Path("ISCC.exe"), tree, "1.0.1", self.base, self.cert)
        self.assertIn(f"/DManagerCert={self.cert.resolve()}", embedded)
        self.assertEqual(embedded[-1], str(build_release.ISS))

    def test_build_check_rejects_cert_step_and_skips_without(self):
        from tools import client_build_check as cbc
        self.assertEqual(cbc.TOTAL, 9)

        class Args:
            manager_cert = None
        check = cbc.Check.__new__(cbc.Check)
        check.args = Args()
        self.assertEqual(check.s00_cert()[0], "SKIP")
        Args.manager_cert = self.cert
        self.assertIs(check.s00_cert()[0], True)

    def test_wrappers(self):
        cmd = (ROOT / "build-client.cmd").read_bytes()
        cmd.decode("ascii")                                   # cmd.exe: μόνο ASCII
        self.assertIn(b"\r\n", cmd)
        self.assertIn(b"tools\\build_client.ps1", cmd)
        self.assertIn(b"%*", cmd)
        for name in ("build_client.ps1", "build_client_live_test.ps1"):
            data = (ROOT / "tools" / name).read_bytes()
            self.assertTrue(data.startswith(b"\xef\xbb\xbf"), name)

    def test_iss_embedded_cert_and_required_fields(self):
        iss = build_release.ISS.read_text(encoding="utf-8-sig")
        self.assertIn('#ifdef ManagerCert', iss)
        self.assertIn('Source: "{#ManagerCert}"; DestName: "manager-ca.pem"; Flags: dontcopy', iss)
        self.assertIn("ExtractTemporaryFile('manager-ca.pem')", iss)
        self.assertIn("Log('ManagerCert=' + CertSource", iss)
        # Σειρά: /MANAGERCERT=, ενσωματωμένο, δίπλα στο setup.exe.
        body = iss[iss.index("function ManagerCert: String;"):]
        body = body[:body.index("end;")]
        self.assertLess(body.index("MANAGERCERT"), body.index("EmbeddedCert"))
        self.assertLess(body.index("EmbeddedCert"), body.index("{src}"))
        self.assertIn("MarkRequired(0);", iss)
        self.assertIn("MarkRequired(1);", iss)
        self.assertNotIn("MarkRequired(2)", iss)
        self.assertIn("Star.Font.Color := clRed;", iss)
        self.assertIn("SetHint(InfoPage.Edits[2], 'Προαιρετικό: κενό για αυτόματο εντοπισμό');", iss)


if __name__ == "__main__":
    unittest.main()
