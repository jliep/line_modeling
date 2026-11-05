import csv
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
BUNDLE = HERE.parent / ('payload' if (HERE.parent / 'payload').is_dir() else 'bundle')
spec = importlib.util.spec_from_file_location('parking_experiment', BUNDLE / 'experiment.py')
ex = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ex)
REAL_MANIFEST = ex.manifest()

def row_for(arm, cell, unfinished=False):
    level, depth, finish, rule = ex.ARMS[arm]
    m, run = ex.MAPS[cell // 5], cell % 5
    row = dict(map=m, run=run+1, seed=1234+10000*(cell//5+1)+run+1,
               level=level, depth=depth, finish_behavior=finish, prediction_rule=rule,
               source_bundle_id=REAL_MANIFEST['bundle_id'], zap='false', stuck_patience='0',
               temperature=.0001, time_max=1000, n_agents=8, order='[1,2,3,4,5,6,7,8]',
               fallback_penalty='inf', eval_stepcost='false', tiebreak='first',
               run_elapsed_seconds=1.25, termination_reason='horizon' if unfinished else 'all_deposited',
               rounds_executed=1000 if unfinished else 18)
    row.update({'agent_' + str(i): (-1 if unfinished and i == 8 else 10+i) for i in range(1,9)})
    return row

def write_row(arm, cell, row):
    p = ex.output_path(arm, cell)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open('w', newline='') as h:
        w = csv.DictWriter(h, list(row))
        w.writeheader(); w.writerow(row)

class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = patch.object(ex, 'ROOT', Path(self.temp.name))
        self.root.start()
        (ex.ROOT / 'manifest.json').write_text(json.dumps(REAL_MANIFEST))
    def tearDown(self):
        self.root.stop(); self.temp.cleanup()
    def test_cells_and_corresponding_seeds(self):
        self.assertEqual(sum(len(ex.arms_for(c)) for c in range(140)), 562)
        self.assertEqual(ex.MAPS[41//5], '9esque')
        self.assertEqual(41%5, 1)
        self.assertEqual(ex.MAPS[135//5], 'yes_line_F')
        self.assertEqual(135%5, 0)
        for cell in range(140):
            for arm in ex.arms_for(cell):
                write_row(arm, cell, row_for(arm, cell))
                self.assertIsNotNone(ex.validate_result(arm, cell))
    def test_censoring_metadata_and_partial_result(self):
        write_row('L0_park', 0, row_for('L0_park', 0, unfinished=True))
        self.assertEqual(ex.validate_result('L0_park', 0)['agent_8'], '-1')
        wrong = row_for('L0_park', 0); wrong['source_bundle_id'] = 'wrong'
        write_row('L0_park', 0, wrong)
        with self.assertRaises(AssertionError): ex.validate_result('L0_park', 0)
        del wrong['source_bundle_id']
        write_row('L0_park', 0, wrong)
        self.assertIsNone(ex.validate_result('L0_park', 0))
    def test_submit_dependencies_and_idempotency(self):
        calls = []
        active = []
        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            if cmd[0] == 'squeue': return subprocess.CompletedProcess(cmd, 0, '\n'.join(active))
            job = str(1000 + len(active)); active.append(job)
            return subprocess.CompletedProcess(cmd, 0, job + '\n')
        with patch.object(ex, 'verify', return_value=REAL_MANIFEST), patch.object(ex.subprocess, 'run', side_effect=fake_run):
            ex.submit(); ex.submit()
        submitted = [c for c in calls if c[0] == 'sbatch']
        self.assertEqual(len(submitted), 2)
        self.assertIn('--dependency=afterok:1000', submitted[1])
        records = json.loads((ex.ROOT / 'logs/submissions.json').read_text())
        self.assertEqual(len(records[0]['cells']), 3)
        self.assertEqual(len(records[1]['cells']), 137)
        self.assertEqual(set(records[0]['cells']) | set(records[1]['cells']), set(range(140)))
    def test_four_independent_processes_and_resume(self):
        calls = []
        def fake_run(cmd, **kwargs):
            env = kwargs['env']; calls.append((cmd, env))
            arm = env['RUN_LABEL'].split('/')[0]
            write_row(arm, 5, row_for(arm, 5))
            return subprocess.CompletedProcess(cmd, 0)
        with patch.object(ex, 'verify', return_value=REAL_MANIFEST), patch.object(ex.subprocess, 'run', side_effect=fake_run):
            ex.run_cell(5); ex.run_cell(5)
        self.assertEqual(len(calls), 4)
        self.assertTrue(all(c[0][0] == 'julia' for c in calls))
        self.assertTrue(all(c[1]['RUN_OFFSET'] == '0' and c[1]['MAPS'] == 'no_line_2' for c in calls))
        self.assertTrue(all(c[1]['STUCK_PATIENCE'] == '0' for c in calls))

if __name__ == '__main__':
    unittest.main()
