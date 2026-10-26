#!/usr/bin/env python3
"""Download validated campaign CSVs and provenance; trajectories are optional."""
import argparse,json,shlex,subprocess,tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--remote',default='julien10@orcd-login.mit.edu');p.add_argument('--logs',action='store_true')
    p.add_argument('--out',type=Path)
    a=p.parse_args();identity=json.loads((HERE/'bundle/manifest.json').read_text())['bundle_id']
    relative='line-cutting-comprehensive-20261026/bundle_'+identity[:12]
    target=a.out or HERE.parents[1]/'data/comprehensive_20261026'/identity[:12]
    (target/'simulations').mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='lines-campaign-sync-',dir='/tmp') as tmp:
        socket=str(Path(tmp)/'ssh');ssh=['ssh','-o','ControlMaster=auto','-o','ControlPersist=600','-S',socket]
        try:
            subprocess.run(ssh+[a.remote,'true'],check=True)
            cmd=['rsync','-a','--prune-empty-dirs','--include=*/','--include=*.csv']
            if a.logs:cmd.append('--include=*.log')
            cmd+=['--exclude=*','-e',shlex.join(ssh),a.remote+':'+relative+'/data/simulations/',str(target/'simulations')+'/']
            subprocess.run(cmd,check=True)
            subprocess.run(['rsync','-a','-e',shlex.join(ssh),a.remote+':'+relative+'/manifest.json',str(target/'manifest.json')],check=True)
            subprocess.run(['rsync','-a','-e',shlex.join(ssh),a.remote+':'+relative+'/SCORING_PLAN.json',str(target/'SCORING_PLAN.json')],check=True)
            (target/'controller').mkdir(exist_ok=True)
            subprocess.run(['rsync','-a','--include=state.json','--include=feeder_config.json','--include=feeder.log',
                '--exclude=*','-e',shlex.join(ssh),a.remote+':'+relative+'/logs/',str(target/'controller')+'/'],check=True)
            (target/'controller/batches').mkdir(exist_ok=True)
            subprocess.run(['rsync','-a','--prune-empty-dirs','--include=*/','--include=*.json','--exclude=*',
                '-e',shlex.join(ssh),a.remote+':'+relative+'/logs/batches/',str(target/'controller/batches')+'/'],check=True)
        finally:subprocess.run(['ssh','-S',socket,'-O','exit',a.remote],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    if json.loads((target/'manifest.json').read_text())['bundle_id']!=identity:raise RuntimeError('Downloaded source receipt mismatch')
    print('Results downloaded to:',target)

if __name__=='__main__':main()
