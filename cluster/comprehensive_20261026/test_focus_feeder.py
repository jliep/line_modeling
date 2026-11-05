import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
BUNDLE = HERE / 'bundle' if (HERE / 'bundle').is_dir() else HERE.parent / 'comprehensive_20261026' / 'bundle'
spec = importlib.util.spec_from_file_location('focus_test_module', HERE / 'focus_feeder.py')
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)
M.load_campaign(BUNDLE)
C, E, F = M.C, M.E, M.F
IDS = ['L0', 'H1_b7', 'H2_b7', 'H7_b7', 'H1_b1_nearest', 'H1_b1_queue']


class FocusTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'bundle'
        shutil.copytree(BUNDLE, self.root, ignore=shutil.ignore_patterns('logs', 'data', '__pycache__'))
        self.patches = [patch.object(C, 'ROOT', self.root), patch.object(E, 'ROOT', self.root),
                        patch.object(F, 'ROOT', self.root), patch.object(F, 'LOGS', self.root / 'logs'),
                        patch.object(M, 'ROOT', self.root), patch.object(M, 'LOGS', self.root / 'logs')]
        for p in self.patches:
            p.start()
        self.addCleanup(self.tmp.cleanup)
        for p in self.patches:
            self.addCleanup(p.stop)
        self.config = dict(source_bundle_id=E.manifest()['bundle_id'], priority_ids=IDS,
                           target_runs=20, phases=[5, 10, 20])
        self.policy = M.make_policy(self.config)

    def feeder(self, **kw):
        args = F.parser().parse_args(['run', '--once'])
        for k, v in kw.items():
            setattr(args, k, v)
        f = M.build_feeder_class()(args, self.policy)
        self.addCleanup(f.db.close)
        return f

    def ci(self, name):
        return next(i for i, c in enumerate(C.CONDITIONS) if c['id'] == name)

    def test_targets_and_paused_rollout(self):
        targets = M.desired_targets(self.policy)
        self.assertEqual(sum(targets.values()), 120)
        self.assertEqual(len([v for v in targets.values() if v]), 6)
        for ci, c in enumerate(C.CONDITIONS):
            for ri in (0, 4, 19):
                self.assertEqual(M.allowed_cell(C.cell(ci, 0, ri), self.policy), c['id'] in IDS)
        self.assertEqual(targets['R_b0'], 0)
        self.assertEqual(targets['R1_b7'], 0)
        self.assertEqual(targets['R1_b1_nearest'], 0)

    def test_invalid_config(self):
        for kw in (dict(priority_ids=IDS + ['nope']), dict(priority_ids=IDS + [IDS[0]]),
                   dict(target_runs=True), dict(target_runs=21), dict(phases=[5, 20, 10]),
                   dict(source_bundle_id='wrong'), dict(phases=[5, 10])):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                M.make_policy(dict(self.config, **kw))

    def test_balanced_focus_phases_ignore_others(self):
        self.assertEqual(M.selected_phase({}, self.policy), 5)
        done = {x: (0, 1.) for ci in self.policy['indices'] for x in C.phase_cells(ci, 5)}
        self.assertEqual(M.selected_phase(done, self.policy), 10)
        done.update({x: (0, 1.) for ci in self.policy['indices'] for x in C.phase_cells(ci, 10)})
        self.assertEqual(M.selected_phase(done, self.policy), 20)
        done.update({x: (0, 1.) for ci in self.policy['indices'] for x in C.phase_cells(ci, 20)})
        self.assertIsNone(M.selected_phase(done, self.policy))

    def test_cancelled_excluded_ignored_original_array_indices_retained(self):
        f = self.feeder()
        excluded = C.cell(self.ci('R1_b1_nearest'), 0, 0)
        focus = C.cell(self.ci('H1_b7'), 0, 0)
        b = dict(nonce='a', status='accepted', created_utc=E.now(), jobid='123',
                 cells=[excluded, focus], terminal={'0': dict(state='CANCELLED', seen=0)})
        q = [dict(job='123', index=1, state='RUNNING', name='test')]
        with patch.object(F, 'command', side_effect=AssertionError('No accounting lookup needed')):
            blocked, waiting, active, retry, attempts = f.inspect_focus_attempts([b], q)
        self.assertFalse(blocked)
        self.assertEqual(waiting, {focus})
        self.assertEqual(attempts, {focus: 1})
        self.assertFalse(retry)
        self.assertNotIn(excluded, waiting)

    def test_cancelled_included_not_blindly_retried(self):
        f = self.feeder()
        focus = C.cell(self.ci('H1_b7'), 0, 0)
        b = dict(nonce='a', status='accepted', created_utc=E.now(), jobid='123',
                 cells=[focus], terminal={'0': dict(state='CANCELLED', seen=0)})
        blocked, waiting, active, retry, attempts = f.inspect_focus_attempts([b], [])
        self.assertIn(self.ci('H1_b7'), blocked)
        self.assertFalse(retry)

    def test_only_focus_submitted_and_original_hashes_preserved(self):
        f = self.feeder()
        before = E.verify()
        jobs = []
        with patch.object(f, 'queue', return_value=[]), patch.object(f, 'submit',
                side_effect=lambda ci, cells, attempt: jobs.append((ci, cells, attempt)) or {'jobid': '123'}):
            self.assertFalse(f.cycle())
        self.assertEqual(len(jobs), 6)
        self.assertEqual({C.CONDITIONS[ci]['id'] for ci, _, _ in jobs}, set(IDS))
        for ci, cells, _ in jobs:
            self.assertEqual(cells, C.pilot_cells(ci))
        self.assertEqual(E.verify(), before)
        self.assertEqual(f.status['expected'], 66640)
        self.assertEqual(f.status['focus_expected'], 3360)
        self.assertEqual(f.status['focus_complete'], 0)
        self.assertEqual(f.status['complete'], 0)

    def test_first_phase_missing_before_seed_six(self):
        f = self.feeder()
        for ci in self.policy['indices']:
            f.done.update({x: (0, 1.) for x in C.phase_cells(ci, 5)})
        focus = self.policy['indices'][0]
        missing = C.cell(focus, 7, 4)
        f.done.pop(missing)
        submitted = []
        with patch.object(f, 'queue', return_value=[]), patch.object(f, 'submit',
                side_effect=lambda ci, cells, attempt: submitted.extend(cells) or {'jobid': '123'}):
            f.cycle()
        self.assertEqual(submitted, [missing])
        self.assertEqual(f.status['seed_phase'], 5)

    def test_completed_paused_results_preserved_in_global_count(self):
        f = self.feeder()
        cell = C.cell(self.ci('R1_b7'), 0, 0)
        f.done[cell] = (2, 10.)
        f.publish('WAITING')
        self.assertEqual(f.status['complete'], 1)
        self.assertEqual(f.status['unfinished_runs'], 1)
        self.assertEqual(f.status['focus_complete'], 0)

    def test_stop_never_verifies_or_submits(self):
        f = self.feeder()
        (self.root / 'logs/STOP').touch()
        with patch.object(E, 'verify', side_effect=AssertionError('STOP must win')), \
             patch.object(f, 'submit', side_effect=AssertionError('No submission')):
            self.assertTrue(f.cycle())
        self.assertEqual(f.status['phase'], 'STOPPED')

    def test_original_source_still_frozen(self):
        E.verify()
        p = self.root / 'feeder.py'
        p.write_text(p.read_text() + '\n# tamper\n')
        with self.assertRaisesRegex(ValueError, 'Frozen bundle changed'):
            E.verify()


if __name__ == '__main__':
    unittest.main()
