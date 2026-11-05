import csv
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from build_bundle import build,PARENT
from upload_and_start import remote_path

REPO=Path('/Users/lie-panis/Library/CloudStorage/Dropbox/1. Research projects/2. Ongoing/Cutting the line/1. Code - worktrees/model-validation')


def module(name,path,aliases=()):
    spec=importlib.util.spec_from_file_location(name,path)
    value=importlib.util.module_from_spec(spec)
    old={key:sys.modules.get(key) for key in aliases}
    try:
        for key in aliases:sys.modules[key]=value
        spec.loader.exec_module(value)
    finally:
        for key,past in old.items():
            if past is None:sys.modules.pop(key,None)
            else:sys.modules[key]=past
    return value


def load(root):
    C=module('test_temperature_catalogue',root/'campaign.py')
    with patch.dict(sys.modules,{'campaign':C}):
        E=module('test_temperature_worker',root/'experiment.py')
        with patch.dict(sys.modules,{'experiment':E}):
            F=module('test_temperature_feeder',root/'feeder.py')
    return C,E,F


class TemperatureKit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.folder=Path(cls.temp.name)
        cls.manifests={}
        for profile in ['main-t02','t01-jams']:
            cls.manifests[profile]=build(REPO,cls.folder/profile,profile)
        cls.addClassCleanup(cls.temp.cleanup)

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/'bundle'
        shutil.copytree(self.folder/'main-t02',self.root)
        self.C,self.E,self.F=load(self.root)

    def feeder(self,C=None,E=None,F=None):
        F=F or self.F
        args=F.parser().parse_args(['run','--once'])
        f=F.Feeder(args)
        self.addCleanup(f.db.close)
        return f

    def write(self,identifier,row):
        path=self.C.output_path(identifier);path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('w',newline='') as out:
            writer=csv.DictWriter(out,list(row));writer.writeheader();writer.writerow(row)
        return path

    def sample_row(self,identifier=0):
        C=self.C
        ci,mi,ri=C.decode(identifier);condition=C.CONDITIONS[ci]
        path=REPO/'data/comprehensive_20261026'/PARENT[:12]/'simulations/L0/no_line_1_run0/raw/no_line_1.csv'
        with path.open() as f:row=list(csv.DictReader(f))[0]
        row.update(map=C.MAPS[mi],run=str(ri+1),seed=str(C.seed(mi,ri)),
                   level=str(condition['level']),depth=str(condition['depth']),
                   prediction_budget=str(condition['budget']),
                   prediction_selection=C.SELECTION[condition['selector']],temperature=str(condition['temperature']),
                   condition_id=condition['id'],campaign_cell=str(identifier),source_bundle_id=self.E.manifest()['bundle_id'],
                   parent_source_bundle_id=PARENT,temperature_profile=C.PROFILE)
        return row

    def test_all_simulation_source_is_identical(self):
        manifest=self.E.verify()
        parent=json.loads((REPO/'cluster/comprehensive_20261026/bundle/manifest.json').read_text())
        source={k:v for k,v in parent['sha256'].items() if k.startswith('src/')}
        self.assertEqual(source,{k:v for k,v in manifest['sha256'].items() if k.startswith('src/')})
        self.assertEqual(manifest['parent_source_bundle_id'],PARENT)

    def test_namespace_and_catalogue(self):
        C=self.C
        self.assertEqual(C.EXPECTED,2800)
        self.assertEqual([c['id'] for c in C.CONDITIONS],['L0','H1_b1_nearest','H1_b7','H2_b7','H7_b7'])
        self.assertTrue(all(c['temperature']==.2 for c in C.CONDITIONS))
        self.assertEqual(C.PHASES,(5,10,20))
        self.assertEqual(C.CONDITIONS[1]['budget'],1)
        self.assertEqual(C.CONDITIONS[1]['selector'],'nearest')
        self.assertEqual(C.CONDITIONS[4]['level'],6)
        for cell in range(C.EXPECTED):
            self.assertEqual(C.cell(*C.decode(cell)),cell)
        paths=[str(C.output_path(cell)) for cell in range(C.EXPECTED)]
        self.assertEqual(len(set(paths)),2800)
        self.assertTrue(all(str(self.root) in p for p in paths))

    def test_balanced_phases_and_canonical_seeds(self):
        C=self.C
        done={}
        for phase,next_phase in [(5,10),(10,20),(20,None)]:
            self.assertEqual(self.F.selected_phase(done),phase)
            for ci in range(5):
                done.update({cell:(0,1.) for cell in C.phase_cells(ci,phase)})
            self.assertEqual(self.F.selected_phase(done),next_phase)
        mi=C.MAPS.index('yes_line_8')
        self.assertEqual(C.seed(mi,0),51235)
        self.assertEqual(C.seed(mi,19),51254)
        self.assertEqual(len(C.phase_cells(0,5)),140)

    def test_validation_accepts_observed_horizon(self):
        row=self.sample_row()
        row['agent_8']='-1';row['termination_reason']='horizon';row['rounds_executed']='1000'
        self.write(0,row)
        self.assertEqual(self.E.validate(0)['agent_8'],'-1')

    def test_validation_rejects_wrong_temperature_source_budget(self):
        for key,value in [('temperature','.0001'),('source_bundle_id',PARENT),
                          ('parent_source_bundle_id','bad'),('prediction_budget','7'),
                          ('temperature_profile','old'),('seed','42')]:
            with self.subTest(key=key):
                row=self.sample_row();row[key]=value
                self.write(0,row)
                with self.assertRaises(ValueError):self.E.validate(0)

    def test_missing_and_unreceipted_outputs_are_unknown(self):
        self.assertIsNone(self.E.validate(0))
        row=self.sample_row();row.pop('source_bundle_id')
        self.write(0,row)
        self.assertIsNone(self.E.validate(0))

    def test_worker_exports_temperature_and_budget_and_source_receipt(self):
        C,E=self.C,self.E
        identifier=C.cell(1,C.MAPS.index('no_line_2'),3)
        seen=[]
        def run(command,**kw):
            seen.append((command,kw['env']))
            row=self.sample_row(identifier)
            for key in ['source_bundle_id','parent_source_bundle_id','temperature_profile']:
                row.pop(key,None)
            self.write(identifier,row)
        with patch.object(E.subprocess,'run',side_effect=run):E.run_cell(identifier)
        self.assertEqual(len(seen),1)
        env=seen[0][1]
        self.assertEqual((env['TEMPERATURE'],env['PREDICTION_BUDGET'],env['PREDICTION_SELECTION']),('0.2','1','nearest'))
        self.assertEqual((env['MAPS'],env['RUN_OFFSET']),('no_line_2','3'))
        row=E.validate(identifier)
        self.assertEqual(row['source_bundle_id'],E.manifest()['bundle_id'])
        self.assertEqual(row['parent_source_bundle_id'],PARENT)
        self.assertEqual(row['temperature_profile'],'main-t02')
        # Re-running a valid cell does not run Julia again.
        with patch.object(E.subprocess,'run',side_effect=AssertionError('Valid output should skip')):
            E.run_cell(identifier)

    def test_source_tampering_is_rejected(self):
        p=self.root/'src/maps/no_line_1.pddl';p.write_text(p.read_text()+'\n; changed\n')
        with self.assertRaises(ValueError):self.E.verify()

    def test_global_queue_room_and_pilot_gates(self):
        f=self.feeder();submitted=[]
        q=[dict(job=str(i),index=0,name='other',state='PENDING') for i in range(99)]
        with patch.object(f,'queue',return_value=q),patch.object(f,'submit',
                side_effect=lambda ci,cells,attempt:submitted.extend(cells) or {'jobid':'999'}):
            f.cycle()
        self.assertEqual(len(submitted),1)
        self.assertIn(submitted[0],self.C.pilot_cells(0))
        self.assertEqual(f.status['expected'],2800)

    def test_stop_prevents_submission(self):
        f=self.feeder();(self.root/'logs/STOP').touch()
        with patch.object(f,'submit',side_effect=AssertionError('No submission')):
            self.assertTrue(f.cycle())
        self.assertEqual(f.status['phase'],'STOPPED')

    def test_diagnostic_only_nine_original_map_seed_cases(self):
        root=Path(self.tmp.name)/'diagnostic';shutil.copytree(self.folder/'t01-jams',root)
        C,E,F=load(root);E.verify()
        self.assertEqual(C.EXPECTED,9)
        self.assertEqual(C.PHASES,(1,))
        self.assertEqual([len(C.phase_cells(ci,1)) for ci in range(2)],[6,3])
        self.assertEqual(C.TEMPERATURE,.1)
        self.assertEqual(C.MAPS[2],'no_line_3')
        for cell in range(9):
            ci,mi,ri=C.decode(cell)
            self.assertEqual(C.cell(ci,mi,ri),cell)
            self.assertEqual(C.seed(mi,ri),C.DESIGN['tasks'][cell]['seed'])
        f=self.feeder(C,E,F);submitted=[]
        with patch.object(f,'queue',return_value=[]),patch.object(f,'submit',
                side_effect=lambda ci,cells,attempt:submitted.extend(cells) or {'jobid':'999'}):
            f.cycle()
        self.assertEqual(f.status['expected'],9)
        self.assertEqual(f.status['conditions']['L0']['expected'],6)
        self.assertEqual(f.status['conditions']['R1_b7']['expected'],3)
        self.assertEqual(len(submitted),4) # two gate cases per arm

    def test_remote_folder_cannot_escape_namespace(self):
        identity=self.manifests['main-t02']['bundle_id']
        self.assertEqual(remote_path('main-t02',identity),
                         'line-cutting-temperature-20261103/main-t02/bundle_'+identity[:12])
        with self.assertRaises(ValueError):remote_path('../old','bad')
        with self.assertRaises(ValueError):remote_path('main-t02','bad')


if __name__=='__main__':unittest.main()
