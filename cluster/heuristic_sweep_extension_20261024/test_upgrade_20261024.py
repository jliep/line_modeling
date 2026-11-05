"""Upgrade-controller safety tests; fake Git, no scheduler or cluster access."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

HERE=Path(__file__).resolve().parent


class UpgradeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='lines-upgrade-')
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.repo=self.root/'repo';self.repo.mkdir()
        self.runtime=self.repo/'logs/feeder_20261023';self.runtime.mkdir(parents=True)
        self.tools=self.root/'tools';self.tools.mkdir()
        self.old=self.tools/'heuristic_sweep_feeder_20261023.py';self.old.write_text('oldcontroller')
        self.saved=dict(cursor=6,batch_size=12,accepted_jobs={'26698031':dict(model=7,cells=[1,2],jobid='26698031')},unknown_since={'unknown':7})
        (self.runtime/'persistent.json').write_text(json.dumps(self.saved))
        self.bin=self.root/'bin';self.bin.mkdir()
        git=self.bin/'git'
        git.write_text('#!/bin/bash\nif [[ "$*" == *rev-parse* ]];then echo 2622435;fi\n')
        git.chmod(0o755)
        self.env=dict(os.environ,PATH=str(self.bin)+os.pathsep+os.environ['PATH'])

    def upgrade(self,*args):
        return subprocess.run(['python3',str(HERE/'upgrade_to_10_20261024.py'),
            '--repo',str(self.repo),'--tools-dir',str(self.tools),'--no-start',*args],
            env=self.env,capture_output=True,text=True,timeout=15)

    def test_upgrade_preserves_receipts_cursor_and_backs_up_old_tools(self):
        result=self.upgrade()
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        new=json.loads((self.runtime/'persistent.json').read_text())
        self.assertEqual(new,{**self.saved,'runs_per_map':10})
        receipt=json.loads((self.repo/'logs/sweep_target_20261024.json').read_text())
        self.assertEqual(receipt['total_expected'],2240)
        self.assertFalse(receipt['slurm_jobs_modified'])
        self.assertEqual((Path(receipt['backup'])/self.old.name).read_text(),'oldcontroller')
        self.assertTrue((self.runtime/'STOP').exists())
        self.assertEqual(self.old.read_bytes(),(HERE/self.old.name).read_bytes())

    def test_running_old_controller_prevents_any_replacement(self):
        with (self.runtime/'daemon.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            result=self.upgrade('--stop-timeout','0')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('No scripts were replaced',result.stderr)
        self.assertEqual(self.old.read_text(),'oldcontroller')
        self.assertEqual(json.loads((self.runtime/'persistent.json').read_text()),self.saved)

    def test_manual_submission_lock_prevents_replacement(self):
        with (self.repo/'logs/submission.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            result=self.upgrade('--stop-timeout','0')
        self.assertNotEqual(result.returncode,0)
        self.assertIn('No scripts were replaced',result.stderr)
        self.assertEqual(self.old.read_text(),'oldcontroller')


if __name__=='__main__':unittest.main()
