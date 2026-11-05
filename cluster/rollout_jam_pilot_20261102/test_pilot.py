import csv,importlib.util,json,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from build_bundle import build

REPO=Path('/Users/lie-panis/Library/CloudStorage/Dropbox/1. Research projects/2. Ongoing/Cutting the line/1. Code - worktrees/model-validation')

def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path);obj=importlib.util.module_from_spec(spec)
    sys.modules[name]=obj;spec.loader.exec_module(obj);return obj

class PilotChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(prefix='lines-jam-tests-',dir='/tmp')
        cls.root=Path(cls.tmp.name)/'bundle';cls.manifest=build(REPO,cls.root)
        cls.C=module('campaign',cls.root/'campaign.py');cls.E=module('experiment',cls.root/'experiment.py')
        cls.F=module('jam_feeder',cls.root/'feeder.py')
    @classmethod
    def tearDownClass(cls):cls.tmp.cleanup()
    def fixture(self,identifier):
        ci,j,_=self.C.decode(identifier);c,case=self.C.CONDITIONS[ci],self.C.CASES[j]
        return dict(map=case['map'],run=str(case['run']),seed=str(case['seed']),level=str(c['level']),depth='2',
            prediction_budget='7',finish_behavior=c['finish'],zap='false',parking_rule='shortest_round_start_v1' if c['finish']=='park' else 'none',
            stuck_patience='0',temperature='.0001',prediction_selection='nearest_predecessors_manhattan_v1',fallback_penalty='Inf',
            eval_stepcost='true',rollout_choice='boltzmann',tiebreak='first',order='[1,2,3,4,5,6,7,8]',time_max='1000',n_agents='8',
            decision_diagnostics='actual_policy_view_v1',run_elapsed_seconds='1.0',termination_reason='all_deposited',rounds_executed='8',
            source_bundle_id=self.manifest['bundle_id'],condition_id=c['id'],campaign_cell=str(identifier),
            **{f'agent_{k}':str(k) for k in range(1,9)})
    def write(self,identifier,row,base):
        path=self.C.output_path(identifier,base);path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('w',newline='') as f:
            w=csv.DictWriter(f,list(row));w.writeheader();w.writerow(row)
        return path
    def test_54_unique_cells_and_paths(self):
        ids=[self.C.cell(ci,j) for ci in range(6) for j in range(9)]
        self.assertEqual(ids,list(range(54)));self.assertEqual(len({self.C.output_path(x) for x in ids}),54)
        self.assertEqual(sum(c['reuse']*9 for c in self.C.CONDITIONS),18)
        self.assertEqual(self.C.CASES[self.C.MAPS.index('no_line_3_run4')]['seed'],31238)
        self.assertEqual(self.C.CASES[self.C.MAPS.index('9esque_run2')]['seed'],91236)
    def test_original_source_and_all_references_validate(self):
        self.assertEqual(self.E.verify()['bundle_id'],self.manifest['bundle_id'])
        reused=[i for i in range(54) if self.C.CONDITIONS[self.C.decode(i)[0]]['reuse']]
        self.assertEqual(len(reused),18)
        for i in reused:self.assertEqual(self.E.validate(i)['result_origin'],'reused_verified_parking')
        self.assertTrue(any(int(self.E.validate(i)['agent_2'])==-1 for i in reused))
    def test_completed_and_horizon_outputs_are_different_from_missing(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as t:
            base=Path(t);r=self.fixture(0)
            self.assertIsNone(self.E.validate(0,base))
            self.write(0,r,base);self.assertIsNotNone(self.E.validate(0,base))
            r.update(agent_8='-1',termination_reason='horizon',rounds_executed='1000')
            self.write(0,r,base);self.assertEqual(self.E.validate(0,base)['agent_8'],'-1')
            r['rounds_executed']='20';self.write(0,r,base)
            with self.assertRaises(ValueError):self.E.validate(0,base)
    def test_bad_settings_and_source_are_rejected(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as t:
            for field,value in [('level','1'),('seed','123'),('source_bundle_id','wrong'),('finish_behavior','park')]:
                row=self.fixture(0);row[field]=value;self.write(0,row,Path(t))
                with self.assertRaises(ValueError):self.E.validate(0,Path(t))
    def test_all_fresh_arms_validate_including_level7(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as t:
            for ci in [0,2,4,5]:
                identifier=self.C.cell(ci,0);row=self.fixture(identifier)
                self.write(identifier,row,Path(t));result=self.E.validate(identifier,Path(t))
                self.assertEqual(int(result['level']),self.C.CONDITIONS[ci]['level'])
                self.assertEqual(result['finish_behavior'],self.C.CONDITIONS[ci]['finish'])
    def test_pilot_gate_and_resources(self):
        for ci in range(6):
            self.assertEqual([self.C.CASES[self.C.decode(x)[1]]['id'] for x in self.C.pilot_cells(ci)],['no_line_3_run4','yes_line_F_run4'])
        self.assertEqual(self.F.resource_limits(self.C.CONDITIONS[0],1),('04:00:00',16))
        self.assertEqual(self.F.resource_limits(self.C.CONDITIONS[4],1),('08:00:00',16))
        self.assertEqual(self.F.selected_phase({i:None for i in range(54)}),None)
    def test_references_seed_the_feeder_index(self):
        args=self.F.parser().parse_args(['run','--once'])
        feeder=self.F.Feeder(args);invalid=feeder.refresh([],full=True)
        self.assertEqual(invalid,{});self.assertEqual(len(feeder.done),18)
        self.assertEqual(self.F.selected_phase(feeder.done),1)
        self.assertEqual(args.array_concurrency,2);self.assertEqual(args.max_active_conditions,4)
        feeder.db.close()
    def test_worker_never_reruns_valid_reference(self):
        identifier=self.C.cell(1,0)
        with patch.object(self.E.subprocess,'run') as run:self.E.run_cell(identifier);run.assert_not_called()
    def test_source_tampering_fails_closed(self):
        path=self.root/'src/maps/no_line_1.pddl';original=path.read_bytes()
        try:
            path.write_bytes(original+b'\n')
            with self.assertRaises(ValueError):self.E.verify()
        finally:path.write_bytes(original)
    def test_active_arrays_are_not_submitted_twice(self):
        args=self.F.parser().parse_args(['run','--once']);feeder=self.F.Feeder(args)
        feeder.refresh([],full=True);calls=[]
        def fake_command(command,timeout=90):
            self.assertEqual(command[0],'sbatch');calls.append(command)
            return subprocess.CompletedProcess(command,0,str(9000+len(calls))+'\n','')
        feeder.queue=lambda:[]
        with patch.object(self.F,'command',side_effect=fake_command):feeder.cycle()
        self.assertEqual(len(calls),4)
        accepted=feeder.batches();self.assertTrue(all(len(b['cells'])==2 for b in accepted))
        self.assertTrue(all(not self.C.CONDITIONS[self.C.decode(x)[0]]['reuse'] for b in accepted for x in b['cells']))
        feeder.queue=lambda:[dict(job=b['jobid'],index=i,name=b['name'],state='PENDING') for b in accepted for i in range(len(b['cells']))]
        with patch.object(self.F,'command',side_effect=fake_command):feeder.cycle()
        self.assertEqual(len(calls),4)
        self.assertEqual(feeder.status['complete'],18)
        feeder.db.close()
    def test_shell_script_valid(self):
        subprocess.run(['bash','-n',str(self.root/'run_campaign.sbatch')],check=True)

if __name__=='__main__':unittest.main()
