"""Ασφάλεια επανεγκατάστασης, ταυτότητας, διαγραφής και ελέγχων build Manager."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest import mock
from director import installed
from shared.owned_data import purge_owned
from shared import windows_network


class ManagerInstallTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name)/'data';self.base.mkdir()

    def write(self,name,data='{}'):
        p=self.base/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(data);return p

    def test_reinstall_preserves_identity_and_code(self):
        code=installed.initialize(self.base)
        cert,key=installed.find_tls(self.base)
        before=[p.read_bytes() for p in (cert,key,self.base/'install-code.json')]
        self.assertEqual(installed.initialize(self.base),code)
        self.assertEqual(before,[p.read_bytes() for p in (cert,key,self.base/'install-code.json')])

    def test_partial_identity_is_never_replaced(self):
        p=self.write('tls/director-tls.key','partial')
        with self.assertRaises(ValueError): installed.initialize(self.base)
        self.assertEqual(p.read_text(),'partial')
        self.assertFalse((p.parent/'director-tls.crt').exists())

    def test_registry_without_identity_not_a_new_school(self):
        self.write('clients-registry.json')
        with self.assertRaises(ValueError): installed.initialize(self.base)
        self.assertFalse((self.base/'tls').exists())

    def test_bad_key_is_detected_before_code_is_changed(self):
        installed.initialize(self.base)
        code=(self.base/'install-code.json').read_bytes()
        _,key=installed.find_tls(self.base);key.write_text('broken')
        with self.assertRaises(ValueError): installed.initialize(self.base)
        self.assertEqual((self.base/'install-code.json').read_bytes(),code)

    def test_client_purge_keeps_manager_and_backups(self):
        self.write('client.json');self.write('credentials/key.pem','client')
        keep=[self.write('tls/director.key','manager'),self.write('clients-registry.json'),
              self.write('backup.sicb','backup'),self.write('sounds/sounds.json','shared')]
        purge_owned(self.base,'client')
        self.assertFalse((self.base/'client.json').exists())
        self.assertFalse((self.base/'credentials').exists())
        for p in keep:self.assertTrue(p.exists(),p)

    def test_manager_purge_keeps_client_and_backups(self):
        self.write('clients-registry.json');self.write('tls/key.pem','manager')
        keep=[self.write('client.json'),self.write('credentials/key.pem','client'),
              self.write('snapshot.sicb','backup'),self.write('sounds/sounds.json','shared')]
        purge_owned(self.base,'manager')
        self.assertFalse((self.base/'tls').exists())
        for p in keep:self.assertTrue(p.exists(),p)

    def test_external_links_not_followed(self):
        outside=Path(self.temp.name)/'outside';outside.mkdir();file=outside/'key.pem';file.write_text('keep')
        try:(self.base/'tls').symlink_to(outside,target_is_directory=True)
        except OSError:self.skipTest('symlink unavailable')
        purge_owned(self.base,'manager');self.assertEqual(file.read_text(),'keep')

    def test_backup_inside_owned_folder_is_kept(self):
        backup=self.write('tls/save.sicb','backup');self.write('tls/key.pem','key')
        purge_owned(self.base,'manager');self.assertTrue(backup.exists())

    def test_configure_merges_and_does_not_disable_tray(self):
        self.write('director-gui.json','{"ui_scale":80,"x":4}')
        installed.settings(self.base,True);installed.settings(self.base,False)
        value=json.loads((self.base/'director-gui.json').read_text())
        self.assertEqual(value,{'ui_scale':80,'x':4,'close_to_tray':True})

    def test_snapshot_is_local_copy_not_new_identity(self):
        installed.initialize(self.base);target=Path(self.temp.name)/'snapshot'
        installed.local_snapshot(self.base,target)
        self.assertEqual((target/'install-code.json').read_bytes(),(self.base/'install-code.json').read_bytes())
        with self.assertRaises(FileExistsError):installed.local_snapshot(self.base,target)

    def test_snapshot_covers_media_when_client_is_installed(self):
        self.write('client.json');self.write('sounds/sounds.json','shared')
        self.write('scenarios/scenarios.json','manager');self.write('media/bell.mp3','audio')
        target=Path(self.temp.name)/'snapshot'
        installed.local_snapshot(self.base,target)
        for name in ('sounds/sounds.json','scenarios/scenarios.json','media/bell.mp3'):
            self.assertEqual((target/name).read_bytes(),(self.base/name).read_bytes())

    def test_stop_does_not_kill_or_leave_stale_request(self):
        with mock.patch.object(installed,'is_running',return_value=True):
            self.assertFalse(installed.wait_stop(self.base,timeout=.01))
        self.assertFalse((self.base/'manager-control.json').exists())

    def test_client_purge_requires_graceful_stop(self):
        from client import ctl
        from client.install_paths import Layout
        file=self.write('client.json')
        with mock.patch.object(ctl,'stop',return_value=False):
            with self.assertRaises(ValueError):ctl.purge(Layout(self.base.parent/'program',self.base))
        self.assertTrue(file.exists())

    def test_client_purge_removes_announcement_volume(self):
        self.write('announcement-volume.json')
        keep = self.write('tls/director.key', 'manager')
        purge_owned(self.base, 'client')
        self.assertFalse((self.base/'announcement-volume.json').exists())
        self.assertTrue(keep.exists())

    def test_snapshot_retains_only_latest_two_and_ignores_foreign_directories(self):
        root = Path(self.temp.name)/'pre-update'
        self.write('director-gui.json', 'settings')
        foreign = root/'manual-backup'
        foreign.mkdir(parents=True)
        (foreign/'keep').write_text('backup')
        for number in range(4):
            installed.local_snapshot(self.base, root/f'20261211-20000{number}-000')
        self.assertEqual(sorted(p.name for p in root.iterdir()),
                         ['20261211-200002-000', '20261211-200003-000', 'manual-backup'])
        self.assertEqual((root/'20261211-200003-000'/'director-gui.json').read_text(), 'settings')
        self.assertTrue((foreign/'keep').exists())

    def test_failed_snapshot_does_not_prune_previous_copies(self):
        root = Path(self.temp.name)/'pre-update'
        self.write('director-gui.json')
        for number in range(2):
            installed.local_snapshot(self.base, root/f'20261211-20000{number}-000')
        with mock.patch.object(installed.shutil, 'copy2', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                installed.local_snapshot(self.base, root/'20261211-200002-000')
        self.assertTrue((root/'20261211-200000-000'/'director-gui.json').exists())
        self.assertTrue((root/'20261211-200001-000'/'director-gui.json').exists())
        self.assertFalse((root/'20261211-200002-000').exists())

    def test_private_network_skips_elevation_when_already_private(self):
        with mock.patch.object(windows_network.os, 'name', 'nt'), \
             mock.patch.object(windows_network, 'query', return_value={'public': False}):
            self.assertTrue(windows_network.make_private())

    def test_failed_network_query_does_not_attempt_elevation(self):
        with mock.patch.object(windows_network.os, 'name', 'nt'), \
             mock.patch.object(windows_network, 'query', side_effect=OSError('query failed')):
            with self.assertRaises(OSError): windows_network.make_private()

    def test_network_action_allowlist(self):
        self.assertEqual(windows_network.command('Query')[-1],'Query')
        with self.assertRaises(ValueError):windows_network.command('Remove-All')

    def test_output_is_required_and_no_code_in_stdout(self):
        import io
        with mock.patch('sys.stdout',new=io.StringIO()) as output:
            self.assertEqual(installed.main(['--data-dir',str(self.base),'initialize','--out',str(self.base/'code.tmp')]),0)
        self.assertEqual(output.getvalue(),'')
        from shared.install_code import normalize
        self.assertEqual(len(normalize((self.base/'code.tmp').read_text())),12)


class JointReleaseTests(unittest.TestCase):
    def test_manager_failure_does_not_publish_client(self):
        from tools import build_client
        from shared import package
        with tempfile.TemporaryDirectory() as work:
            base=Path(work);key=base/'key.pem'
            package.save_private_key(package.generate_key(),key,'test-password')
            dist=base/'dist';state=base/'state.json'
            def client(args):
                out=Path(args[args.index('--out')+1]);v=args[args.index('--version')+1]
                (out/f'sch-intercom-client-{v}-setup.exe').write_bytes(b'MZ')
                (out/f'sch-intercom-client-{v}.sicu').write_bytes(b'package')
                return 0
            with mock.patch.dict('os.environ',{'SCH_TEST_PASSWORD':'test-password'}):
                code=build_client.main([str(key),'1.0.0','--dist',str(dist),'--state-file',str(state),
                    '--passphrase-env','SCH_TEST_PASSWORD'],build=client,manager_build=lambda args:1)
            self.assertEqual(code,1)
            self.assertFalse(list(dist.glob('*.exe')))
            self.assertFalse(state.exists())
