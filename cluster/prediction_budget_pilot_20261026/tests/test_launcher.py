import csv,hashlib,importlib.util,json,os,re,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
HERE=Path(__file__).resolve().parent
BUNDLE=HERE.parent/'bundle'
spec=importlib.util.spec_from_file_location('budget_pilot',BUNDLE/'experiment.py')
ex=importlib.util.module_from_spec(spec);spec.loader.exec_module(ex)
MANIFEST=ex.manifest()

def row_for(task,unfinished=False):
    m,run,index,selection,budget=ex.task_spec(task)
    row=dict(map=m,run=run,seed=1234+10000*index+run,level=0,depth=1,prediction_budget=budget,
             finish_behavior='park',zap='false',rollout_choice='boltzmann',eval_stepcost='true',
             prediction_selection=ex.SELECTION_NAMES[selection],stuck_patience=0,temperature=.0001,
             time_max=1000,n_agents=8,order='[1,2,3,4,5,6,7,8]',fallback_penalty='Inf',tiebreak='first',
             run_elapsed_seconds=1.25,parking_rule='shortest_round_start_v1',
             termination_reason='horizon' if unfinished else 'all_deposited',
             rounds_executed=1000 if unfinished else 18,source_bundle_id=MANIFEST['bundle_id'])
    row.update({'agent_'+str(k):-1 if unfinished and k==8 else 10+k for k in range(1,9)})
    return row

def write_row(task,row):
    p=ex.output_path(task);p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('w',newline='') as f:
        w=csv.DictWriter(f,list(row));w.writeheader();w.writerow(row)

class PilotTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=patch.object(ex,'ROOT',Path(self.temp.name));self.root.start()
        (ex.ROOT/'manifest.json').write_text(json.dumps(MANIFEST))
    def tearDown(self):self.root.stop();self.temp.cleanup()
    def test_canonical_seeds_and_shared_endpoints(self):
        source=(BUNDLE/'src/main.jl').read_text().split('const CANONICAL_MAP_FILES = [',1)[1].split(']',1)[0]
        maps=[s[:-5] for s in re.findall(r'"([^\"]+\.pddl)"',source)]
        self.assertEqual(len(ex.TASKS),16)
        self.assertEqual(len(set(ex.TASKS)),16)
        self.assertEqual(len({ex.output_path(t) for t in range(16)}),16)
        for task in range(16):
            m,run,index,selection,budget=ex.task_spec(task)
            self.assertEqual(maps.index(m)+1,index)
            self.assertEqual(run,1)
            self.assertEqual(row_for(task)['seed'],21235 if m=='no_line_2' else 51235)
            if budget in (0,7):self.assertEqual(selection,'nearest')
        for m,_,_ in ex.CASES:
            self.assertEqual(sum(t[0]==m for t in ex.TASKS),8)
            for budget in (1,2,4):self.assertEqual({t[3] for t in ex.TASKS if t[0]==m and t[4]==budget},{'nearest','queue'})
    def test_complete_horizon_and_wrong_settings(self):
        for task in range(16):
            for unfinished in (False,True):
                write_row(task,row_for(task,unfinished));self.assertIsNotNone(ex.validate_result(task))
        for field,value in [('seed',21236),('depth',2),('prediction_budget',7),
                            ('prediction_selection',ex.SELECTION_NAMES['queue']),('source_bundle_id','wrong')]:
            row=row_for(1);row[field]=value;write_row(1,row)
            with self.subTest(field=field),self.assertRaises(ValueError):ex.validate_result(1)
        row=row_for(1);del row['source_bundle_id'];write_row(1,row)
        self.assertIsNone(ex.validate_result(1))
        self.assertIsNotNone(ex.validate_result(1,require_bundle=False))
    def test_each_condition_uses_its_own_native_process_and_metadata(self):
        calls=[]
        def fake_run(cmd,**kwargs):
            env=kwargs['env'];calls.append((cmd,env))
            task=next(i for i,t in enumerate(ex.TASKS) if t[0]==env['MAPS'] and t[3]==env['PREDICTION_SELECTION'] and t[4]==int(env['PREDICTION_BUDGET']))
            row=row_for(task);del row['source_bundle_id'];write_row(task,row)
            return subprocess.CompletedProcess(cmd,0)
        with patch.object(ex,'verify',return_value=MANIFEST),patch.object(ex.subprocess,'run',side_effect=fake_run):
            for task in range(16):ex.run_task(task);ex.run_task(task)
        self.assertEqual(len(calls),16)
        for task,(cmd,env) in enumerate(calls):
            self.assertEqual(cmd,['julia','--project=src','-t','1','src/main.jl'])
            self.assertEqual((env['LEVEL'],env['DEPTH']),('0','1'))
            self.assertEqual(env['PREDICTION_SELECTION'],ex.TASKS[task][3])
            self.assertEqual(int(env['PREDICTION_BUDGET']),ex.TASKS[task][4])
            self.assertEqual(env['FINISH_BEHAVIOR'],'park')
            self.assertEqual(ex.validate_result(task)['source_bundle_id'],MANIFEST['bundle_id'])
    def test_download_override_does_not_write(self):
        with patch.dict(os.environ,{'BUDGET_RESULTS_ROOT':str(ex.ROOT/'download')}):
            with self.assertRaises(RuntimeError):ex.run_task(0)
            self.assertFalse((ex.ROOT/'download').exists())
    def test_submit_and_retry_skip_active_and_complete(self):
        calls=[];active=[]
        def fake_run(cmd,**kwargs):
            calls.append(cmd)
            if cmd[0]=='squeue':return subprocess.CompletedProcess(cmd,0,'\n'.join(active))
            job=str(1000+len([c for c in calls if c[0]=='sbatch']));active.append(job)
            return subprocess.CompletedProcess(cmd,0,job+'\n')
        with patch.object(ex,'verify',return_value=MANIFEST),patch.object(ex.subprocess,'run',side_effect=fake_run):
            ex.submit();ex.submit()
            self.assertEqual(len([c for c in calls if c[0]=='sbatch']),1)
            write_row(0,row_for(0));active.clear();ex.submit(walltime='02:00:00')
        batches=[c for c in calls if c[0]=='sbatch']
        self.assertIn('--array='+','.join(map(str,range(16)))+'%8',batches[0])
        self.assertIn('--array='+','.join(map(str,range(1,16)))+'%8',batches[1])
        self.assertIn('--time=02:00:00',batches[1])
    def test_source_tampering_rejected(self):
        f=ex.ROOT/'example';f.write_text('old')
        hashes={'example':hashlib.sha256(f.read_bytes()).hexdigest()}
        data={'sha256':hashes,'bundle_id':hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()}
        (ex.ROOT/'manifest.json').write_text(json.dumps(data));ex.verify()
        f.write_text('changed')
        with self.assertRaises(RuntimeError):ex.verify()

if __name__=='__main__':unittest.main()
