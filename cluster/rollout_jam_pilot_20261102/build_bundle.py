"""Build a temporary frozen payload; no extra map copies enter the Git checkout."""
import csv,hashlib,json,shutil
from pathlib import Path
HERE=Path(__file__).resolve().parent
PARENT='b6c464e189ad87fc5a3245882607358bca397f34e66a8c757ff0bd2f7cb68fe6'
CASE_PAIRS=[('9esque',2),('9esque',3),('new_maybe_1',3),('new_maybe_6',2),
            ('no_line_3',4),('yes_line_B',3),('yes_line_F',2),('yes_line_F',3),('yes_line_F',4)]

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
    shutil.copy2(parent/'manifest.json',target/'parent_source_manifest.json')
    shutil.copy2(parent/'run_campaign.sbatch',target/'run_campaign.sbatch')
    cases=[dict(id=f'{mp}_run{run}',map=mp,run=run,seed=1234+10000*(meta['maps'].index(mp)+1)+run) for mp,run in CASE_PAIRS]
    conditions=[dict(id=f'R{n}_{finish}',level=n-1,depth=2,finish=finish,reuse=n in (1,2) and finish=='park',priority=n)
                for n in [1,2,7] for finish in ['ghost','park']]
    design=dict(parent_source_bundle_id=PARENT,cases=cases,conditions=conditions,
        purpose='Separate finish behavior and nesting on observed failure map/seeds; no human fits or global failure-rate estimates.',
        settings=dict(budget=7,temperature=.0001,horizon=1000,stuck_patience=0,choice='boltzmann',
            eval_stepcost=True,eligibility='all_present_v1',occupancy='hard_static',navigation='exact'),
        reuse='Eighteen existing R1/R2 parking results are included verbatim with their original source receipts.',
        gate='First two cases per fresh arm gate the remaining seven. Valid unfinished outcomes pass; missing/timeout outputs do not.')
    (target/'design.json').write_text(json.dumps(design,indent=2)+'\n')
    references=[]
    for c in conditions:
        if not c['reuse']:continue
        for case in cases:
            src=repo/'data/comprehensive_20261026'/PARENT[:12]/'simulations'/f"R{c['level']+1}_b7"/(case['map']+'_run'+str(case['run']-1))/'raw'/(case['map']+'.csv')
            with src.open() as f:rows=list(csv.DictReader(f))
            if len(rows)!=1 or rows[0].get('source_bundle_id')!=PARENT:raise ValueError('Verified reference missing: '+str(src))
            dest=target/'references'/c['id']/(case['id']+'.csv');dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,dest)
            references.append(dict(arm=c['id'],case=case['id'],original_path=str(src),sha256=sha(src)))
    feeder=(parent/'feeder.py').read_text()
    feeder=replace_once(feeder,"target_runs_per_map=20","selected_map_seeds=9,reused_results=18")
    if feeder.count('C.phase_cells(ci,20)')!=2:raise ValueError('Unexpected frozen coverage counter')
    feeder=feeder.replace('C.phase_cells(ci,20)','C.phase_cells(ci,C.RUNS)')
    feeder=replace_once(feeder,'expected=560','expected=len(C.phase_cells(ci,C.RUNS))')
    feeder=replace_once(feeder,"name='c26_'","name='jam11_'")
    feeder=replace_once(feeder,"message='First two pilot cells gate each condition; balanced seed phases 5, 10, 20'",
        "message='Selected failure cases; first two cells gate each fresh arm;18 parking references reused'")
    feeder=replace_once(feeder,"hours=((8,24,48) if condition['depth']==2 else (4,12,24))[index]",
        "hours=((8,24,48) if condition['level']==6 else (4,8,12))[index]")
    feeder=replace_once(feeder,"default=16)","default=4)")
    feeder=replace_once(feeder,"default=24)","default=4)")
    feeder=replace_once(feeder,"default=4);p.add_argument('--grace'","default=2);p.add_argument('--grace'")
    feeder=replace_once(feeder,"f=Feeder(a)\n","f=Feeder(a)\n    f.refresh(f.batches(),full=True)\n")
    (target/'feeder.py').write_text(feeder)
    files={str(p.relative_to(target)):sha(p) for p in sorted(target.rglob('*')) if p.is_file()}
    identity=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
    manifest=dict(bundle_id=identity,parent_source_bundle_id=PARENT,sha256=files,conditions=conditions,cases=cases,
        expected=54,fresh_simulations=36,reused_simulations=18,reference_provenance=references,
        warning='Selected failure seeds, not a representative sample; never pool with the comprehensive human-fit campaign.')
    (target/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    return manifest
