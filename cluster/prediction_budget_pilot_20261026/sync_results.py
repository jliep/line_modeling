#!/usr/bin/env python3
"""Download the 16 pilot CSVs and optionally trajectories/Slurm logs."""
import argparse,json,os
from pathlib import Path
import shlex,subprocess,tempfile
HERE=Path(__file__).resolve().parent

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--remote',default='julien10@orcd-login.mit.edu')
    p.add_argument('--logs',action='store_true')
    args=p.parse_args()
    identity=json.loads((HERE/'bundle/manifest.json').read_text())['bundle_id']
    relative='line-cutting-budget-pilot-20261026/bundle_'+identity[:12]
    target=HERE.parents[1]/'data/prediction_budget_pilot_20261026'/identity[:12]
    (target/'simulations').mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='lines-budget-sync-',dir='/tmp') as temp:
        socket=str(Path(temp)/'ssh')
        ssh=['ssh','-o','ControlMaster=auto','-o','ControlPersist=600','-S',socket]
        try:
            subprocess.run(ssh+[args.remote,'true'],check=True)
            cmd=['rsync','-a','--prune-empty-dirs','--include=*/','--include=*.csv']
            if args.logs:cmd.append('--include=*.log')
            cmd+=['--exclude=*','-e',shlex.join(ssh),args.remote+':'+relative+'/data/simulations/',str(target/'simulations')+'/']
            subprocess.run(cmd,check=True)
            subprocess.run(['rsync','-a','-e',shlex.join(ssh),args.remote+':'+relative+'/manifest.json',str(target/'manifest.json')],check=True)
            if args.logs:
                (target/'slurm_logs').mkdir(exist_ok=True)
                subprocess.run(['rsync','-a','--prune-empty-dirs','--include=*/','--include=*.out','--include=*.err',
                                '--include=submissions.json','--exclude=*','-e',shlex.join(ssh),
                                args.remote+':'+relative+'/logs/',str(target/'slurm_logs')+'/'],check=True)
        finally:
            subprocess.run(['ssh','-S',socket,'-O','exit',args.remote],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    if json.loads((target/'manifest.json').read_text())['bundle_id']!=identity:
        raise RuntimeError('Downloaded manifest belongs to another source bundle')
    subprocess.run(['python3',str(HERE/'bundle/experiment.py'),'status'],
                   env=dict(os.environ,BUDGET_RESULTS_ROOT=str(target/'simulations')),check=True)
    print('Downloaded results: '+str(target))
if __name__=='__main__':main()
