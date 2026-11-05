import csv,hashlib,importlib.util,json,os,re,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
BUNDLE=HERE.parent/'bundle'
spec=importlib.util.spec_from_file_location('rollout_experiment',BUNDLE/'experiment.py')
ex=importlib.util.module_from_spec(spec);spec.loader.exec_module(ex)
REAL_MANIFEST=ex.manifest()

def row_for(task,unfinished=False):
    m,run,index,finish=ex.task_spec(task)
    row=dict(map=m,run=run,seed=1234+10000*index+run,level=0,depth=2,prediction_budget=7,
             finish_behavior=finish,zap='false',rollout_choice='boltzmann',eval_stepcost='true',
             prediction_selection='nearest_predecessors_manhattan_v1',stuck_patience=0,
             temperature=.0001,time_max=1000,n_agents=8,order='[1,2,3,4,5,6,7,8]',
             fallback_penalty='Inf',tiebreak='first',run_elapsed_seconds=1.25,
             parking_rule='shortest_round_start_v1' if finish=='park' else 'none',
             termination_reason='horizon' if unfinished else 'all_deposited',
             rounds_executed=1000 if unfinished else 18,source_bundle_id=REAL_MANIFEST['bundle_id'])
    row.update({'agent_'+str(k):-1 if unfinished and k==8 else 10+k for k in range(1,9)})
    return row

def write_row(task,row):
    p=ex.output_path(task);p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(row));w.writeheader();w.writerow(row)

class PilotTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=patch.object(ex,'ROOT',Path(self.temp.name));self.root.start()
        (ex.ROOT/'manifest.json').write_text(json.dumps(REAL_MANIFEST))
    def tearDown(self):self.root.stop();self.temp.cleanup()
    def test_exact_cases_match_native_map_order(self):
        source=(BUNDLE/'src/main.jl').read_text().split('const CANONICAL_MAP_FILES = [',1)[1].split(']',1)[0]
        maps=[s.removesuffix('.pddl') for s in re.findall(r'"([^\"]+\.pddl)"',source)]
        self.assertEqual(len(ex.TASKS),6)
        self.assertEqual(len(set(ex.TASKS)),6)
        self.assertEqual(ex.task_spec(0),('new_maybe_6',50,19,'ghost'))
        for task in range(6):
            m,run,index,finish=ex.task_spec(task)
            self.assertEqual(maps.index(m)+1,index)
            self.assertEqual(finish,'ghost' if task%2==0 else 'park')
            self.assertIn('_run'+str(run-1),str(ex.output_path(task)))
        self.assertEqual(row_for(0)['seed'],191284)
        self.assertEqual(row_for(2)['seed'],51235)
        self.assertEqual(row_for(4)['seed'],181235)
        with self.assertRaises(ValueError):ex.task_spec(6)
    def test_valid_complete_and_horizon_are_both_retained(self):
        for task in range(6):
            for unfinished in (False,True):
                write_row(task,row_for(task,unfinished))
                self.assertIsNotNone(ex.validate_result(task))
    def test_settings_source_and_truncation(self):
        self.assertIsNone(ex.validate_result(0))
        for field,value in [('seed',191235),('run',49),('prediction_budget',6),('depth',1),
                            ('finish_behavior','park'),('rollout_choice','legacy_argmax'),
                            ('source_bundle_id','wrong'),('eval_stepcost','false')]:
            r=row_for(0);r[field]=value;write_row(0,r)
            with self.subTest(field=field),self.assertRaises(ValueError):ex.validate_result(0)
        r=row_for(0);del r['source_bundle_id'];write_row(0,r)
        self.assertIsNone(ex.validate_result(0))
        self.assertIsNotNone(ex.validate_result(0,require_bundle=False))
        ex.output_path(0).write_text('run,agent_1\n')
        self.assertIsNone(ex.validate_result(0))
    def test_six_independent_processes_and_idempotent_run(self):
        calls=[]
        def fake_run(cmd,**kwargs):
            env=kwargs['env'];calls.append((cmd,env))
            task=next(t for t in range(6) if ex.task_spec(t)[0]==env['MAPS'] and ex.task_spec(t)[3]==env['FINISH_BEHAVIOR'])
            r=row_for(task);del r['source_bundle_id'];write_row(task,r)
            return subprocess.CompletedProcess(cmd,0)
        with patch.object(ex,'verify',return_value=REAL_MANIFEST),patch.object(ex.subprocess,'run',side_effect=fake_run):
            for task in range(6):ex.run_task(task);ex.run_task(task)
        self.assertEqual(len(calls),6)
        for task,(cmd,env) in enumerate(calls):
            self.assertEqual(cmd,['julia','--project=src','-t','1','src/main.jl'])
            self.assertEqual(env['RUN_OFFSET'],'49' if task<2 else '0')
            self.assertEqual((env['LEVEL'],env['DEPTH'],env['PREDICTION_BUDGET']),('0','2','7'))
            self.assertEqual(env['ROLLOUT_CHOICE'],'boltzmann')
            self.assertEqual(env['EVAL_STEPCOST'],'true')
            self.assertEqual(env['STUCK_PATIENCE'],'0')
            self.assertEqual(env['TRAJECTORY_LEVEL'],'summary')
            self.assertEqual(ex.validate_result(task)['source_bundle_id'],REAL_MANIFEST['bundle_id'])
    def test_download_override_is_read_only(self):
        with patch.dict(os.environ,{'ROLLOUT_RESULTS_ROOT':str(ex.ROOT/'download')}):
            with self.assertRaises(RuntimeError):ex.run_task(0)
            self.assertFalse((ex.ROOT/'download').exists())
    def test_submit_no_duplicates_and_retry_missing(self):
        calls=[];active=[]
        def fake_run(cmd,**kwargs):
            calls.append(cmd)
            if cmd[0]=='squeue':return subprocess.CompletedProcess(cmd,0,'\n'.join(active))
            job=str(1000+len([c for c in calls if c[0]=='sbatch']));active.append(job)
            return subprocess.CompletedProcess(cmd,0,job+'\n')
        with patch.object(ex,'verify',return_value=REAL_MANIFEST),patch.object(ex.subprocess,'run',side_effect=fake_run):
            ex.submit();ex.submit()
            self.assertEqual(len([c for c in calls if c[0]=='sbatch']),1)
            write_row(0,row_for(0));active.clear()
            ex.submit(walltime='04:00:00')
        batches=[c for c in calls if c[0]=='sbatch']
        self.assertIn('--array=0,1,2,3,4,5%6',batches[0])
        self.assertIn('--array=1,2,3,4,5%6',batches[1])
        self.assertIn('--time=04:00:00',batches[1])
    def test_rejected_submission_does_not_claim_job_or_lose_work(self):
        def fake_run(cmd,**kwargs):
            if cmd[0]=='squeue':return subprocess.CompletedProcess(cmd,0,'')
            raise subprocess.CalledProcessError(1,cmd,stderr='QOSMaxSubmitJobPerUserLimit')
        with patch.object(ex,'verify',return_value=REAL_MANIFEST),patch.object(ex.subprocess,'run',side_effect=fake_run):
            with self.assertRaises(subprocess.CalledProcessError):ex.submit()
        self.assertFalse((ex.ROOT/'logs/submissions.json').exists())
    def test_manifest_identity_and_source_tampering(self):
        f=ex.ROOT/'example.txt';f.write_text('frozen')
        hashes={'example.txt':hashlib.sha256(f.read_bytes()).hexdigest()}
        data={'sha256':hashes,'bundle_id':hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()}
        (ex.ROOT/'manifest.json').write_text(json.dumps(data));ex.verify()
        f.write_text('changed')
        with self.assertRaises(RuntimeError):ex.verify()

if __name__=='__main__':unittest.main()
