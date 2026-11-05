"""Freeze unchanged campaign simulation code into a separate temporary pilot."""
import csv,hashlib,json,shutil
from pathlib import Path
HERE=Path(__file__).resolve().parent
PARENT='b6c464e189ad87fc5a3245882607358bca397f34e66a8c757ff0bd2f7cb68fe6'
MAPS=['no_line_1','no_line_2','maybe_6','no_line_3','yes_line_E','yes_line_F']

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def replace_once(text,before,after):
    if text.count(before)!=1:raise ValueError('Unexpected frozen feeder template: '+before)
    return text.replace(before,after)

def build(repo,target):
    repo=Path(repo).resolve();target=Path(target)
    if target.exists() and any(target.iterdir()):raise ValueError('Payload directory must be new/empty')
    parent=repo/'cluster/comprehensive_20261026/bundle';meta=json.loads((parent/'manifest.json').read_text())
    if meta['bundle_id']!=PARENT:raise ValueError('Wrong parent campaign')
    for name,digest in meta['sha256'].items():
        if sha(parent/name)!=digest:raise ValueError('Original frozen campaign changed: '+name)
    target.mkdir(parents=True,exist_ok=True)
    for name in ['campaign.py','experiment.py']:shutil.copy2(HERE/'template'/name,target/name)
    shutil.copytree(parent/'src',target/'src',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    for before,after in [('manifest.json','parent_source_manifest.json'),('run_campaign.sbatch','run_campaign.sbatch')]:
        shutil.copy2(parent/before,target/after)
    cases=[dict(id=f'{mp}_run{r}',map=mp,run=r,seed=1234+10000*(meta['maps'].index(mp)+1)+r) for mp in MAPS for r in range(1,5)]
    conditions=[]
    for model,depth,budget,baseline in [('L0',0,0,'L0'),('H1',1,7,'H1_b7'),('R1',2,7,'R1_b7')]:
        for temperature in [.0001,.2,.5]:
            conditions.append(dict(id=model+'_T'+str(temperature).replace('.','p'),model=model,level=0,depth=depth,
                budget=budget,finish='park',temperature=temperature,reuse=temperature==.0001,
                baseline_condition=baseline,priority=depth))
    design=dict(parent_source_bundle_id=PARENT,cases=cases,conditions=conditions,
        purpose='Mechanism pilot: exploration versus jams on selected congested maps and ordinary controls; not representative human-fit evaluation.',
        selection=dict(controls=['no_line_1','no_line_2'],congested=['maybe_6','no_line_3','yes_line_E','yes_line_F'],
                       seeds='First four canonical map-specific seeds, matching the existing full baseline'),
        settings=dict(temperatures=[.0001,.2,.5],horizon=1000,stuck_patience=0,choice='boltzmann',
            eval_stepcost=True,eligibility='all_present_v1',occupancy='hard_static',navigation='exact',
            prediction_budget='L0=0; H1 and R1=7',prediction_selection='nearest'),
        interpretation='Temperature changes all actual and imagined heuristic policies, plus final rollout action selection; it changes exploration and forecasting accuracy. No memory/recovery/learning rule is added.',
        scoring=dict(primary='All observed deposit rounds retained, unfinished agents capped at1000',
            sensitivity='min(1000,4*last prescribed-line deposit), capping late successes as well as unfinished agents',
            reports=['Runs/agents unfinished','Per-map paired welfare change','Successful-world times, conditional diagnostic','Execution seconds'],
            missing='Missing or invalid CSVs are unknown outcomes, never imputed as failures',
            inference='Paired map/seed comparisons; small outcome-selected map panel, no population failure-rate or human-fit claims'),
        reuse='72 unchanged T=.0001 references are copied with original source receipts;144 fresh simulations.',
        gate='One ordinary case and one jam case gate each fresh arm. Valid horizon outcomes pass; infrastructure failures do not.')
    (target/'design.json').write_text(json.dumps(design,indent=2)+'\n')
    references=[]
    for c in conditions:
        if not c['reuse']:continue
        for case in cases:
            src=repo/'data/comprehensive_20261026'/PARENT[:12]/'simulations'/c['baseline_condition']/(case['map']+'_run'+str(case['run']-1))/'raw'/(case['map']+'.csv')
            with src.open() as f:rows=list(csv.DictReader(f))
            if len(rows)!=1 or rows[0].get('source_bundle_id')!=PARENT or rows[0].get('condition_id')!=c['baseline_condition']:
                raise ValueError('Verified baseline missing: '+str(src))
            dest=target/'references'/c['id']/(case['id']+'.csv');dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dest)
            references.append(dict(arm=c['id'],case=case['id'],original_path=str(src),sha256=sha(src)))
    feeder=(parent/'feeder.py').read_text()
    feeder=replace_once(feeder,'target_runs_per_map=20','selected_map_seeds=24,reused_results=72')
    if feeder.count('C.phase_cells(ci,20)')!=2:raise ValueError('Unexpected frozen coverage counter')
    feeder=feeder.replace('C.phase_cells(ci,20)','C.phase_cells(ci,C.RUNS)')
    feeder=replace_once(feeder,'expected=560','expected=len(C.phase_cells(ci,C.RUNS))')
    feeder=replace_once(feeder,"name='c26_'","name='tmp11_'")
    feeder=replace_once(feeder,"message='First two pilot cells gate each condition; balanced seed phases 5, 10, 20'",
        "message='Selected six-map temperature pilot;72 low-temperature references reused;144 new cells'")
    feeder=replace_once(feeder,"hours=((8,24,48) if condition['depth']==2 else (4,12,24))[index]",
        "hours=((4,8,12) if condition['depth']==2 else (2,4,8))[index]")
    feeder=replace_once(feeder,'default=16)','default=4)')
    feeder=replace_once(feeder,'default=24)','default=2)')
    feeder=replace_once(feeder,"default=4);p.add_argument('--grace'","default=1);p.add_argument('--grace'")
    feeder=replace_once(feeder,'f=Feeder(a)\n','f=Feeder(a)\n    f.refresh(f.batches(),full=True)\n')
    (target/'feeder.py').write_text(feeder)
    files={str(p.relative_to(target)):sha(p) for p in sorted(target.rglob('*')) if p.is_file()}
    identity=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
    manifest=dict(bundle_id=identity,parent_source_bundle_id=PARENT,sha256=files,conditions=conditions,cases=cases,
        expected=216,fresh_simulations=144,reused_simulations=72,reference_provenance=references,
        warning='Selected maps, not a representative sample; never pool with the main low-temperature human-fit campaign.')
    (target/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    return manifest
