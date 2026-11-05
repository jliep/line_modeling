import csv,importlib.util,json,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from build_bundle import build,PARENT,sha

REPO=Path('/Users/lie-panis/Library/CloudStorage/Dropbox/1. Research projects/2. Ongoing/Cutting the line/1. Code - worktrees/model-validation')

def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path);obj=importlib.util.module_from_spec(spec)
    sys.modules[name]=obj;spec.loader.exec_module(obj);return obj

class TemperatureChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(prefix='lines-temperature-tests-',dir='/tmp')
        cls.root=Path(cls.tmp.name)/'bundle';cls.manifest=build(REPO,cls.root)
        cls.C=module('campaign',cls.root/'campaign.py');cls.E=module('experiment',cls.root/'experiment.py')
        cls.F=module('temperature_feeder',cls.root/'feeder.py')
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def fixture(self,identifier):
        ci,j,_=self.C.decode(identifier);c,case=self.C.CONDITIONS[ci],self.C.CASES[j]
        return dict(map=case['map'],run=str(case['run']),seed=str(case['seed']),level=str(c['level']),depth=str(c['depth']),
            prediction_budget=str(c['budget']),finish_behavior='park',zap='false',parking_rule='shortest_round_start_v1',
            stuck_patience='0',temperature=str(c['temperature']),prediction_selection='nearest_predecessors_manhattan_v1',fallback_penalty='Inf',
            eval_stepcost='true',rollout_choice='boltzmann',tiebreak='first',order='[1,2,3,4,5,6,7,8]',time_max='1000',n_agents='8',
            decision_diagnostics='actual_policy_view_v1',run_elapsed_seconds='1.0',termination_reason='all_deposited',rounds_executed='8',
            source_bundle_id=self.manifest['bundle_id'],condition_id=c['id'],campaign_cell=str(identifier),
            **{f'agent_{k}':str(k) for k in range(1,9)})
    def write(self,identifier,row,base=None):
        path=self.C.output_path(identifier,base);path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('w',newline='') as f:
            w=csv.DictWriter(f,list(row));w.writeheader();w.writerow(row)
        return path
    def test_unique_complete_design_and_matching_seed_identity(self):
        ids=[self.C.cell(ci,j) for ci in range(9) for j in range(24)]
        self.assertEqual(ids,list(range(216)));self.assertEqual(len({self.C.output_path(i) for i in ids}),216)
        self.assertEqual(sum(c['reuse']*24 for c in self.C.CONDITIONS),72)
        self.assertEqual({c['temperature'] for c in self.C.CONDITIONS},{.0001,.2,.5})
        self.assertEqual({c['model'] for c in self.C.CONDITIONS},{'L0','H1','R1'})
        self.assertEqual({c['run'] for c in self.C.CASES},{1,2,3,4})
        self.assertEqual(self.C.CASES[self.C.MAPS.index('no_line_3_run4')]['seed'],31238)
        self.assertEqual(self.C.CASES[self.C.MAPS.index('yes_line_F_run4')]['seed'],281238)
    def test_frozen_source_is_identical_to_parent_and_72_references_validate(self):
        m=self.E.verify();parent=json.loads((REPO/'cluster/comprehensive_20261026/bundle/manifest.json').read_text())
        for name,digest in parent['sha256'].items():
            if name.startswith('src/'):self.assertEqual(m['sha256'][name],digest)
        for i in range(216):
            if self.C.CONDITIONS[self.C.decode(i)[0]]['reuse']:
                row=self.E.validate(i);self.assertEqual(row['source_bundle_id'],PARENT)
                self.assertEqual(row['result_origin'],'reused_verified_low_temperature')
    def test_missing_horizon_and_invalid_horizon_are_distinguished(self):
        i=self.C.cell(1,0)
        with tempfile.TemporaryDirectory(dir='/tmp') as temp:
            base=Path(temp);self.assertIsNone(self.E.validate(i,base));r=self.fixture(i)
            self.write(i,r,base);self.assertIsNotNone(self.E.validate(i,base))
            r.update(agent_8='-1',termination_reason='horizon',rounds_executed='1000');self.write(i,r,base)
            self.assertEqual(self.E.validate(i,base)['agent_8'],'-1')
            r['rounds_executed']='3';self.write(i,r,base)
            with self.assertRaises(ValueError):self.E.validate(i,base)
    def test_wrong_temperature_reasoning_and_receipt_rejected(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temp:
            i=self.C.cell(1,0)
            for field,bad in [('temperature','.0001'),('prediction_budget','7'),('depth','2'),('seed','1'),('source_bundle_id','bad'),('campaign_cell','99')]:
                r=self.fixture(i);r[field]=bad;self.write(i,r,Path(temp))
                with self.assertRaises(ValueError):self.E.validate(i,Path(temp))
    def test_all_six_fresh_conditions_validate_with_correct_depth(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temp:
            for ci in [1,2,4,5,7,8]:
                i=self.C.cell(ci,0);r=self.fixture(i);self.write(i,r,Path(temp));self.assertIsNotNone(self.E.validate(i,Path(temp)))
    def test_control_and_hard_case_gates_and_low_concurrency(self):
        for ci in range(9):
            self.assertEqual([self.C.CASES[self.C.decode(i)[1]]['id'] for i in self.C.pilot_cells(ci)],['no_line_1_run1','yes_line_F_run4'])
        args=self.F.parser().parse_args(['run']);self.assertEqual(args.max_active_conditions,2);self.assertEqual(args.array_concurrency,1)
        self.assertEqual(self.F.resource_limits(self.C.CONDITIONS[1],1),('02:00:00',16))
        self.assertEqual(self.F.resource_limits(self.C.CONDITIONS[7],1),('04:00:00',16))
        self.assertIsNone(self.F.selected_phase({i:None for i in range(216)}))
    def test_reference_index_and_no_duplicate_active_arrays(self):
        f=self.F.Feeder(self.F.parser().parse_args(['run','--once']));self.assertEqual(f.refresh([],full=True),{})
        self.assertEqual(len(f.done),72);calls=[]
        def command(args,timeout=90):
            self.assertEqual(args[0],'sbatch');calls.append(args);return subprocess.CompletedProcess(args,0,str(9000+len(calls))+'\n','')
        f.queue=lambda:[]
        with patch.object(self.F,'command',side_effect=command):f.cycle()
        self.assertEqual(len(calls),2);batches=f.batches();self.assertTrue(all(len(b['cells'])==2 for b in batches))
        self.assertTrue(all(not self.C.CONDITIONS[self.C.decode(i)[0]]['reuse'] for b in batches for i in b['cells']))
        f.queue=lambda:[dict(job=b['jobid'],index=j,name=b['name'],state='PENDING') for b in batches for j in range(len(b['cells']))]
        with patch.object(self.F,'command',side_effect=command):f.cycle()
        self.assertEqual(len(calls),2);f.db.close()
    def test_reference_is_never_rerun(self):
        with patch.object(self.E.subprocess,'run') as run:self.E.run_cell(self.C.cell(0,0));run.assert_not_called()
    def test_source_tampering_and_baseline_tampering_fail_closed(self):
        for path in [self.root/'src/maps/no_line_1.pddl',self.C.output_path(self.C.cell(0,0))]:
            original=path.read_bytes()
            try:
                path.write_bytes(original+b'\n')
                with self.assertRaises(ValueError):self.E.verify()
            finally:path.write_bytes(original)
    def test_payload_identity_is_reproducible(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as temp:
            m=build(REPO,Path(temp)/'bundle');self.assertEqual(m['bundle_id'],self.manifest['bundle_id'])
    def test_worker_passes_temperature_depth_budget_and_preserves_source(self):
        for ci in [1,2,4,5,7,8]:
            i=self.C.cell(ci,0);condition=self.C.CONDITIONS[ci];r=self.fixture(i);path=self.C.output_path(i)
            def runner(args,**kwargs):
                env=kwargs['env'];self.assertEqual(float(env['TEMPERATURE']),condition['temperature'])
                self.assertEqual(int(env['DEPTH']),condition['depth']);self.assertEqual(int(env['PREDICTION_BUDGET']),condition['budget'])
                self.assertEqual(env['FINISH_BEHAVIOR'],'park');self.assertEqual(env['STUCK_PATIENCE'],'0')
                self.write(i,r);return subprocess.CompletedProcess(args,0)
            try:
                with patch.object(self.E.subprocess,'run',side_effect=runner):self.E.run_cell(i)
                result=self.E.validate(i);self.assertEqual(result['parent_source_bundle_id'],PARENT)
            finally:
                if path.exists():path.unlink()
    def test_sbatch_script_valid(self):subprocess.run(['bash','-n',str(self.root/'run_campaign.sbatch')],check=True)

if __name__=='__main__':unittest.main()
