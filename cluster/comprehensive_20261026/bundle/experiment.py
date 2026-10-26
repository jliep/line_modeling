#!/usr/bin/env python3
"""Frozen simulation worker and output validator. Never interprets missing files as failure."""
import argparse,csv,fcntl,hashlib,json,math,os,subprocess,time
from pathlib import Path
from datetime import datetime,timezone
import campaign as C

ROOT=C.ROOT

def now():return datetime.now(timezone.utc).isoformat()

def atomic(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(path.name+'.%d.tmp'%os.getpid())
    with tmp.open('w') as f:
        json.dump(value,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
    os.replace(str(tmp),str(path))

def manifest():return json.loads((ROOT/'manifest.json').read_text())

def verify():
    data=manifest()
    identity=hashlib.sha256(json.dumps(data['sha256'],sort_keys=True).encode()).hexdigest()
    if identity!=data['bundle_id']:raise ValueError('Manifest identity mismatch')
    if data['conditions']!=C.CONDITIONS or data['maps']!=C.MAPS or data['expected_simulations']!=C.EXPECTED:
        raise ValueError('Condition catalogue differs from frozen manifest')
    for name,digest in data['sha256'].items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=digest:
            raise ValueError('Frozen bundle changed: '+name)
    return data

def validate(identifier,base=None,require_bundle=True):
    path=C.output_path(identifier,base)
    if not path.is_file():return None
    with path.open() as f:
        rows=list(csv.DictReader(f))
    if not rows:return None
    if len(rows)!=1:raise ValueError('Expected one CSV row: '+str(path))
    r=rows[0]
    if require_bundle and not r.get('source_bundle_id'):return None
    ci,mi,ri=C.decode(identifier);condition=C.CONDITIONS[ci]
    def need(ok,message):
        if not ok:raise ValueError(message+': '+str(path))
    need((r['map'],int(r['run']),int(r['seed']))==(C.MAPS[mi],ri+1,C.seed(mi,ri)),'Map/seed mismatch')
    need((int(r['level']),int(r['depth']),int(r['prediction_budget']))==(condition['level'],condition['depth'],condition['budget']),'Reasoning mismatch')
    need(r['prediction_selection']==C.SELECTION[condition['selector']],'Selector mismatch')
    need(r['finish_behavior']=='park' and r['zap'].lower()=='false','Finish mismatch')
    need(r['parking_rule']=='shortest_round_start_v1','Parking rule mismatch')
    need(r['stuck_patience']=='0' and float(r['temperature'])==.0001,'Stop/temperature mismatch')
    need(r['fallback_penalty'].lower()=='inf' and r['eval_stepcost'].lower()=='true','Evaluation mismatch')
    need(r['rollout_choice']=='boltzmann' and r['tiebreak']=='first','Choice mismatch')
    need(r['order'].replace(' ','')=='[1,2,3,4,5,6,7,8]','Priority mismatch')
    need(int(r['time_max'])==1000 and int(r['n_agents'])==8,'World mismatch')
    need(r.get('decision_diagnostics')=='actual_policy_view_v1','Diagnostics missing')
    values=[int(r['agent_%d'%k]) for k in range(1,9)]
    need(all(v==-1 or 1<=v<=1000 for v in values),'Invalid deposit times')
    elapsed=float(r['run_elapsed_seconds'])
    need(math.isfinite(elapsed) and elapsed>0,'Invalid runtime')
    if -1 in values:
        need(r['termination_reason']=='horizon' and int(r['rounds_executed'])==1000,'Invalid censored outcome')
    else:
        need(r['termination_reason']=='all_deposited' and int(r['rounds_executed'])==max(values),'Invalid completion metadata')
    if require_bundle:
        need(r['source_bundle_id']==manifest()['bundle_id'],'Source receipt mismatch')
        need(int(r['campaign_cell'])==identifier and r['condition_id']==condition['id'],'Cell receipt mismatch')
    return r

def run_cell(identifier):
    data=verify();ci,mi,ri=C.decode(identifier);c=C.CONDITIONS[ci]
    locks=ROOT/'logs/cell_locks';locks.mkdir(parents=True,exist_ok=True)
    with (locks/('%d.lock'%identifier)).open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if validate(identifier):print('SKIP validated',identifier,flush=True);return
        path=C.output_path(identifier)
        if path.exists():path.rename(path.with_name(path.name+'.partial.'+str(time.time_ns())))
        env=dict(os.environ)
        env.update(MAPS=C.MAPS[mi],RUNS='1',RUN_OFFSET=str(ri),LEVEL=str(c['level']),DEPTH=str(c['depth']),
            PREDICTION_BUDGET=str(c['budget']),PREDICTION_SELECTION=c['selector'],
            FINISH_BEHAVIOR='park',ZAP='false',STUCK_PATIENCE='0',TEMPERATURE='.0001',
            ORDER='1,2,3,4,5,6,7,8',FALLBACK_PENALTY='inf',EVAL_STEPCOST='true',
            ROLLOUT_CHOICE='boltzmann',TIEBREAK='first',RUN_LABEL=c['id']+'/'+C.MAPS[mi]+'_run'+str(ri),
            USE_TIMESTAMP='false',TRAJECTORY_LEVEL='summary',WRITE_SNAPSHOT='false',VERBOSE='false',DEBUG_EVAL='false')
        print('RUN cell=%d condition=%s map=%s CSV-run=%d seed=%d'%(identifier,c['id'],C.MAPS[mi],ri+1,C.seed(mi,ri)),flush=True)
        subprocess.run(['julia','--project=src','-t','1','src/main.jl'],cwd=str(ROOT),env=env,check=True)
        row=validate(identifier,require_bundle=False)
        if row is None:raise RuntimeError('Julia exited without a complete result')
        row.update(source_bundle_id=data['bundle_id'],campaign_cell=str(identifier),condition_id=c['id'],
                   prediction_eligibility='all_present_v1',navigation='exact',crowd_placement='static',
                   occupancy_cost='inf',unreachable_policy='uniform')
        tmp=path.with_name(path.name+'.receipt.tmp')
        with tmp.open('w',newline='') as f:
            writer=csv.DictWriter(f,list(row));writer.writeheader();writer.writerow(row)
            f.flush();os.fsync(f.fileno())
        os.replace(str(tmp),str(path))
        if validate(identifier) is None:raise RuntimeError('Atomic source receipt missing')
        print('VALID',identifier,row['termination_reason'],flush=True)

def run_batch(path,index):
    batch=json.loads(Path(path).read_text())
    if batch['bundle_id']!=verify()['bundle_id']:raise ValueError('Batch belongs to another source')
    if not 0<=index<len(batch['cells']):raise ValueError('Array index outside batch')
    run_cell(batch['cells'][index])

def main():
    p=argparse.ArgumentParser(description=__doc__);s=p.add_subparsers(dest='action',required=True)
    s.add_parser('verify')
    b=s.add_parser('run-batch');b.add_argument('batch');b.add_argument('index',type=int)
    r=s.add_parser('run-cell');r.add_argument('cell',type=int)
    a=p.parse_args()
    if a.action=='verify':print('Verified frozen bundle',verify()['bundle_id'],C.EXPECTED,'simulations')
    elif a.action=='run-batch':run_batch(a.batch,a.index)
    else:run_cell(a.cell)

if __name__=='__main__':main()
