#!/usr/bin/env python3
"""Download only failed focal map/seeds plus their matched control logs.

Reads existing campaign CSVs and cluster trajectories. Never submits, cancels,
or changes simulations. MIT authentication is interactive and user-managed.
"""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import shlex
import subprocess
import tempfile

BUNDLE='b6c464e189ad87fc5a3245882607358bca397f34e66a8c757ff0bd2f7cb68fe6'
MODELS=('H1_b7','R1_b7','R2_b7')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repo',type=Path);p.add_argument('--remote',default='julien10@orcd-login.mit.edu')
    p.add_argument('--out',type=Path);a=p.parse_args()
    repo=a.repo or Path(__file__).resolve().parents[2]
    data=repo/'data/comprehensive_20261026'/BUNDLE[:12]
    cases=set()
    for model in MODELS:
        for path in (data/'simulations'/model).glob('*/raw/*.csv'):
            with path.open() as f:rows=list(csv.DictReader(f))
            if len(rows)!=1:continue
            r=rows[0]
            if int(r['run'])>4 or r.get('source_bundle_id')!=BUNDLE:continue
            if any(int(r[f'agent_{i}'])==-1 for i in range(1,9)):
                cases.add((r['map'],int(r['run'])))
    if not cases:raise RuntimeError('No failed focal first-four results found in the downloaded campaign')
    names=[f'{model}/{mp}_run{run-1}/raw/trajectories/trajectory_{mp}_run{run}.log'
           for mp,run in sorted(cases) for model in MODELS]
    out=a.out or data/'diagnostic_logs';out.mkdir(parents=True,exist_ok=True)
    remote_root='line-cutting-comprehensive-20261026/bundle_'+BUNDLE[:12]+'/data/simulations/'
    print(f'Downloading {len(names)} existing logs for {len(cases)} map/seeds; no jobs changed.',flush=True)
    with tempfile.TemporaryDirectory(prefix='lines-log-sync-',dir='/tmp') as tmp:
        socket=str(Path(tmp)/'ssh');ssh=['ssh','-o','ControlMaster=auto','-o','ControlPersist=600','-S',socket]
        filelist=Path(tmp)/'files.txt';filelist.write_text('\n'.join(names)+'\n')
        try:
            subprocess.run(ssh+[a.remote,'true'],check=True)
            result=subprocess.run(['rsync','-a','--files-from='+str(filelist),'-e',shlex.join(ssh),
                                   a.remote+':'+remote_root,str(out)+'/'])
            if result.returncode not in (0,23):raise RuntimeError('Trajectory transfer failed')
        finally:
            subprocess.run(['ssh','-S',socket,'-O','exit',a.remote],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    missing=[n for n in names if not (out/n).is_file()]
    receipt=dict(source_bundle_id=BUNDLE,map_seed_cases=sorted(cases),requested_logs=names,missing=missing,
        files_sha256={n:hashlib.sha256((out/n).read_bytes()).hexdigest() for n in names if (out/n).is_file()},
        simulations_changed=False)
    (out/'receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print('Diagnostic logs downloaded to:',out)
    print('Available:',len(names)-len(missing),'/',len(names),'missing:',missing)

if __name__=='__main__':main()
