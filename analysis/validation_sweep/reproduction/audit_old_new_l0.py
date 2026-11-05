from pathlib import Path
import sys,csv,json,hashlib
import numpy as np
from scipy.stats import pearsonr,spearmanr
from collections import defaultdict
import argparse
p=argparse.ArgumentParser(description='Audit corrected versus historical L0 scores and failure-score influence')
p.add_argument('--repo',type=Path,required=True)
p.add_argument('--snapshot',type=Path,required=True)
p.add_argument('--out',type=Path,required=True)
args=p.parse_args()
repo=args.repo.resolve()
snap=args.snapshot.resolve()
out=args.out.resolve()
if out.exists() and any(out.iterdir()):
 raise ValueError('Output folder must be new or empty')
out.mkdir(parents=True,exist_ok=True)
def rows(p):
 with p.open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
lookup=rows(snap/'stimulus_lookup.csv'); runs=rows(snap/'run_outcomes.csv'); score_rows=rows(snap/'map_scores.csv')
scores={(r['model'],r['policy'],r['map']):float(r['score']) for r in score_rows if r['score']!=''}
models=['new_L0','old_L0_n50','old_L0_matched5']
assert {'new_L0','old_L0_n50'}.issubset({r['model'] for r in runs})
sys.path.insert(0,str(repo/'analysis'))
from new_comparison_utils import load_joe
exp=load_joe('joe_univ_agg.csv','joe_univ_long.csv','univ',experimental_dir=repo/'data/experimental',lookup_csv=repo/'data/scenarios/scenario_lookup.csv')
human=exp.agg_df.set_index('stimulus')[exp.dv_col].to_dict()

result=[]
for subset in ['all','dopt','discarded']:
 panel=[r for r in lookup if subset=='all' or (r['in_d_optimal']=='True')==(subset=='dopt')]
 for unit in ['map','stimulus_weighted']:
  ids=sorted({r['map'] for r in panel}) if unit=='map' else [r['map'] for r in panel]
  for policy in ['complete_case','horizon_capped']:
   for old in models[1:]:
    a=[scores[('new_L0',policy,m)] for m in ids];b=[scores[(old,policy,m)] for m in ids]
    result.append(dict(subset=subset,unit=unit,policy=policy,old=old,n_units=len(ids),n_maps=len(set(ids)),pearson=float(pearsonr(a,b).statistic),spearman=float(spearmanr(a,b).statistic),rmse=float(np.mean((np.array(a)-b)**2)**.5)))
# rebuild scores for hypothetical failure penalties
baselines={r['map']:[int(r[f'agent_{i}']) for i in range(1,9)] for r in rows(repo/'data/scenarios/completion_times.csv') if r['condition']=='line'}
selected=[r for r in runs if r['model']=='new_L0']
assert len(selected)==140
fails=[r for r in selected if r['all_finished']=='False']
by=defaultdict(list)
for r in selected:by[r['map']].append(r)
def score_at(m,penalty):
 base=baselines[m]
 vals=[]
 for r in by[m]:
  v=[int(r[f'agent_{i}']) for i in range(1,9)]
  if penalty is None and -1 in v:continue
  v=[penalty if x==-1 else x for x in v]
  vals.append((sum(base)-sum(v))/max(base))
 return sum(vals)/len(vals)
threshold=[]
for subset in ['all','dopt','discarded']:
 panel=[r for r in lookup if subset=='all' or (r['in_d_optimal']=='True')==(subset=='dopt')]
 for penalty in [None,500,1000,2000]:
  for drop in [None,'9esque','yes_line_F','both']:
   pp=[r for r in panel if not (drop=='both' and r['map'] in ['9esque','yes_line_F']) and r['map']!=drop]
   x=[score_at(r['map'],penalty) for r in pp];y=[human[r['preferred_label']] for r in pp]
   threshold.append(dict(subset=subset,penalty='complete_case' if penalty is None else penalty,excluded_map=drop or '',n_stimuli=len(pp),n_maps=len({r['map'] for r in pp}),pearson=float(pearsonr(x,y).statistic),spearman=float(spearmanr(x,y).statistic)))
map_effect=[]
for m in ['9esque','yes_line_F']:
 rr=[r for r in lookup if r['map']==m]
 map_effect.append(dict(map=m,subset=['dopt' if r['in_d_optimal']=='True' else 'discarded' for r in rr],human=[human[r['preferred_label']] for r in rr],baseline_sum=sum(baselines[m]),baseline_max=max(baselines[m]),complete_case=score_at(m,None),cap500=score_at(m,500),cap1000=score_at(m,1000),cap2000=score_at(m,2000),unfinished_runs=sum(r['all_finished']=='False' for r in by[m])))
# Independently reconstruct the published scores before influence analysis.
for m in by:
 for penalty,policy in [(None,'complete_case'),(1000,'horizon_capped')]:
  assert abs(score_at(m,penalty)-scores[('new_L0',policy,m)])<1e-10
# Exact deposit vector agreement old first5 vs new, per run+seed compare
oldruns=[r for r in runs if r['model']=='old_L0_n50' and int(r['run'])<=5]; oldidx={(r['map'],r['run']):r for r in oldruns}
paired=[]
for r in selected:
 o=oldidx[(r['map'],r['run'])]
 assert o['seed']==r['seed']
 v=[int(r[f'agent_{i}']) for i in range(1,9)];ov=[int(o[f'agent_{i}']) for i in range(1,9)]
 paired.append(dict(map=r['map'],run=int(r['run']),seed_new=r['seed'],seed_old=o['seed'],same_vector=v==ov,same_agents=sum(a==b for a,b in zip(v,ov))))
def writecsv(name,r):
 with (out/name).open('w',newline='') as f:
  w=csv.DictWriter(f,fieldnames=list(r[0]));w.writeheader();w.writerows(r)
writecsv('old_new_l0_correlations.csv',result);writecsv('cap_influence_and_sensitivity.csv',threshold);writecsv('paired_completion_vectors.csv',paired)
summary=dict(source=str(snap),scope='Verified 922 snapshot, all140 newL0 runs and historical first5/all50. Hypothetical penalties500/2000 are diagnostic scores, not observed completion times.',correlations=result,failure_maps=map_effect,failed_runs=[{k:r[k] for k in ['map','run','seed','n_agents_unfinished','agent_1','agent_2','agent_3','agent_4','agent_5','agent_6','agent_7','agent_8']} for r in fails],paired_vector_agreement=dict(runs=len(paired),identical_vectors=sum(r['same_vector'] for r in paired),identical_agent_times=sum(r['same_agents'] for r in paired)),influence=threshold,input_hashes={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in [snap/'run_outcomes.csv',snap/'map_scores.csv',snap/'stimulus_lookup.csv']})
(out/'audit.json').write_text(json.dumps(summary,indent=2))
print(json.dumps({'output':str(out),'verified_new_L0_runs':len(selected),'exactly_matching_vectors':sum(r['same_vector'] for r in paired)},indent=2))
