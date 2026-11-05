"""Exercise the real feeder and real Bash helper against a fake scheduler."""
import json
from pathlib import Path
import unittest
import test_feeder_20261023 as fixtures


HERE = Path(__file__).resolve().parent


class FullStackTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.FeederFixture()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.scheduler = self.f.base / 'scheduler.json'
        self.scheduler.write_text(json.dumps(dict(active=[], accepted=[], limit=500)))
        self.f.helper.write_text((HERE / 'submit_heuristic_sweep_20261023.sh').read_text().replace(
            'repo="$HOME/line-cutting-heuristic-sweep"', 'repo=' + repr(str(self.f.repo))))
        self.launcher = self.f.base/'run_heuristic_sweep_20261024.sbatch'
        self.launcher.write_text('#!/bin/bash\nexit0\n')
        self.f.env['SWEEP_LAUNCHER'] = str(self.launcher)
        # One shared scheduler state serves both helper and feeder query formats.
        code = '''#!/usr/bin/env python3
from pathlib import Path
import fcntl,json,os,sys
state_path=Path(STATE_PATH)
s=json.loads(state_path.read_text())
name=Path(sys.argv[0]).name
if name=='squeue':
    if '%F|%K|%j|%T' in sys.argv:
        for a in s['active']:
            for cell in a['cells']:print(f"{a['jobid']}|{cell}|{a['name']}|PENDING")
    else:
        for a in s['active']:print(a['name'])
elif name=='sacct':
    active={a['jobid'] for a in s['active']}
    for a in s['accepted']:
        for cell in a['cells']:
            state='PENDING' if a['jobid'] in active else 'COMPLETED'
            print(f"{a['jobid']}_{cell}|{a['name']}|{state}|0:0|2026-10-23T10:00:00|2026-10-23T10:01:00")
elif name=='sbatch':
    intent=json.loads((Path.cwd()/'logs/submission_intent.json').read_text())
    assert intent['status']=='prepared'
    with (Path.cwd()/'logs/submission.lock').open('a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            raise RuntimeError('Shared submission lock was absent')
        except BlockingIOError:pass
    args=dict(a[2:].split('=',1) for a in sys.argv[1:] if a.startswith('--') and '=' in a)
    cells=list(map(int,args['array'].split('%')[0].split(',')))
    if sum(len(a['cells']) for a in s['active'])+len(cells)>s['limit']:
        print('sbatch: error: QOSMaxSubmitJobPerUserLimit',file=sys.stderr)
        raise SystemExit(1)
    assert args['partition']=='mit_normal' and args['time']=='02:00:00'
    assert os.environ['ZAP']=='false' and os.environ['TEMPERATURE']=='0.0001'
    job=dict(jobid=str(970000+len(s['accepted'])),cells=cells,name=args['job-name'],model=int(os.environ['SWEEP_MODELS']))
    s['active'].append(job);s['accepted'].append(job)
    state_path.write_text(json.dumps(s))
    print(job['jobid'])
'''.replace('STATE_PATH', repr(str(self.scheduler)))
        for command in ('squeue', 'sacct', 'sbatch'):
            path = self.f.mockbin / command
            path.write_text(code)
            path.chmod(0o755)

    def data(self):
        return json.loads(self.scheduler.read_text())

    def leave_missing(self, missing):
        self.f.complete_all()
        for n, cell in missing:
            self.f.write_csv(n, cell).unlink()

    def finish_active(self):
        data = self.data()
        for job in data['active']:
            for cell in job['cells']:
                self.f.write_csv(job['model'], cell, failed=True)
        data['active'] = []
        self.scheduler.write_text(json.dumps(data))

    def test_real_helper_refills_without_duplicate_cells_and_finishes(self):
        self.leave_missing([(0, c) for c in range(4)] + [(1, c) for c in range(4)] + [(6, 1), (6, 2)])
        self.f.run_once('--max-outstanding', '6', '--batch-size', '4', check=True)
        data = self.data()
        self.assertEqual([len(a['cells']) for a in data['active']], [4, 2])
        self.assertEqual([a['model'] for a in data['active']], [0, 1])
        self.finish_active()
        self.f.run_once('--max-outstanding', '6', '--batch-size', '4', check=True)
        data = self.data()
        self.assertEqual([a['model'] for a in data['active']], [6, 1])
        pairs = [(a['model'], c) for a in data['accepted'] for c in a['cells']]
        self.assertEqual(len(pairs), 10)
        self.assertEqual(len(set(pairs)), 10)
        self.finish_active()
        self.f.run_once(check=True)
        self.assertEqual(self.f.state()['phase'], 'DONE')

    def test_real_helper_quota_rejection_retries_smaller_batch_next_cycle(self):
        self.leave_missing([(6, c) for c in range(1, 5)])
        data = self.data()
        data['limit'] = 2
        self.scheduler.write_text(json.dumps(data))
        self.f.run_once('--batch-size', '4', check=True)
        self.assertEqual(self.data()['accepted'], [])
        self.assertEqual(json.loads((self.f.logs / 'submission_intent.json').read_text())['status'], 'qos_rejected')
        self.f.run_once('--batch-size', '4', check=True)
        self.assertEqual(self.data()['accepted'][0]['cells'], [1, 2])
        self.finish_active()
        self.f.run_once('--batch-size', '4', check=True)
        self.assertEqual(self.data()['accepted'][1]['cells'], [3, 4])

    def test_existing_high_arrays_are_preserved_without_overlap(self):
        self.leave_missing([(6, c) for c in range(1, 26)] + [(7, c) for c in range(1, 11)])
        data = self.data()
        data['active'] = [dict(jobid='26698021', cells=list(range(1, 26)), name='L6h-high', model=6),
                          dict(jobid='26698031', cells=list(range(1, 11)), name='L7h-high', model=7)]
        self.scheduler.write_text(json.dumps(data))
        self.f.run_once(check=True)
        self.assertEqual(self.data()['accepted'], [])
        self.assertEqual(self.data()['active'], data['active'])

    def test_first5_gate_preserves_old_pending_jobs_and_no_extension(self):
        self.leave_missing([(6,20)])
        data=self.data()
        data['active']=[dict(jobid='26685508',cells=[20],name='L6h-midpilot',model=6)]
        self.scheduler.write_text(json.dumps(data))
        self.f.run_once('--runs-per-map','10',check=True)
        self.assertEqual(self.data()['accepted'],[])
        self.assertEqual(self.data()['active'],data['active'])
        state=self.f.state()
        self.assertFalse(state['extension_released'])
        self.assertEqual(state['first5_complete'],1119)
        self.assertEqual(state['total_expected'],2240)

    def test_upgrade_reuses_old_receipts_and_balances_extension(self):
        self.f.complete_all()
        # Existing L6 extra outcomes put it ahead of every other model.
        for cell in range(140,150):
            self.f.write_csv(6,cell,failed=True)
        self.f.run_once('--runs-per-map','10','--max-outstanding','4','--batch-size','2',check=True)
        data=self.data()
        self.assertEqual([a['model'] for a in data['accepted']],[0,1])
        self.assertEqual([a['cells'] for a in data['accepted']],[[140,145],[140,145]])
        self.assertTrue(self.f.state()['extension_released'])
        self.finish_active()
        self.f.run_once('--runs-per-map','10','--max-outstanding','4','--batch-size','2',check=True)
        self.assertEqual([a['model'] for a in self.data()['accepted']],[0,1,2,3])
        pairs=[(a['model'],c) for a in self.data()['accepted'] for c in a['cells']]
        self.assertEqual(len(pairs),len(set(pairs)))

    def test_extension_attempt_timeout_is_blocked_without_aliasing_oldcell(self):
        self.f.complete_all()
        old=dict(jobid='90001',cells=[0],name='L0-early',model=0)
        extra=dict(jobid='90002',cells=[140],name='L0-auto',model=0)
        data=self.data();data['accepted']=[old,extra]
        self.scheduler.write_text(json.dumps(data))
        (self.f.logs/'auto_jobids.txt').write_text('90001\n90002\n')
        # Fake accounting reports COMPLETED without CSV for extra cell140;
        # original cell0 result must not erase its missing-extension warning.
        self.f.run_once('--runs-per-map','10','--max-outstanding','1')
        self.assertIn('0',self.f.state()['blocked_models'])
        self.assertIn('cell140',''.join(self.f.state()['blocked_models']['0']).replace(' ',''))


if __name__ == '__main__':
    unittest.main(verbosity=2)
