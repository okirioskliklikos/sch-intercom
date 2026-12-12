"""build-release: σύνταξη, αυτόματη έκδοση, κλειδί υπογραφής, ένα αρχείο, εισαγωγή στον Manager."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from shared import package as pkg
from tools import build_client as bc
from tools import build_release

ROOT = Path(bc.ROOT)
PASS = "build-release-test-passphrase"


def fake_build(dist: Path, calls: list, code: int = 0):
    """Αντί για το client_build_check: γράφει setup.exe και .sicu όπως εκείνο."""
    def build(args):
        calls.append(args)
        version = args[args.index("--version") + 1]
        if code == 0:
            (dist / f"sch-intercom-client-{version}-setup.exe").write_bytes(b"MZ-setup-" + version.encode())
            (dist / f"sch-intercom-client-{version}.sicu").write_bytes(b"PK-sicu-" + version.encode())
        return code
    return build


class BuildClientTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.base = Path(self.folder.name)
        self.dist = self.base / "dist"
        self.dist.mkdir()
        self.state = self.base / "state.json"
        self.key = self.base / "release-key.pem"
        key = pkg.generate_key()
        pkg.save_private_key(key, self.key, PASS)
        os.environ["TEST_BC_PASS"] = PASS

    def tearDown(self):
        os.environ.pop("TEST_BC_PASS", None)
        self.folder.cleanup()

    def run_main(self, *argv, code=0, key=True):
        calls = []
        extra = ["--passphrase-env", "TEST_BC_PASS", "--state-file", str(self.state),
                 "--dist", str(self.dist)]
        head = [str(self.key)] if key else []
        with mock.patch.dict(os.environ, {bc.NO_REMEMBER_ENV: ""}):
            result = bc.main([*head, *argv, *extra], build=fake_build(self.dist, calls, code))
        return result, calls

    def test_one_file_with_setup_and_package(self):
        code, calls = self.run_main("1.0.4")
        self.assertEqual(code, 0)
        args = calls[0]
        self.assertEqual(args[args.index("--version") + 1], "1.0.4")
        self.assertEqual(args[args.index("--sign") + 1], str(self.key))
        out = self.dist / "sch-intercom-client-1.0.4.exe"
        self.assertTrue(out.exists())
        self.assertTrue((self.dist / "parts" / "sch-intercom-client-1.0.4-setup.exe").exists())
        self.assertFalse((self.dist / "sch-intercom-client-1.0.4-setup.exe").exists())
        self.assertTrue(out.read_bytes().startswith(b"MZ-setup-1.0.4"))
        extracted = self.base / "x.sicu"
        pkg.extract_bundled_package(out, extracted)
        self.assertEqual(extracted.read_bytes(), b"PK-sicu-1.0.4")
        state = self.state.read_text()
        self.assertNotIn(PASS, state)                             # ο κωδικός δεν αποθηκεύεται
        self.assertNotIn("sign_key", state)                       # ούτε η διαδρομή του κλειδιού
        self.assertIsNone(os.environ.get(bc.PASSPHRASE_ENV))

    def test_without_version_builds_next_and_remembers(self):
        self.assertEqual(self.run_main()[1][0][1], bc.next_version(None))
        self.state.write_text('{"last_version": "1.0.7", "sign_key": "old"}')
        _, calls = self.run_main()
        self.assertEqual(calls[0][1], "1.0.8")
        self.assertEqual(bc.load_state(self.state), {"last_version": "1.0.8"})
        _, calls = self.run_main("1.0.2")                         # παλιότερη: δεν γυρίζει πίσω
        self.assertEqual(bc.load_state(self.state)["last_version"], "1.0.8")
        self.run_main("2.0.0", code=1)                            # αποτυχία: δεν αποθηκεύεται
        self.assertEqual(bc.load_state(self.state)["last_version"], "1.0.8")
        self.assertFalse((self.dist / "sch-intercom-client-2.0.0.exe").exists())

    def test_quoted_key_path(self):
        calls = []
        with mock.patch.dict(os.environ, {bc.NO_REMEMBER_ENV: "1"}):
            code = bc.main([f'"{self.key}"', "1.0.1", "--passphrase-env", "TEST_BC_PASS",
                            "--state-file", str(self.state), "--dist", str(self.dist)],
                           build=fake_build(self.dist, calls))
        self.assertEqual(code, 0)

    def test_wrong_passphrase_stops_before_build(self):
        os.environ["TEST_BC_PASS"] = "wrong-passphrase-123"
        code, calls = self.run_main("1.0.1")
        self.assertEqual((code, calls), (2, []))

    def test_wrong_usage(self):
        cert = self.base / "manager-ca.pem"
        cert.write_text("-----BEGIN CERTIFICATE-----\nAAAA\n-----END CERTIFICATE-----\n")
        cases = [
            [],                                       # χωρίς κλειδί
            ["1.0.1"],                                # μόνο έκδοση
            ["1.0.1", str(self.key)],                 # ανάποδη σειρά
            [str(self.base / "missing.pem")],         # δεν υπάρχει
            [str(cert)],                              # πιστοποιητικό, όχι κλειδί
            [str(cert), "1.0.1"],
            [str(self.key), "1.0"],                   # λάθος έκδοση
            [str(self.key), "1.0.1", "2.0.0"],        # περιττή
        ]
        for argv in cases:
            with self.subTest(argv=argv):
                code, calls = self.run_main(*argv, key=False)
                self.assertEqual((code, calls), (2, []))

    def test_first_time_uses_largest_build_in_dist(self):
        for name in ("sch-intercom-client-1.0.3-setup.exe", "sch-intercom-client-1.0.10.exe",
                     "sch-intercom-client-1.0.3.sicu", "other.exe"):
            (self.dist / name).write_bytes(b"")
        self.assertEqual(bc.last_version({}, self.dist), "1.0.10")
        self.assertEqual(bc.next_version("1.0.10"), "1.0.11")

    def test_no_remember_env(self):
        calls = []
        with mock.patch.dict(os.environ, {bc.NO_REMEMBER_ENV: "1"}):
            bc.main([str(self.key), "3.0.0", "--passphrase-env", "TEST_BC_PASS",
                     "--state-file", str(self.state), "--dist", str(self.dist)],
                    build=fake_build(self.dist, calls))
        self.assertFalse(self.state.exists())

    def test_state_file_is_gitignored(self):
        self.assertIn(".build-release.json", (ROOT / ".gitignore").read_text().splitlines())

    def test_stamp_version_in_package_copy(self):
        target = self.base / "version.py"
        original = (ROOT / "shared" / "version.py").read_text(encoding="utf-8")
        target.write_text(original, encoding="utf-8")
        build_release.stamp_version(target, "1.2.3")
        text = target.read_text(encoding="utf-8")
        self.assertIn('APP_VERSION = "1.2.3"', text)
        self.assertEqual(text.count("APP_VERSION = "), 1)
        self.assertEqual((ROOT / "shared" / "version.py").read_text(encoding="utf-8"), original)

    def test_wrappers(self):
        cmd = (ROOT / "build-release.cmd").read_bytes()
        cmd.decode("ascii")                                   # cmd.exe: μόνο ASCII
        self.assertIn(b"\r\n", cmd)
        self.assertIn(b"tools\\build_client.ps1", cmd)
        for name in ("build_client.ps1", "build_client_live_test.ps1"):
            data = (ROOT / "tools" / name).read_bytes()
            self.assertTrue(data.startswith(b"\xef\xbb\xbf"), name)

    def test_iss_has_no_embedded_cert_and_required_fields(self):
        iss = build_release.ISS.read_text(encoding="utf-8-sig")
        self.assertNotIn("ManagerCert}", iss)
        self.assertNotIn("manager-ca.pem", iss)       # Δ: το πιστοποιητικό έρχεται με τον κωδικό
        self.assertIn("MarkRequired(0);", iss)
        self.assertIn("MarkRequired(1);", iss)
        self.assertNotIn("MarkRequired(2)", iss)
        self.assertIn("ManagerPage.Add('Διεύθυνση IP του Manager', False);", iss)
        self.assertIn("SetHint(ManagerPage.Edits[0], 'Προαιρετικό: κενό για αυτόματο "
                      "εντοπισμό στο εσωτερικό δίκτυο');", iss)

    def test_iss_action_page_and_enrolment_steps(self):
        """Client: αρχική ενέργεια και τρία βήματα εγγραφής, έλεγχος με install-check.ps1."""
        iss = build_release.ISS.read_text(encoding="utf-8-sig")
        for title in ("Βήμα 1: Επιλογή ενέργειας", "Βήμα 2: Εντοπισμός Manager",
                      "Βήμα 3: Κωδικός εγκατάστασης", "Βήμα 4: Στοιχεία υπολογιστή"):
            self.assertIn(f"'{title}'", iss)
        # Σειρά σελίδων: η καθεμία μπαίνει μετά την προηγούμενη.
        self.assertIn("ManagerPage := CreateInputQueryPage(RemovePage.ID, 'Βήμα 2:", iss)
        self.assertIn("CodePage := CreateCustomPage(ManagerPage.ID, 'Βήμα 3:", iss)
        self.assertIn("InfoPage := CreateInputQueryPage(CodePage.ID, 'Βήμα 4:", iss)
        self.assertIn('Source: "install-check.ps1"; Flags: dontcopy', iss)
        self.assertIn("ExtractTemporaryFile('install-check.ps1')", iss)
        self.assertIn("{param:CODE|}", iss)
        self.assertIn("' --install-code \"' + InstallCode", iss)
        self.assertNotIn("--enroll", iss)
        self.assertNotIn("MsgBox('Συμπληρώστε", iss)    # μηνύματα μέσα στη σελίδα, όχι διάλογοι
        script = (ROOT / "installer" / "install-check.ps1").read_bytes()
        self.assertTrue(script.startswith(b"\xef\xbb\xbf"))

    def test_install_check_matches_protocol(self):
        """Το PowerShell χρησιμοποιεί τις ίδιες σταθερές με το shared/install_code.py."""
        from shared import discovery, enrollment, install_code as ic
        from shared.transport_security import DEFAULT_SERVER_NAME
        script = (ROOT / "installer" / "install-check.ps1").read_text(encoding="utf-8-sig")
        for value in (ic.ALPHABET, ic.LABEL_MANAGER.decode(), ic.LABEL_CHECK.decode(),
                      DEFAULT_SERVER_NAME, discovery.QUERY_MAGIC.decode(),
                      discovery.MAGIC.decode()):
            self.assertIn(f'"{value}"', script)
        self.assertIn(f"$Protocol = {enrollment.PROTOCOL}", script)
        self.assertIn(f"[int]$Port = {enrollment.ENROLL_PORT}", script)
        self.assertIn(f"[int]$DiscoveryPort = {discovery.DISCOVERY_PORT}", script)
        self.assertIn(f"$NonceBytes = {ic.NONCE_BYTES}", script)
        self.assertIn(f'.PadRight({discovery.QUERY_BYTES})', script)


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.base = Path(self.folder.name)

    def tearDown(self):
        self.folder.cleanup()

    def test_plain_files_are_not_bundles(self):
        for data in (b"", b"MZ", b"PK" + b"x" * 100):
            path = self.base / "f"
            path.write_bytes(data)
            self.assertIsNone(pkg.bundled_package_span(path))

    def test_corrupt_trailer(self):
        path = self.base / "bad.exe"
        path.write_bytes(b"MZ" + pkg.BUNDLE_MAGIC + (10**9).to_bytes(8, "little"))
        with self.assertRaises(pkg.PackageError):
            pkg.bundled_package_span(path)

    def test_manager_imports_bundle_and_keeps_only_package(self):
        from director.updates import UpdateStore
        key = pkg.generate_key()
        tree = self.base / "tree"
        (tree / "app").mkdir(parents=True)
        (tree / "app" / "x.py").write_text("print(1)\n")
        (tree / "VERSION").write_text("1.0.5\n")
        sicu = self.base / "p.sicu"
        pkg.write_package(tree, sicu, key, "1.0.5")
        setup = self.base / "setup.exe"
        setup.write_bytes(b"MZ" + os.urandom(5000))
        exe = pkg.write_bundle(setup, sicu, self.base / "sch-intercom-client-1.0.5.exe")
        store = UpdateStore(self.base / "updates", trusted_keys=[pkg.public_hex(key)])
        info = store.inspect_package(exe)
        self.assertIsNone(info["error"])
        self.assertEqual((info["version"], info["path"]), ("1.0.5", exe))
        entry = store.import_package(exe)
        self.assertEqual(entry["version"], "1.0.5")
        stored = sorted(p.name for p in (self.base / "updates").iterdir() if p.suffix != ".json")
        self.assertEqual(stored, ["sch-intercom-client-1.0.5.sicu"])
        self.assertEqual((self.base / "updates" / stored[0]).read_bytes(), sicu.read_bytes())
        # Χωρίς πακέτο στο τέλος: σαφές μήνυμα.
        info = UpdateStore(self.base / "u2", trusted_keys=[pkg.public_hex(key)]).inspect_package(setup)
        self.assertTrue(info["error"])


if __name__ == "__main__":
    unittest.main()
