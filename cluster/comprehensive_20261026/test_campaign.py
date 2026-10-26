import argparse,csv,importlib,json,os,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'bundle'))
import campaign as C,experiment as E,feeder as F

class CampaignTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)/'bundle'
        shutil.copytree(HERE/'bundle',self.root,ignore=shutil.ignore_patterns('logs','data','__pycache__'))
        self.patches=[patch.object(C,'ROOT',self.root),patch.object(E,'ROOT',self.root),
                      patch.object(F,'ROOT',self.root),patch.object(F,'LOGS',self.root/'logs')]
        for p in self.patches:p.start()
        self.addCleanup(self.tmp.cleanup)
        for p in self.patches:self.addCleanup(p.stop)

    def row(self,cell,failed=False,stamp=True):
        ci,mi,ri=C.decode(cell);c=C.CONDITIONS[ci]
        r=dict(map=C.MAPS[mi],run=str(ri+1),seed=str(C.seed(mi,ri)),level=str(c['level']),depth=str(c['depth']),
            prediction_budget=str(c['budget']),prediction_selection=C.SELECTION[c['selector']],finish_behavior='park',zap='false',
            parking_rule='shortest_round_start_v1',stuck_patience='0',temperature='.0001',fallback_penalty='inf',eval_stepcost='true',
            rollout_choice='boltzmann',tiebreak='first',order='[1,2,3,4,5,6,7,8]',time_max='1000',n_agents='8',
            decision_diagnostics='actual_policy_view_v1',run_elapsed_seconds='12.5',
            termination_reason='horizon' if failed else 'all_deposited',rounds_executed='1000' if failed else '20')
        r.update({'agent_%d'%k:str(-1 if failed and k==8 else 20) for k in range(1,9)})
        if stamp:r.update(source_bundle_id=E.manifest()['bundle_id'],campaign_cell=str(cell),condition_id=c['id'])
        return r

    def save_row(self,cell,row):
        p=C.output_path(cell);p.parent.mkdir(parents=True,exist_ok=True)
        with p.open('w',newline='') as f:
            w=csv.DictWriter(f,list(row));w.writeheader();w.writerow(row)

    def feeder(self,**kwargs):
        args=F.parser().parse_args(['run','--once'])
        for k,v in kwargs.items():setattr(args,k,v)
        f=F.Feeder(args);self.addCleanup(f.db.close);return f

    def test_catalogue_and_all_cells(self):
        self.assertEqual(len(C.CONDITIONS),119);self.assertEqual(C.EXPECTED,66640)
        for identifier in range(C.EXPECTED):self.assertEqual(C.cell(*C.decode(identifier)),identifier)
        self.assertEqual(C.seed(1,0),21235);self.assertEqual(C.seed(4,19),51254)
        self.assertEqual(len({C.output_path(i) for i in range(C.EXPECTED)}),C.EXPECTED)
        aliases=[a for c in C.CONDITIONS for a in c['aliases']]
        self.assertEqual(len(aliases),len(set(aliases)))
        self.assertEqual(sum(c['depth']==2 for c in C.CONDITIONS),27)

    def test_balanced_seed_gates(self):
        done={x:None for ci in range(119) for x in C.phase_cells(ci,5)}
        self.assertEqual(F.selected_phase({}),5);self.assertEqual(F.selected_phase(done),10)
        done.update({x:None for ci in range(119) for x in C.phase_cells(ci,10)})
        self.assertEqual(F.selected_phase(done),20)
        done.update({x:None for ci in range(119) for x in C.phase_cells(ci,20)})
        self.assertIsNone(F.selected_phase(done))

    def test_horizon_is_valid_and_missing_unknown(self):
        self.assertIsNone(E.validate(0))
        self.save_row(0,self.row(0,failed=True));r=E.validate(0)
        self.assertEqual(r['termination_reason'],'horizon')
        self.save_row(1,self.row(1,stamp=False));self.assertIsNone(E.validate(1))
        self.save_row(2,dict(self.row(2),seed='999'))
        with self.assertRaises(ValueError):E.validate(2)

    def test_manifest_tampering(self):
        E.verify();p=self.root/'src/parking.jl';p.write_text(p.read_text()+'\n# changed\n')
        with self.assertRaisesRegex(ValueError,'Frozen bundle changed'):E.verify()

    def test_worker_metadata_and_no_per_run_source_copy(self):
        def fake_run(args,**kw):
            self.assertEqual(kw['env']['WRITE_SNAPSHOT'],'false')
            self.assertEqual(kw['env']['RUN_OFFSET'],'0')
            self.save_row(0,self.row(0,failed=True,stamp=False))
            return subprocess.CompletedProcess(args,0)
        with patch.object(E.subprocess,'run',side_effect=fake_run):E.run_cell(0)
        self.assertEqual(E.validate(0)['condition_id'],'L0')
        self.assertFalse((C.output_path(0).parent/'run_info/source').exists())
        with patch.object(E.subprocess,'run',side_effect=AssertionError('duplicate')):E.run_cell(0)

    def test_pilots_and_no_duplicate_submissions(self):
        f=self.feeder(max_active_conditions=2);jobs=[]
        def fake(args,timeout=90):
            if args[0]=='squeue':
                lines=[]
                for b in jobs:
                    lines += ['%s|%d|%s|PENDING'%(b['jobid'],i,b['name']) for i in range(len(b['cells']))]
                return subprocess.CompletedProcess(args,0,'\n'.join(lines),'')
            if args[0]=='sbatch':return subprocess.CompletedProcess(args,0,str(100+len(jobs))+'\n','')
            raise AssertionError(args)
        original=f.submit
        def submit(*a):
            b=original(*a);jobs.append(b);return b
        with patch.object(F,'command',side_effect=fake),patch.object(f,'submit',side_effect=submit):
            f.cycle();self.assertEqual(len(jobs),2)
            for b in jobs:self.assertEqual(b['cells'],C.pilot_cells(b['condition']))
            f.cycle();self.assertEqual(len(jobs),2)
        self.assertEqual(f.status['outstanding'],4)

    def test_foreign_jobs_and_quota_backoff(self):
        f=self.feeder(max_outstanding=400)
        def fake(args,timeout=90):
            if args[0]=='squeue':return subprocess.CompletedProcess(args,0,'\n'.join('%d|0|foreign|PENDING'%i for i in range(399)),'')
            if args[0]=='sbatch':
                self.assertIn('--array=0-0%4',args)
                return subprocess.CompletedProcess(args,1,'','QOSMaxSubmitJobPerUserLimit')
            raise AssertionError(args)
        with patch.object(F,'command',side_effect=fake):f.cycle()
        self.assertEqual(f.batch_size,8)
        self.assertTrue(all(b['status']=='rejected' for b in f.batches()))

    def test_known_and_unknown_accounting_protection(self):
        f=self.feeder();b=dict(nonce='a',bundle_id=E.manifest()['bundle_id'],condition=0,cells=C.pilot_cells(0),
            name='test',created_utc=E.now(),status='accepted',jobid='123')
        f.save_batch(b)
        with patch.object(F,'command',return_value=subprocess.CompletedProcess([],0,'','')):
            blocked,waiting,active,retry,attempts=f.inspect_attempts([b],[])
        self.assertEqual(waiting,set(b['cells']));self.assertFalse(blocked)
        text='123_0|test|TIMEOUT|0:0|\n123_1|test|FAILED|1:0|\n'
        with patch.object(F,'command',return_value=subprocess.CompletedProcess([],0,text,'')):
            blocked,waiting,active,retry,attempts=f.inspect_attempts([b],[])
        self.assertIn(b['cells'][0],retry);self.assertIn(0,blocked)
        self.assertEqual(F.resource_limits(C.CONDITIONS[0],2),('12:00:00',32))

    def test_uncertain_submission_never_blindly_retried(self):
        f=self.feeder();b=dict(nonce='uncertain',bundle_id=E.manifest()['bundle_id'],condition=0,cells=C.pilot_cells(0),
            name='unique',created_utc=E.now(),status='uncertain')
        f.save_batch(b)
        with patch.object(F,'command',return_value=subprocess.CompletedProcess([],0,'','')):
            self.assertFalse(f.reconcile_intents([b],[]))
        self.assertTrue(f.reconcile_intents([b],[dict(job='456',index=0,name='unique',state='PENDING')]))
        self.assertEqual(b['jobid'],'456');self.assertEqual(b['status'],'accepted')

    def test_incremental_index_and_reindex(self):
        f=self.feeder();self.save_row(0,self.row(0,failed=True))
        b=dict(status='accepted',cells=[0]);self.assertFalse(f.refresh([b]))
        self.assertEqual(f.done[0][0],1)
        C.output_path(0).unlink();f.refresh([],full=True);self.assertNotIn(0,f.done)

    def test_slurm_array_parser(self):
        q=F.queue_rows('123|4|name|RUNNING\n')
        self.assertEqual(q[0]['index'],4)
        a=F.accounting_rows('123_4|name|OUT_OF_MEMORY|0:125|\n123|name|COMPLETED|0:0|\n')
        self.assertEqual(len(a),1);self.assertEqual(a[0]['state'],'OUT_OF_MEMORY')

if __name__=='__main__':unittest.main()
