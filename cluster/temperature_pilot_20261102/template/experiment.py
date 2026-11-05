"""Frozen selected-map temperature worker. Missing CSVs remain unknown outcomes."""
import argparse,csv,fcntl,hashlib,json,math,os,subprocess,time
from pathlib import Path
from datetime import datetime,timezone
import campaign as C
ROOT=C.ROOT
PARENT='b6c464e189ad87fc5a3245882607358bca397f34e66a8c757ff0bd2f7cb68fe6'

def now():return datetime.now(timezone.utc).isoformat()
def atomic(path,obj):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(path.name+'.'+str(os.getpid())+'.tmp')
    with tmp.open('w') as f:json.dump(obj,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
    tmp.replace(path)
def manifest():return json.loads((ROOT/'manifest.json').read_text())
def verify():
    m=manifest();identity=hashlib.sha256(json.dumps(m['sha256'],sort_keys=True).encode()).hexdigest()
    if identity!=m['bundle_id'] or m['parent_source_bundle_id']!=PARENT:raise ValueError('Pilot manifest identity/source mismatch')
    if m['conditions']!=C.CONDITIONS or m['cases']!=C.CASES or m['expected']!=216:raise ValueError('Pilot design changed')
    for name,digest in m['sha256'].items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=digest:raise ValueError('Frozen pilot changed: '+name)
    return m

def validate(identifier,base=None,require_bundle=True):
    p=C.output_path(identifier,base)
    if not p.is_file():return None
    with p.open() as f:rows=list(csv.DictReader(f))
    if not rows:return None
    if len(rows)!=1:raise ValueError('Expected one CSV row: '+str(p))
    r=rows[0];ci,j,_=C.decode(identifier);condition,case=C.CONDITIONS[ci],C.CASES[j]
    if require_bundle and not r.get('source_bundle_id'):return None
    def need(ok,msg):
        if not ok:raise ValueError(msg+': '+str(p))
    need((r['map'],int(r['run']),int(r['seed']))==(case['map'],case['run'],case['seed']),'Map/run/seed mismatch')
    need((int(r['level']),int(r['depth']),int(r['prediction_budget']))==(condition['level'],condition['depth'],condition['budget']),'Reasoning mismatch')
    need(r['finish_behavior']==condition['finish'] and r['zap'].lower()=='false','Finish mismatch')
    need(r['parking_rule']==('shortest_round_start_v1' if condition['finish']=='park' else 'none'),'Parking rule mismatch')
    need(r['stuck_patience']=='0' and float(r['temperature'])==condition['temperature'],'Stop/temperature mismatch')
    need(r['prediction_selection']=='nearest_predecessors_manhattan_v1','Budget selector mismatch')
    need(r['fallback_penalty'].lower()=='inf' and r['eval_stepcost'].lower()=='true','Evaluation mismatch')
    need(r['rollout_choice']=='boltzmann' and r['tiebreak']=='first','Choice mismatch')
    need(r['order'].replace(' ','')=='[1,2,3,4,5,6,7,8]','Priority mismatch')
    need(r['time_max']=='1000' and r['n_agents']=='8','World mismatch')
    need(r.get('decision_diagnostics')=='actual_policy_view_v1','Diagnostics missing')
    values=[int(r[f'agent_{k}']) for k in range(1,9)]
    need(all(t==-1 or 1<=t<=1000 for t in values),'Invalid deposit times')
    seconds=float(r['run_elapsed_seconds']);need(math.isfinite(seconds) and seconds>0,'Invalid execution time')
    if -1 in values:need(r['termination_reason']=='horizon' and r['rounds_executed']=='1000','Invalid unfinished outcome')
    else:need(r['termination_reason']=='all_deposited' and int(r['rounds_executed'])==max(values),'Invalid completed outcome')
    if require_bundle:
        if condition['reuse']:
            need(r['source_bundle_id']==PARENT and r['condition_id']==condition['baseline_condition'],'Reference source mismatch')
        else:
            need(r['source_bundle_id']==manifest()['bundle_id'],'Fresh pilot source mismatch')
            need(r['condition_id']==condition['id'] and int(r['campaign_cell'])==identifier,'Pilot cell receipt mismatch')
    return {**r,'result_origin':'reused_verified_low_temperature' if condition['reuse'] else 'fresh_pilot'}

def run_cell(identifier):
    m=verify();ci,j,_=C.decode(identifier);condition,case=C.CONDITIONS[ci],C.CASES[j]
    locks=ROOT/'logs/cell_locks';locks.mkdir(parents=True,exist_ok=True)
    with (locks/f'{identifier}.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if validate(identifier):print('SKIP validated',identifier,flush=True);return
        if condition['reuse']:raise RuntimeError('Frozen reference missing/invalid; cannot silently replace it')
        p=C.output_path(identifier)
        if p.exists():p.rename(p.with_name(p.name+'.partial.'+str(time.time_ns())))
        env=dict(os.environ)
        env.update(MAPS=case['map'],RUNS='1',RUN_OFFSET=str(case['run']-1),LEVEL=str(condition['level']),DEPTH=str(condition['depth']),
            PREDICTION_BUDGET=str(condition['budget']),PREDICTION_SELECTION='nearest',FINISH_BEHAVIOR=condition['finish'],ZAP='false',
            STUCK_PATIENCE='0',TIME_MAX='1000',N_AGENTS='8',TEMPERATURE=str(condition['temperature']),ORDER='1,2,3,4,5,6,7,8',FALLBACK_PENALTY='inf',
            EVAL_STEPCOST='true',ROLLOUT_CHOICE='boltzmann',TIEBREAK='first',
            RUN_LABEL=condition['id']+'/'+case['map']+'_run'+str(case['run']-1),USE_TIMESTAMP='false',
            TRAJECTORY_LEVEL='summary',WRITE_SNAPSHOT='false',VERBOSE='false',DEBUG_EVAL='false')
        print('RUN',identifier,condition['id'],case['id'],'seed',case['seed'],flush=True)
        subprocess.run(['julia','--project=src','-t','1','src/main.jl'],cwd=ROOT,env=env,check=True)
        row=validate(identifier,require_bundle=False)
        if row is None:raise RuntimeError('Worker exited without a complete output')
        row.pop('result_origin',None)
        row.update(source_bundle_id=m['bundle_id'],parent_source_bundle_id=PARENT,campaign_cell=str(identifier),
            condition_id=condition['id'],pilot_case_id=case['id'],prediction_eligibility='all_present_v1',
            navigation='exact',crowd_placement='static',occupancy_cost='inf',unreachable_policy='uniform')
        tmp=p.with_name(p.name+'.receipt.tmp')
        with tmp.open('w',newline='') as f:
            w=csv.DictWriter(f,list(row));w.writeheader();w.writerow(row);f.flush();os.fsync(f.fileno())
        tmp.replace(p);assert validate(identifier)
        print('VALID',identifier,row['termination_reason'],flush=True)

def run_batch(path,index):
    batch=json.loads(Path(path).read_text())
    if batch['bundle_id']!=verify()['bundle_id']:raise ValueError('Batch source mismatch')
    if not 0<=index<len(batch['cells']):raise ValueError('Array task index out of range')
    run_cell(batch['cells'][index])

def status(base=None):
    verify();counts={};missing=[];invalid=[]
    for ci,c in enumerate(C.CONDITIONS):
        complete=unfinished=0
        for identifier in C.phase_cells(ci,1):
            try:r=validate(identifier,base)
            except (ValueError,KeyError,csv.Error,OSError) as e:invalid.append(dict(cell=identifier,error=str(e)));continue
            if r is None:missing.append(identifier);continue
            complete+=1;unfinished+=any(int(r[f'agent_{k}'])==-1 for k in range(1,9))
        counts[c['id']]=dict(valid=complete,expected=len(C.CASES),unfinished_runs=unfinished,reused=c['reuse'])
    print(json.dumps(dict(conditions=counts,missing_outputs=missing,invalid_inputs=invalid,
        warning='Selected congested maps plus controls: this pilot diagnoses mechanisms, not population failure rates or human fit.'),indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser();s=p.add_subparsers(dest='action',required=True);s.add_parser('verify')
    q=s.add_parser('status');q.add_argument('--results-root',type=Path)
    q=s.add_parser('run-cell');q.add_argument('cell',type=int)
    q=s.add_parser('run-batch');q.add_argument('batch');q.add_argument('index',type=int)
    a=p.parse_args()
    if a.action=='verify':print('Verified frozen selected-case pilot',verify()['bundle_id'],'216 cells:72 reused,144 new')
    elif a.action=='status':status(a.results_root)
    elif a.action=='run-cell':run_cell(a.cell)
    else:run_batch(a.batch,a.index)
