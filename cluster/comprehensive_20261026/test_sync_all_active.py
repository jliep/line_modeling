import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('sync_all_active', HERE / 'sync_all_active.py')
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)


class SyncHelpers(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def receipt(self, entries):
        p = self.root / 'cluster/temperature_main_20261103/last_launch.json'
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(dict(remote='julien10@orcd-login.mit.edu', profiles=entries)))

    def entry(self, name='main-t02', identity='a' * 64):
        return dict(profile=name, bundle_id=identity,
                    remote_folder=M.WARM_PREFIX + '/' + name + '/bundle_' + identity[:12],
                    status='CONTROLLER_START_REQUESTED')

    def test_remote_validation(self):
        self.assertEqual(M.valid_remote('julien10@orcd-login.mit.edu'), 'julien10@orcd-login.mit.edu')
        for bad in ['-oProxyCommand=x@host', 'a@x;touch', 'a@../../host', 'a b@host', 'hostonly']:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                M.valid_remote(bad)

    def test_both_uploaded_profiles_preserved(self):
        self.receipt([self.entry(), self.entry('t01-jams', 'b' * 64)])
        entries, remote = M.launch_profiles(self.root)
        self.assertEqual([e['profile'] for e in entries], ['main-t02', 't01-jams'])
        self.assertEqual(remote, 'julien10@orcd-login.mit.edu')

    def test_receipt_rejects_wrong_or_traversing_folder(self):
        for folder in ['../old', M.WARM_PREFIX + '/main-t02/bundle_wrong']:
            item = self.entry(); item['remote_folder'] = folder
            self.receipt([item])
            with self.assertRaises(ValueError):
                M.launch_profiles(self.root)

    def test_duplicate_profile_rejected(self):
        self.receipt([self.entry(), self.entry()])
        with self.assertRaises(ValueError):
            M.launch_profiles(self.root)

    def test_preparation_without_upload_is_not_synced(self):
        item = self.entry(); item['status'] = 'READY_NOT_UPLOADED'
        self.receipt([item])
        self.assertEqual(M.launch_profiles(self.root)[0], [])
        missing = self.root / 'missing'
        self.assertEqual(M.launch_profiles(missing), ([], None))

    def test_manifest_identity_and_profile(self):
        hashes = {'src/main.jl': 'c' * 64}
        identity = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
        manifest = dict(bundle_id=identity, sha256=hashes,
                        parent_source_bundle_id=M.COLD, profile='main-t02')
        p = self.root / 'manifest.json'; p.write_text(json.dumps(manifest))
        self.assertEqual(M.verify_manifest(p, identity, 'main-t02'), manifest)
        with self.assertRaises(ValueError):
            M.verify_manifest(p, identity, 't01-jams')
        manifest['sha256']['src/main.jl'] = 'd' * 64; p.write_text(json.dumps(manifest))
        with self.assertRaises(ValueError):
            M.verify_manifest(p, identity)

    def test_queue_groups_and_pending_reasons(self):
        result = M.queue_summary('c26_a|RUNNING|node1\nt23_b|PENDING|(Priority)\nother|PENDING|(QOSMaxMemoryPerUser)\n')
        self.assertEqual(result['cold']['states'], {'RUNNING': 1})
        self.assertEqual(result['temperature_followup']['pending_reasons'], {'(Priority)': 1})
        self.assertEqual(M.queue_summary(''), {})
        with self.assertRaises(ValueError):
            M.queue_summary('invalid row')

    def test_concise_focus_counts_and_unknown_status(self):
        p = self.root / 'state.json'
        self.assertEqual(M.concise_state('cold', p)['phase'], 'NO_SAVED_STATE')
        p.write_text(json.dumps(dict(phase='WAITING', heartbeat_utc='2026-11-03T12:00:00Z',
                                    focus_complete=3300, focus_expected=3360,
                                    focus_conditions={'H7_b7': {'complete': 500, 'expected': 560, 'phase_complete': 500}})))
        result = M.concise_state('cold', p)
        self.assertEqual(result['models'], {'H7_b7': {'complete': 500, 'expected': 560}})

    def test_sync_only_uses_sender_rsync_and_verifies_profile(self):
        calls = []
        def fake_run(args, **kwargs):
            calls.append(args)
            if args[0] == 'rsync' and args[-2].endswith('/manifest.json'):
                Path(args[-1]).write_text('{}')
        with patch.object(M.subprocess, 'run', side_effect=fake_run), \
             patch.object(M, 'verify_manifest') as verify:
            M.sync_campaign(['ssh', '-S', '/tmp/socket'], 'julien10@host',
                            'safe/folder', self.root / 'download', 'a' * 64, 'main-t02')
        self.assertTrue(calls)
        self.assertTrue(all(c[0] == 'rsync' for c in calls))
        self.assertTrue(all(c[-2].startswith('julien10@host:') for c in calls))
        self.assertTrue(all(not c[-1].startswith('julien10@host:') for c in calls))
        self.assertFalse(any('--delete' in c for c in calls))
        verify.assert_called_once_with(self.root / 'download/manifest.json', 'a' * 64, 'main-t02')


if __name__ == '__main__':
    unittest.main()
