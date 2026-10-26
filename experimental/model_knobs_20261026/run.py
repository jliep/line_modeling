#!/usr/bin/env python3
"""Run separately labelled model assumptions without altering the frozen sweep."""
import argparse,datetime,json,os,re,subprocess
from pathlib import Path
HERE=Path(__file__).resolve().parent
NAVIGATION={'exact':'Shortest weighted route in the declared frozen planning view.',
    'manhattan':'Wall-blind lower bound over all well/tank alternatives and water phases.',
    'lookahead:K':'Search up to K own action transitions, then use the wall-blind remaining-cost estimate.'}

def configuration(a):
    if a.model=='L0':level,depth=0,0
    else:
        m=re.fullmatch(r'([HR])([1-7])',a.model)
        if not m or (m[1]=='R' and int(m[2])>2):raise ValueError('Model must be L0, H1-H7 or R1-R2')
        level=int(m[2])-1;depth=1 if m[1]=='H' else 2
    cost=float(a.occupancy_cost)
    if cost<0 or cost!=cost:raise ValueError('Occupancy cost must be nonnegative or Inf')
    if a.navigation not in ('exact','manhattan') and not re.fullmatch(r'lookahead:\d+',a.navigation):
        raise ValueError('Navigation must be exact, manhattan or lookahead:K')
    if a.runs<1 or a.run_offset<0:raise ValueError('Runs must be positive, offset nonnegative')
    if a.temperature<0:raise ValueError('Temperature must be nonnegative')
    stem=a.label or '_'.join([a.model,'b'+str(a.budget),a.selection,a.crowd_placement,'p'+str(cost),a.unreachable_policy,a.navigation.replace(':','')])
    label=stem+'_'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    return dict(LEVEL=str(level),DEPTH=str(depth),PREDICTION_BUDGET=str(a.budget),PREDICTION_SELECTION=a.selection,
        CROWD_PLACEMENT=a.crowd_placement,OCCUPANCY_COST=str(cost),UNREACHABLE_POLICY=a.unreachable_policy,NAVIGATION=a.navigation,
        MAPS=a.maps,RUNS=str(a.runs),RUN_OFFSET=str(a.run_offset),TEMPERATURE=str(a.temperature),
        FINISH_BEHAVIOR='park',ZAP='false',STUCK_PATIENCE='0',FALLBACK_PENALTY='inf',EVAL_STEPCOST='true',
        ROLLOUT_CHOICE='boltzmann',TIEBREAK='first',ORDER='1,2,3,4,5,6,7,8',RUN_LABEL=label,USE_TIMESTAMP='false',
        TRAJECTORY_LEVEL='summary',WRITE_SNAPSHOT='true',MODEL_KNOBS_RESULTS_ROOT=str(a.out.resolve()))

def parser():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--model',default='H1');p.add_argument('--budget',type=int,choices=range(8),default=7)
    p.add_argument('--selection',choices=('nearest','queue'),default='nearest')
    p.add_argument('--crowd-placement',choices=('static','ballistic'),default='static')
    p.add_argument('--occupancy-cost',default='inf')
    p.add_argument('--unreachable-policy',choices=('uniform','wait','follow'),default='uniform')
    p.add_argument('--navigation',default='exact');p.add_argument('--maps',default='no_line_2')
    p.add_argument('--runs',type=int,default=1);p.add_argument('--run-offset',type=int,default=0)
    p.add_argument('--temperature',type=float,default=.0001);p.add_argument('--label')
    p.add_argument('--out',type=Path,default=HERE.parents[1]/'data/model_knobs_20261026')
    p.add_argument('--julia',default=os.environ.get('JULIA_EXECUTABLE','julia'))
    p.add_argument('--dry-run',action='store_true');p.add_argument('--list-navigation',action='store_true')
    return p

def main():
    a=parser().parse_args()
    if a.list_navigation:print(json.dumps(NAVIGATION,indent=2));return
    config=configuration(a)
    print(json.dumps(config,indent=2),flush=True)
    if not a.dry_run:
        subprocess.run([a.julia,'--project='+str(HERE/'src'),'-t','1',str(HERE/'src/main.jl')],
                       cwd=str(HERE),env=dict(os.environ,**config),check=True)

if __name__=='__main__':main()
