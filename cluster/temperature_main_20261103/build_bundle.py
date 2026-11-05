#!/usr/bin/env python3
"""Build a separate temperature campaign from unchanged, verified simulation source."""
import argparse
import csv
import hashlib
import json
import shutil
from pathlib import Path

HERE=Path(__file__).resolve().parent
PARENT='b6c464e189ad87fc5a3245882607358bca397f34e66a8c757ff0bd2f7cb68fe6'
PROFILES=('main-t02','t01-jams')


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def replace_once(text,old,new):
    if text.count(old)!=1:raise ValueError('Unexpected frozen harness: '+old)
    return text.replace(old,new)


def verified_parent(repo):
    parent=repo/'cluster/comprehensive_20261026/bundle'
    manifest=json.loads((parent/'manifest.json').read_text())
    if manifest['bundle_id']!=PARENT:raise ValueError('Unexpected parent experiment')
    identity=hashlib.sha256(json.dumps(manifest['sha256'],sort_keys=True).encode()).hexdigest()
    if identity!=PARENT:raise ValueError('Parent receipt identity mismatch')
    for name,digest in manifest['sha256'].items():
        if sha(parent/name)!=digest:raise ValueError('Parent source changed: '+name)
    return parent,manifest


def conditions(profile):
    def row(key,level,depth,budget,priority):
        return dict(id=key,level=level,depth=depth,budget=budget,selector='nearest',
                    aliases=[],priority=priority,temperature=.2 if profile=='main-t02' else .1)
    if profile=='main-t02':
        return [row('L0',0,0,0,0),row('H1_b1_nearest',0,1,1,1),
                row('H1_b7',0,1,7,2),row('H2_b7',1,1,7,3),row('H7_b7',6,1,7,4)]
    return [row('L0',0,0,0,0),row('R1_b7',0,2,7,1)]


def diagnostic_tasks(repo,parent_manifest):
    """The nine outcomes selected before the T=.1 follow-up; no outcome-based stopping."""
    selected={'L0':[('maybe_6',3),('yes_line_E',1),('yes_line_E',2),
                    ('yes_line_E',3),('yes_line_E',4),('yes_line_F',1)],
              'R1_b7':[('no_line_3',4),('yes_line_F',2),('yes_line_F',4)]}
    maps=parent_manifest['maps'];tasks=[];receipts=[]
    source_root=repo/'data/comprehensive_20261026'/PARENT[:12]/'simulations'
    for ci,key in enumerate(['L0','R1_b7']):
        for name,run in selected[key]:
            p=source_root/key/(name+'_run'+str(run-1))/'raw'/(name+'.csv')
            with p.open() as f:rows=list(csv.DictReader(f))
            if len(rows)!=1:raise ValueError('Diagnostic baseline must have one outcome')
            r=rows[0];mi=maps.index(name);ri=run-1
            if (r.get('source_bundle_id')!=PARENT or r.get('condition_id')!=key
                    or r.get('map')!=name or int(r['run'])!=run
                    or int(r['seed'])!=1234+10000*(mi+1)+run
                    or float(r['temperature'])!=.0001 or r['finish_behavior']!='park'
                    or r['termination_reason']!='horizon' or int(r['rounds_executed'])!=1000
                    or not any(r.get('agent_%d'%k)=='-1' for k in range(1,9))):
                raise ValueError('Selected diagnostic baseline receipt mismatch: '+str(p))
            tasks.append(dict(condition=ci,map_index=mi,run_index=ri,map=name,run=run,seed=int(r['seed'])))
            receipts.append(dict(condition=key,map=name,run=run,source=str(p),sha256=sha(p)))
    assert len(tasks)==9
    return tasks,receipts


def build(repo,target,profile='main-t02'):
    repo=Path(repo).resolve();target=Path(target).resolve()
    if profile not in PROFILES:raise ValueError('Unknown profile')
    if target.exists() and any(target.iterdir()):raise ValueError('Use a new empty bundle folder')
    target.mkdir(parents=True,exist_ok=True)
    parent,original=verified_parent(repo)
    sources={name:digest for name,digest in original['sha256'].items() if name.startswith('src/')}
    for name in sources:
        (target/name).parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(parent/name,target/name)
    shutil.copy2(parent/'run_campaign.sbatch',target/'run_campaign.sbatch')
    shutil.copy2(parent/'SCORING_PLAN.json',target/'SCORING_PLAN.json')
    design=dict(profile=profile,parent_source_bundle_id=PARENT,parent_source_sha256=sources,
                canonical_maps=original['maps'],conditions=conditions(profile),
                temperature=.2 if profile=='main-t02' else .1,
                target_runs_per_map=20 if profile=='main-t02' else None,
                phases=[5,10,20] if profile=='main-t02' else [1],
                baseline_temperature=.0001,
                reuse='No observations reused. Existing cold campaign and pilot results remain separate.',
                scope='All 28 maps, five fixed models, same canonical seeds.' if profile=='main-t02' else
                      'Nine preselected baseline failures: diagnostic comparison, not a population failure rate.',
                actual_and_imagined_temperature='The same temperature applies to every actual and modeled policy.')
    if profile=='t01-jams':
        design['tasks'],design['baseline_cases']=diagnostic_tasks(repo,original)
    (target/'design.json').write_text(json.dumps(design,indent=2)+'\n')
    shutil.copy2(HERE/'template/campaign.py',target/'campaign.py')
    experiment=(parent/'experiment.py').read_text()
    experiment=replace_once(experiment,"float(r['temperature'])==.0001","float(r['temperature'])==condition['temperature']")
    experiment=replace_once(experiment,"TEMPERATURE='.0001'","TEMPERATURE=str(c['temperature'])")
    experiment=replace_once(experiment,"source_bundle_id=data['bundle_id'],campaign_cell=str(identifier),condition_id=c['id'],",
        "source_bundle_id=data['bundle_id'],parent_source_bundle_id=data['parent_source_bundle_id'],\n                   temperature_profile=C.PROFILE,campaign_cell=str(identifier),condition_id=c['id'],")
    experiment=replace_once(experiment,"need(r['source_bundle_id']==manifest()['bundle_id'],'Source receipt mismatch')",
        "need(r['source_bundle_id']==manifest()['bundle_id'],'Source receipt mismatch')\n        need(r.get('parent_source_bundle_id')==manifest()['parent_source_bundle_id'],'Parent source receipt mismatch')\n        need(r.get('temperature_profile')==C.PROFILE,'Temperature profile mismatch')")
    experiment=replace_once(experiment,"    return data\n\ndef validate", """    if data.get('parent_source_bundle_id')!=C.DESIGN['parent_source_bundle_id']:
        raise ValueError('Parent source receipt differs from frozen design')
    for name,digest in C.DESIGN['parent_source_sha256'].items():
        if data['sha256'].get(name)!=digest:
            raise ValueError('Simulation source differs from verified cold parent: '+name)
    return data

def validate""")
    (target/'experiment.py').write_text(experiment)
    feeder=(parent/'feeder.py').read_text()
    feeder=replace_once(feeder,'target_runs_per_map=20','target_runs_per_map=C.TARGET_RUNS,temperature=C.TEMPERATURE,profile=C.PROFILE')
    if feeder.count('C.phase_cells(ci,20)')!=2:raise ValueError('Unexpected frozen phase counter')
    feeder=feeder.replace('C.phase_cells(ci,20)','C.phase_cells(ci,C.FINAL_PHASE)')
    feeder=replace_once(feeder,'expected=560','expected=len(C.phase_cells(ci,C.FINAL_PHASE))')
    feeder=replace_once(feeder,"name='c26_'","name='t23_'")
    feeder=replace_once(feeder,"message='First two pilot cells gate each condition; balanced seed phases 5, 10, 20'",
        "message='Frozen temperature experiment: '+C.PROFILE+'; phases '+','.join(map(str,C.PHASES))")
    feeder=replace_once(feeder,'default=400)','default=100)')
    feeder=replace_once(feeder,'default=24)','default=5)')
    (target/'feeder.py').write_text(feeder)
    hashes={str(p.relative_to(target)):sha(p) for p in sorted(target.rglob('*')) if p.is_file()}
    identity=hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()
    expected=2800 if profile=='main-t02' else 9
    manifest=dict(bundle_id=identity,parent_source_bundle_id=PARENT,sha256=hashes,
                  maps=design['canonical_maps'],conditions=design['conditions'],expected_simulations=expected,
                  profile=profile,temperature=design['temperature'],target_runs_per_map=design['target_runs_per_map'],
                  seed_phases=design['phases'],reused_simulations=0,fresh_simulations=expected,
                  design='Temperature is fixed before collecting new outcomes; no fit-based selection or early stopping.',
                  source_unchanged=True,warning=design['scope'])
    (target/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    return manifest


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repo',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--profile',choices=PROFILES,default='main-t02')
    a=p.parse_args();m=build(a.repo,a.out,a.profile)
    print(json.dumps({k:m[k] for k in ['bundle_id','profile','expected_simulations','temperature']},indent=2))


if __name__=='__main__':main()
