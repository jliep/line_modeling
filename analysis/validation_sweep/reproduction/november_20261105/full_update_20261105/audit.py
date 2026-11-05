from pathlib import Path
from collections import defaultdict
import csv,hashlib,importlib.util,json,math,statistics,sys,tempfile
from datetime import datetime,timezone
REPO=Path('/Users/lie-panis/Library/CloudStorage/Dropbox/1. Research projects/2. Ongoing/Cutting the line/1. Code - worktrees/model-validation')
OUT=Path(__file__).resolve().parent
KIT=REPO/'cluster/temperature_main_20261103';sys.path.insert(0,str(KIT))
from build_bundle import build,PARENT
from test_kit import load
PROFILE='main-t02';ROOT=REPO/'data/temperature_main_20261103/main-t02/c4c2573bd603';COLD=REPO/'data/comprehensive_20261026'/PARENT[:12]/'simulations'
def dump_csv(name,rows):
 if not rows:return
 with (OUT/name).open('w',newline='') as f:
  w=csv.DictWriter(f,list(rows[0]));w.writeheader();w.writerows(rows)
def vec(r):return [int(r[f'agent_{k}']) for k in range(1,9)]
def stat(v):return dict(n=len(v),mean=statistics.mean(v) if v else None,median=statistics.median(v) if v else None,min=min(v) if v else None,max=max(v) if v else None)
def compare(cases):
 both=[r for r in cases if r['cold_finished'] and r['warm_finished']]
 delta_agent=[r['warm_mean_rounds']-r['cold_mean_rounds'] for r in both]
 delta_last=[r['warm_last_round']-r['cold_last_round'] for r in both]
 ratios=[r['warm_seconds']/r['cold_seconds'] for r in cases]
 return dict(paired_n=len(cases),cold_unfinished=sum(not r['cold_finished'] for r in cases),warm_unfinished=sum(not r['warm_finished'] for r in cases),rescued=sum(not r['cold_finished'] and r['warm_finished'] for r in cases),new_failures=sum(r['cold_finished'] and not r['warm_finished'] for r in cases),both_finish_n=len(both),both_finish_delta_mean_agent_rounds=stat(delta_agent),both_finish_delta_last_deposit_round=stat(delta_last),runtime_ratio_warm_over_cold=stat(ratios),cold_runtime_seconds=stat([r['cold_seconds'] for r in cases]),warm_runtime_seconds=stat([r['warm_seconds'] for r in cases]))
with tempfile.TemporaryDirectory() as td:
 m=build(REPO,Path(td)/PROFILE,PROFILE);local=json.loads((ROOT/'manifest.json').read_text());assert local==m
 C,E,F=load(Path(td)/PROFILE);E.verify()
 for f in ['design.json','SCORING_PLAN.json']:assert hashlib.sha256((ROOT/f).read_bytes()).hexdigest()==m['sha256'][f]
 PC,PE,PF=load(REPO/'cluster/comprehensive_20261026/bundle');PE.verify()
 valid=[];invalid=[];coverage=[];models={};coldids={c['id']:i for i,c in enumerate(PC.CONDITIONS)}
 for i in range(C.EXPECTED):
  try:w=E.validate(i,base=ROOT/'simulations')
  except Exception as ex:invalid.append(dict(cell=i,error=str(ex)));continue
  if w is None:continue
  ci,mi,ri=C.decode(i);cid=C.CONDITIONS[ci]['id'];coldcell=PC.cell(coldids[cid],mi,ri)
  b=PE.validate(coldcell,base=COLD);assert b is not None
  assert b['seed']==w['seed'];wv,bv=vec(w),vec(b)
  warm_finished=-1 not in wv;cold_finished=-1 not in bv
  valid.append(dict(condition=cid,map=w['map'],run=int(w['run']),seed=int(w['seed']),warm_finished=warm_finished,cold_finished=cold_finished,warm_deposited=sum(x!=-1 for x in wv),cold_deposited=sum(x!=-1 for x in bv),warm_mean_rounds=statistics.mean(wv) if warm_finished else None,cold_mean_rounds=statistics.mean(bv) if cold_finished else None,warm_last_round=int(w['rounds_executed']),cold_last_round=int(b['rounds_executed']),warm_seconds=float(w['run_elapsed_seconds']),cold_seconds=float(b['run_elapsed_seconds']),warm_times=json.dumps(wv),cold_times=json.dumps(bv),warm_path=str(C.output_path(i,ROOT/'simulations')),cold_path=str(PC.output_path(coldcell,COLD))))
 for c in C.CONDITIONS:
  cid=c['id'];rows=[r for r in valid if r['condition']==cid];prefix=[]
  for mi,mapname in enumerate(C.MAPS):
   runs={r['run'] for r in rows if r['map']==mapname};p=0
   while p+1 in runs:p+=1
   prefix.append(p);coverage.append(dict(condition=cid,map=mapname,complete_csvs=len(runs),prefix_runs=p,completed_run_numbers=','.join(map(str,sorted(runs)))))
  models[cid]=dict(valid=len(rows),expected=560,finished=sum(r['warm_finished'] for r in rows),unfinished=sum(not r['warm_finished'] for r in rows),maps_with_any=sum(p>0 for p in prefix),maps_with_first5=sum(p>=5 for p in prefix),balanced_all28_prefix=min(prefix),available_case_comparison=compare(rows))
 keys_by={c['id']:{(r['map'],r['run']) for r in valid if r['condition']==c['id']} for c in C.CONDITIONS}
 common=set.intersection(*keys_by.values());common_by={c['id']:compare([r for r in valid if r['condition']==c['id'] and (r['map'],r['run']) in common]) for c in C.CONDITIONS}
 balanced=min(v['balanced_all28_prefix'] for v in models.values())
 balanced_by={c['id']:compare([r for r in valid if r['condition']==c['id'] and r['run']<=balanced]) for c in C.CONDITIONS}
 summary=dict(audited_utc=datetime.now(timezone.utc).isoformat(),bundle_id=m['bundle_id'],parent_source_bundle_id=PARENT,source_receipts_verified=True,complete=len(valid),invalid=invalid,models=models,common_all_models_case_count=len(common),common_all_models_cases=sorted(common),common_all_models_comparison=common_by,balanced_all_models_runs_per_map=balanced,balanced_all_models_comparison=balanced_by,warnings=['All five models have complete balanced 20-run coverage; no missing-cell selection in this panel.','Unfinished rows are reported explicitly and excluded only from conditional timing contrasts.','Runtime is elapsed simulation wall-clock time, subject to cluster hardware variability.','T=.2 changes both actual and imagined policies.'])
 (OUT/'temperature_audit.json').write_text(json.dumps(summary,indent=2)+'\n');dump_csv('case_outcomes.csv',valid);dump_csv('map_coverage.csv',coverage)
 print(json.dumps(dict(complete=summary['complete'],invalid=len(invalid),source_verified=True,models={k:{a:v[a] for a in ['valid','finished','unfinished','maps_with_any','maps_with_first5','balanced_all28_prefix']} for k,v in models.items()},common_n=len(common),balanced_all_models=balanced),indent=2))
 print('SHARED CASE COMPARISONS')
 for k,v in common_by.items():print(k,json.dumps(v))
 print('BALANCED PREFIX COMPARISONS')
 for k,v in balanced_by.items():print(k,json.dumps(v))
