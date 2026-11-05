#!/usr/bin/env python3
"""Download the temperature pilot results, keeping references and provenance."""
import argparse,json,shlex,subprocess,tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--remote',default='julien10@orcd-login.mit.edu')
    p.add_argument('--logs',action='store_true');a=p.parse_args()
    receipt=json.loads((HERE/'last_launch.json').read_text());identity=receipt['bundle_id'];relative=receipt['remote_folder']
    target=HERE.parents[1]/'data/temperature_pilot_20261102'/identity[:12]
    target.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='lines-temperature-sync-',dir='/tmp') as tmp:
        socket=str(Path(tmp)/'ssh');ssh=['ssh','-o','ControlMaster=auto','-o','ControlPersist=600','-S',socket]
        try:
            subprocess.run(ssh+[a.remote,'true'],check=True)
            for directory in ['data/simulations','references','logs']:
                dest=target/directory;dest.mkdir(parents=True,exist_ok=True)
                args=['rsync','-a','--prune-empty-dirs','--include=*/','--include=*.csv','--include=*.json']
                if a.logs:args+=['--include=*.log','--include=*.out','--include=*.err']
                args+=['--exclude=*','-e',shlex.join(ssh),a.remote+':'+relative+'/'+directory+'/',str(dest)+'/']
                subprocess.run(args,check=True)
            for name in ['manifest.json','design.json']:
                subprocess.run(['rsync','-a','-e',shlex.join(ssh),a.remote+':'+relative+'/'+name,str(target/name)],check=True)
        finally:subprocess.run(['ssh','-S',socket,'-O','exit',a.remote],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    if json.loads((target/'manifest.json').read_text())['bundle_id']!=identity:raise ValueError('Source receipt mismatch')
    print('Temperature-pilot results downloaded to:',target)

if __name__=='__main__':main()
