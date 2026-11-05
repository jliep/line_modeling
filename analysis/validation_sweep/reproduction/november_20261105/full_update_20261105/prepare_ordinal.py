"""Freeze warm predictors and reuse identical completed cold reference folds."""
from pathlib import Path
from datetime import datetime,timezone
import hashlib,json,shutil,subprocess
import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent;OLD=HERE.parent/'logan_comparison_20261103'
DEST=HERE/'ordinal_inputs';DEST.mkdir(exist_ok=False)
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def dump(p,x):Path(p).write_text(json.dumps(x,indent=2)+'\n')
for p in (OLD/'inputs').iterdir():
    if p.is_file():shutil.copy2(p,DEST/p.name)
manifest=json.loads((DEST/'manifest.json').read_text())
for p,h in manifest['inputs_sha256'].items():assert sha(p)==h,p
for p,h in manifest['outputs_sha256'].items():assert sha(DEST/p)==h,p
snapshot=HERE/'fits/manifest.json';verified=json.loads(snapshot.read_text())
for p,h in verified['inputs_sha256'].items():assert sha(p)==h,p
for p,h in verified['outputs_sha256'].items():assert sha(HERE/'fits'/p)==h,p
ms=pd.read_csv(HERE/'fits/map_scores.csv');outcomes=pd.read_csv(HERE/'fits/outcomes.csv')
warm=[m for m in verified['models'] if m.endswith('_T02')];assert len(warm)==5
tables={}
for policy in ['horizon1000','map_scaled4']:
    path=DEST/('model_scores_'+policy+'.csv');frame=pd.read_csv(path)
    for model in warm:
        s=ms[ms.model.eq(model)&ms.policy.eq(policy)].set_index('map').score
        assert len(s)==28;frame[model]=frame['map'].map(s);assert frame[model].notna().all()
    frame.to_csv(path,index=False,float_format='%.17g')
    original=pd.read_csv(OLD/'inputs'/path.name)
    assert np.allclose(frame[original.select_dtypes('number').columns],original.select_dtypes('number'),atol=1e-12)
    tables[path.name]=dict(policy=policy,sha256=sha(path),ready_models=manifest['selected_models']+warm)
for m in warm:
    manifest['model_provenance'][m]=dict(family='campaign_park_temperature',temperature=.2,
        source_bundle_id='c4c2573bd6036c3534ba4c1aadcea2067001a82e49345f9f1977c02ba99bbbe4',
        parent_source_bundle_id=manifest['source_bundle_id'],runs_per_map=20,maps=28,n_runs=560)
    manifest['balanced_prefix_per_model'][m]=20
manifest.update(created_utc=datetime.now(timezone.utc).isoformat(),selected_models=manifest['selected_models']+warm,tables=tables,
    input_validation='Original frozen cold predictors plus all five complete T=.2 predictors, each with20canonicalruns/map.',
    warm_reference='Cold H1_b7 fits reused unchanged; new warm models use identical participant folds and likelihood.')
manifest['inputs_sha256'][str(snapshot)]=sha(snapshot)
manifest['inputs_sha256'][str(HERE/'fits/map_scores.csv')]=sha(HERE/'fits/map_scores.csv')
manifest['outputs_sha256']={p.name:sha(p) for p in DEST.glob('*.csv')}
dump(DEST/'manifest.json',manifest)
readiness=json.loads((DEST/'fit_readiness.json').read_text())
readiness.update(created_utc=manifest['created_utc'],snapshot_manifest_sha256=sha(DEST/'manifest.json'),tables=tables,
    model_provenance=manifest['model_provenance'],runs_per_map_by_model=manifest['balanced_prefix_per_model'])
dump(DEST/'fit_readiness.json',readiness)
queue=HERE/'ordinal_warm_cap1000_all';repo=Path('/Users/lie-panis/Library/CloudStorage/Dropbox/1. Research projects/2. Ongoing/Cutting the line/1. Code - worktrees/logan-line-cutting')
py=repo/'.venv/bin/python'
subprocess.run([str(py),str(OLD/'cv_queue.py'),'prepare','--inputs',str(DEST),'--queue',str(queue),
    '--python',str(py),'--logan-repo',str(repo),'--models',','.join(['H1_b7']+warm),
    '--policy','horizon1000','--warmup','500','--draws','500','--chains','2'],check=True)
(queue/'fits').mkdir(exist_ok=True)
for fold in range(5):
    name='H1_b7__all__fold'+str(fold);source=OLD/'primary_horizon1000_all_v2/fits'/name
    assert json.loads((source/'status.json').read_text())['phase']=='COMPLETE'
    (queue/'fits'/name).symlink_to(source,target_is_directory=True)
dump(queue/'REFERENCE_REUSE.json',dict(reference='H1_b7',five_completed_cold_folds_reused=True,
    identical_reference_scores=True,new_fits=25,notes='Private held-out data remain local. No MCMC or seed uncertainty claimed in predictive intervals.'))
print('PREPARED',queue,flush=True)
