#!/usr/bin/env python3
"""Download separately namespaced temperature results through one MIT login."""
import argparse
import json
import shlex
import subprocess
import tempfile
from pathlib import Path
from upload_and_start import remote_path

HERE=Path(__file__).resolve().parent


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo',type=Path,default=HERE.parents[1])
    parser.add_argument('--remote');parser.add_argument('--logs',action='store_true')
    parser.add_argument('--profile',choices=['main-t02','t01-jams'])
    args=parser.parse_args()
    receipt=json.loads((HERE/'last_launch.json').read_text())
    remote=args.remote or receipt['remote']
    profiles=[e for e in receipt['profiles'] if not args.profile or e['profile']==args.profile]
    if not profiles:raise ValueError('No launch receipt for requested profile')
    with tempfile.TemporaryDirectory(prefix='lines-temperature-sync-',dir='/tmp') as temp:
        socket=str(Path(temp)/'ssh')
        ssh=['ssh','-o','ConnectTimeout=20','-o','ControlMaster=auto','-o','ControlPersist=600','-S',socket]
        try:
            subprocess.run(ssh+[remote,'true'],check=True)
            for entry in profiles:
                relative=remote_path(entry['profile'],entry['bundle_id'])
                if entry['remote_folder']!=relative:raise ValueError('Launch receipt folder mismatch')
                target=args.repo/'data/temperature_main_20261103'/entry['profile']/entry['bundle_id'][:12]
                (target/'simulations').mkdir(parents=True,exist_ok=True)
                cmd=['rsync','-a','--prune-empty-dirs','--include=*/','--include=*.csv']
                if args.logs:cmd+=['--include=*.log']
                cmd+=['--exclude=*','-e',shlex.join(ssh),remote+':'+relative+'/data/simulations/',str(target/'simulations')+'/']
                subprocess.run(cmd,check=True)
                for name in ['manifest.json','design.json','SCORING_PLAN.json']:
                    subprocess.run(['rsync','-a','-e',shlex.join(ssh),remote+':'+relative+'/'+name,str(target/name)],check=True)
                (target/'controller/batches').mkdir(parents=True,exist_ok=True)
                subprocess.run(['rsync','-a','--include=state.json','--include=feeder_config.json','--include=feeder.log',
                    '--exclude=*','-e',shlex.join(ssh),remote+':'+relative+'/logs/',str(target/'controller')+'/'],check=True)
                subprocess.run(['rsync','-a','--prune-empty-dirs','--include=*/','--include=*.json','--exclude=*',
                    '-e',shlex.join(ssh),remote+':'+relative+'/logs/batches/',str(target/'controller/batches')+'/'],check=True)
                manifest=json.loads((target/'manifest.json').read_text())
                if manifest['bundle_id']!=entry['bundle_id']:raise ValueError('Downloaded source receipt mismatch')
                print('Downloaded',entry['profile'],'to',target)
                status=target/'controller/state.json'
                if status.exists():
                    value=json.loads(status.read_text())
                    print(json.dumps({k:value.get(k) for k in ['phase','heartbeat_utc','seed_phase','complete','expected',
                        'unfinished_runs','blocked_conditions','stop_requested']},indent=2))
        finally:
            subprocess.run(['ssh','-S',socket,'-O','exit',remote],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    return 0


if __name__=='__main__':raise SystemExit(main())
