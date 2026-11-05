"""Offline integration checks; fake Slurm commands never submit real jobs."""
from pathlib import Path
import csv
import fcntl
import json
import os
import re
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
HELPER = HERE / 'submit_heuristic_sweep_20261023.sh'
SOURCE = Path('/Users/lie-panis/Library/CloudStorage/Dropbox/1. Research projects/2. Ongoing/Cutting the line/1. Code - worktrees/model-validation/src/main.jl')


class SubmissionHelperTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='lines-helper-test-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / 'checkout'
        (self.repo / 'src').mkdir(parents=True)
        (self.repo / 'src/main.jl').write_text(SOURCE.read_text())
        block = re.search(r'const CANONICAL_MAP_FILES = \[(.*?)\n\]', SOURCE.read_text(), re.S)
        self.maps = [Path(x).stem for x in re.findall(r'"([^"\n]+\.pddl)"', block.group(1))]
        self.state = self.root / 'state.json'
        self.state.write_text(json.dumps(dict(outstanding=0, limit=500, accepted=0, names=[])))
        self.records = self.root / 'accepted.jsonl'
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        mocks = {
            'git': '#!/bin/bash\nif [[ "$1" == rev-parse ]]; then echo 2622435000000000000000000000000000000000; fi\n',
            'squeue': '#!/usr/bin/env python3\nimport json\nfrom pathlib import Path\nprint("\\n".join(json.loads(Path('+repr(str(self.state))+').read_text())["names"]))\n',
            'sbatch': '''#!/usr/bin/env python3
from pathlib import Path
import fcntl,json,os,sys
p=Path(STATE); records=Path(RECORDS); s=json.loads(p.read_text())
intent=json.loads((Path.cwd()/'logs/submission_intent.json').read_text())
assert intent['status']=='prepared'
with (Path.cwd()/'logs/submission.lock').open('a') as f:
    try:
        fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        raise RuntimeError('submission lock was not held')
    except BlockingIOError:
        pass
indices=list(map(int,next(a.split('=',1)[1] for a in sys.argv if a.startswith('--array=')).split('%')[0].split(',')))
if s['outstanding']+len(indices)>s['limit']:
    print('sbatch: error: QOSMaxSubmitJobPerUserLimit',file=sys.stderr)
    raise SystemExit(1)
if s.get('unexpected_error'):
    print('unexpected transport failure',file=sys.stderr)
    raise SystemExit(1)
job=950000+s['accepted']
name=next(a.split('=',1)[1] for a in sys.argv if a.startswith('--job-name='))
s['accepted']+=1;s['outstanding']+=len(indices);s['names'].append(name);p.write_text(json.dumps(s))
with records.open('a') as f:f.write(json.dumps(dict(job=job,name=name,indices=indices,level=os.environ['LEVEL'],depth=os.environ['DEPTH'],zap=os.environ['ZAP']))+'\\n')
print(job)
'''.replace('STATE', repr(str(self.state))).replace('RECORDS', repr(str(self.records))),
        }
        for name, text in mocks.items():
            p = self.bin / name
            p.write_text(text)
            p.chmod(0o755)
        self.script = self.root / 'submit.sh'
        self.script.write_text(HELPER.read_text().replace('repo="$HOME/line-cutting-heuristic-sweep"', 'repo='+repr(str(self.repo))))
        self.env = os.environ.copy()
        self.env['PATH'] = str(self.bin)+os.pathsep+self.env['PATH']
        for key in ('SWEEP_MODELS', 'SWEEP_BATCH_SIZE', 'SWEEP_PARTITION', 'SWEEP_TIME', 'SWEEP_CONCURRENCY', 'SWEEP_RECEIPT_PATH', 'LINES_SWEEP_SUBMIT_LOCKED'):
            self.env.pop(key, None)
        self.launcher = self.root/'fake_launcher.sbatch'
        self.launcher.write_text('#!/bin/bash\nexit0\n')
        self.env['SWEEP_LAUNCHER'] = str(self.launcher)

    def invoke(self, mode='auto', **env):
        return subprocess.run(['bash', str(self.script), mode], env=dict(self.env, **env), capture_output=True, text=True)

    def write_csv(self, n, cell, failed=False):
        name = 'L0' if n == 0 else f'L{n}h'
        block, within = divmod(cell,140)
        mi, r = within//5, within%5+5*block
        m = self.maps[mi]
        p = self.repo/'data/simulations'/f'{name}_ghost_2622435_20261023'/f'{m}_run{r}/raw/{m}.csv'
        p.parent.mkdir(parents=True, exist_ok=True)
        row = dict(map=m,run=r+1,seed=1234+10000*(mi+1)+r+1,level=max(n-1,0),depth=0 if n==0 else 1,zap='false',temperature=.0001,order='[1,2,3,4,5,6,7,8]',stuck_patience=3,fallback_penalty='Inf',eval_stepcost='false',tiebreak='first',run_elapsed_seconds=50)
        row.update(n_agents=8, time_max=1000)
        row.update({f'agent_{i}':-1 if failed and i==8 else 20+i for i in range(1,9)})
        with p.open('w') as f:
            w=csv.DictWriter(f,fieldnames=list(row));w.writeheader();w.writerow(row)
        return p

    def accepted(self):
        return [json.loads(x) for x in self.records.read_text().splitlines()] if self.records.exists() else []

    def test_auto_keeps_per_model_pilot_gate(self):
        self.write_csv(4,0)
        result=self.invoke(SWEEP_MODELS='4')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(self.accepted()[0]['indices'],[20])

    def test_auto_bulk_excludes_completed_and_failed_model_results(self):
        self.write_csv(6,0)
        self.write_csv(6,20,failed=True)
        receipt=self.root/'receipt.json'
        result=self.invoke(SWEEP_MODELS='6',SWEEP_RECEIPT_PATH=str(receipt))
        self.assertEqual(result.returncode,0,result.stderr)
        row=self.accepted()[0]
        self.assertEqual(row['indices'],list(range(1,20))+list(range(21,27)))
        self.assertEqual((row['level'],row['depth'],row['zap']),('5','1','false'))
        accepted=json.loads(receipt.read_text())
        self.assertEqual(accepted['jobid'],'950000')
        self.assertEqual(accepted['cells'],row['indices'])
        self.assertEqual(json.loads((self.repo/'logs/submission_intent.json').read_text())['status'],'accepted')

    def test_existing_auto_jobs_prevent_duplicate_model(self):
        s=json.loads(self.state.read_text());s['names']=['L1h-auto'];self.state.write_text(json.dumps(s))
        result=self.invoke(SWEEP_MODELS='1')
        self.assertEqual(result.returncode,0)
        self.assertIn('already queued',result.stdout)
        self.assertEqual(self.accepted(),[])

    def test_quota_rejection_is_recorded_without_accepted_job(self):
        s=json.loads(self.state.read_text());s['limit']=0;self.state.write_text(json.dumps(s))
        result=self.invoke(SWEEP_MODELS='0')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('QOSMaxSubmitJobPerUserLimit',result.stderr)
        self.assertEqual(json.loads((self.repo/'logs/submission_intent.json').read_text())['status'],'qos_rejected')
        self.assertEqual(self.accepted(),[])

    def test_unexpected_error_leaves_uncertain_intent(self):
        s=json.loads(self.state.read_text());s['unexpected_error']=True;self.state.write_text(json.dumps(s))
        result=self.invoke(SWEEP_MODELS='0')
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(json.loads((self.repo/'logs/submission_intent.json').read_text())['status'],'uncertain')

    def test_shared_lock_blocks_concurrent_manual_or_feeder(self):
        (self.repo/'logs').mkdir()
        with (self.repo/'logs/submission.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            result=self.invoke(SWEEP_MODELS='0')
        self.assertEqual(result.returncode,75)
        self.assertIn('Submission lock busy',result.stderr)
        self.assertEqual(self.accepted(),[])

    def test_invalid_two_line_file_stops_before_submission(self):
        p=self.write_csv(0,0)
        p.write_text('map,run\nwrong,999\n')
        result=self.invoke(SWEEP_MODELS='0')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('Invalid existing CSV',result.stderr)
        self.assertEqual(self.accepted(),[])

    def test_extension_gate_waits_for_every_models_first5(self):
        for cell in range(140):
            self.write_csv(1,cell)
        result=self.invoke(SWEEP_MODELS='1',SWEEP_RUNS_PER_MAP='10')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(self.accepted(),[])

    def test_extension_visits_each_map_for_seed6_before_seed7(self):
        for n in range(8):
            for cell in range(140):
                self.write_csv(n,cell,failed=True)
        # A valid unfinished seed6 output must not be resubmitted.
        self.write_csv(1,140,failed=True)
        result=self.invoke(SWEEP_MODELS='1',SWEEP_RUNS_PER_MAP='10',SWEEP_BATCH_SIZE='30')
        self.assertEqual(result.returncode,0,result.stderr)
        expected=list(range(145,280,5))+[141,146,151]
        self.assertEqual(self.accepted()[0]['indices'],expected)
        receipt=json.loads((self.repo/'logs/submission_intent.json').read_text())
        self.assertEqual(receipt['target_runs_per_map'],10)
        self.assertEqual(receipt['cell_schema'],'five_run_blocks_v1')


if __name__ == '__main__':
    unittest.main(verbosity=2)
