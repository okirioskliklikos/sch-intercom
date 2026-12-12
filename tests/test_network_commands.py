"""Το UAC των εγκαταστατών εκτελεί το περιεχόμενο που εγκρίθηκε στο build."""
import base64
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from tools import network_commands as nc


class EmbeddedNetworkCommandsTests(unittest.TestCase):
    def test_defines_decode_to_exact_current_source_and_arguments(self):
        source = (nc.ROOT/'shared/windows-network.ps1').read_text(encoding='utf-8-sig')
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root/'shared').mkdir()
            (root/'shared/windows-network.ps1').write_text(source, encoding='utf-8-sig')
            lines = nc.generate(root).read_text().splitlines()
        values = [re.fullmatch(r'#define (\w+) "([A-Za-z0-9+/=]+)"', line) for line in lines]
        values = [m.groups() for m in values if m]
        self.assertEqual(len(values), 8)
        for index, (name, value) in enumerate(values):
            with self.subTest(name=name, test=index < 4):
                decoded = base64.b64decode(value, validate=True).decode('utf-16le')
                self.assertEqual(decoded, '& {\n' + source + '\n} ' + nc.ACTIONS[name]
                                 + (' -TestRules' if index < 4 else ''))
                self.assertLess(len(nc.PREFIX) + len(value) + 2048, nc.LIMIT)

    def test_oversized_source_fails_before_writing_include(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root/'shared').mkdir()
            (root/'shared/windows-network.ps1').write_text('x'*20000)
            with self.assertRaises(ValueError): nc.generate(root)
            self.assertFalse((root/'installer/generated/network-commands.isi').exists())

    def test_application_elevation_uses_only_fixed_inline_private_command(self):
        from shared import windows_network as wn
        command = wn.private_command()
        self.assertNotIn('-File', command)
        self.assertNotIn('-ExecutionPolicy', command)
        self.assertEqual(base64.b64decode(command[-1]).decode('utf-16le'), wn.PRIVATE_SCRIPT)
        self.assertIn('Set-NetConnectionProfile', wn.PRIVATE_SCRIPT)
        self.assertNotIn('SCRIPT', wn.PRIVATE_SCRIPT)

    def test_missing_source_fails(self):
        with tempfile.TemporaryDirectory() as work:
            with self.assertRaises(FileNotFoundError): nc.generate(Path(work))

    def test_no_elevated_installer_call_reads_a_script(self):
        for role in ('client', 'manager'):
            source = (nc.ROOT/f'installer/sch-intercom-{role}.iss').read_text(encoding='utf-8-sig')
            calls = re.findall(r"ShellExec\('runas'.*?ewWaitUntilTerminated,Code\)|"
                               r"ShellExec\('runas'.*?ewWaitUntilTerminated, Code\)", source, re.S)
            self.assertTrue(calls)
            for call in calls:
                self.assertNotIn('-File', call)
            self.assertIn('#include "generated\\network-commands.isi"', source)
            self.assertIn('#error "Missing generated/network-commands.isi', source)

    @unittest.skipUnless(os.name == 'nt', 'Απαιτείται Windows PowerShell parser')
    def test_windows_powershell_parses_all_embedded_commands_without_execution(self):
        source = (nc.ROOT/'shared/windows-network.ps1').read_text(encoding='utf-8-sig')
        for test in (False, True):
            for name, value in nc.encoded_commands(source, test=test).items():
                with self.subTest(name=name, test=test):
                    # Μόνο parsing, ποτέ αλλαγή δικτύου/Firewall στο unit test.
                    script = "$s=[Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('"+value+"'));"
                    script += "$t=$null;$e=$null;[void][System.Management.Automation.Language.Parser]::ParseInput($s,[ref]$t,[ref]$e);if($e.Count){$e;exit 1}"
                    result = subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],
                                            capture_output=True, timeout=30)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
