"""Run the actual new Bash launcher with mocked Julia and module commands."""
import csv
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

HERE=Path(__file__).resolve().parent


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='lines-launcher-')
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.repo=self.root/'repo'; self.repo.mkdir()
        self.bin=self.root/'bin';self.bin.mkdir()
        self.capture=self.root/'called.json'
        scripts={
            'git': '#!/bin/bash\nif [[ "$*" == *rev-parse* ]];then echo 2622435;fi\n',
            'module':'#!/bin/bash\nexit 0\n',
            'flock':'#!/bin/bash\nexit 0\n',
            'julia':'''#!/usr/bin/env python3
import json,os
from pathlib import Path
Path(os.environ['LAUNCHER_CAPTURE']).write_text(json.dumps({k:os.environ[k] for k in ['MAPS','RUNS','RUN_OFFSET','LEVEL','DEPTH','TAG','ZAP','TEMPERATURE','RUN_LABEL','ORDER']}))
'''}
        for name, text in scripts.items():
            p=self.bin/name;p.write_text(text);p.chmod(0o755)
        self.env=dict(os.environ,PATH=str(self.bin)+os.pathsep+os.environ['PATH'],
                      REPO=str(self.repo),TAG='L1h_ghost_2622435_20261023',LEVEL='0',DEPTH='1',
                      RUN_OFFSET='0',LAUNCHER_CAPTURE=str(self.capture))

    def launch(self,cell,**env):
        return subprocess.run(['bash',str(HERE/'run_heuristic_sweep_20261024.sbatch')],
             env=dict(self.env,SLURM_ARRAY_TASK_ID=str(cell),**env),capture_output=True,text=True)

    def test_old_and_new_boundary_ids(self):
        for cell,m,r in [(0,'no_line_1',0),(139,'yes_line_F',4),(140,'no_line_1',5),(275,'yes_line_F',5),(279,'yes_line_F',9)]:
            result=self.launch(cell)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            data=json.loads(self.capture.read_text())
            self.assertEqual((data['MAPS'],int(data['RUN_OFFSET'])),(m,r))
            self.assertEqual(data['RUN_LABEL'],f'L1h_ghost_2622435_20261023/{m}_run{r}')
            self.assertEqual((data['LEVEL'],data['DEPTH'],data['RUNS'],data['ZAP']),('0','1','1','false'))

    def test_invalid_cell_and_double_offset_fail_before_julia(self):
        for cell in [-1,280,'abc']:
            self.assertNotEqual(self.launch(cell).returncode,0)
        self.assertNotEqual(self.launch(140,RUN_OFFSET='5').returncode,0)
        self.assertFalse(self.capture.exists())

    def test_valid_existing_extension_failure_skips_julia(self):
        p=self.repo/'data/simulations/L1h_ghost_2622435_20261023/no_line_1_run5/raw/no_line_1.csv'
        p.parent.mkdir(parents=True)
        row=dict(map='no_line_1',run=6,seed=11240,level=0,depth=1,n_agents=8,time_max=1000,
                 zap='false',temperature=.0001,order='[1,2,3,4,5,6,7,8]',stuck_patience='3',
                 fallback_penalty='inf',eval_stepcost='false',tiebreak='first',run_elapsed_seconds=80)
        row.update({f'agent_{i}':-1 for i in range(1,9)})
        with p.open('w')as f:
            writer=csv.DictWriter(f,fieldnames=list(row));writer.writeheader();writer.writerow(row)
        result=self.launch(140)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('SKIP validated result',result.stdout)
        self.assertFalse(self.capture.exists())


if __name__=='__main__':unittest.main()
