#!/usr/bin/env python3
"""Build and start the separate T=.2 campaign, optionally with a nine-case T=.1 check."""
import argparse
from datetime import datetime,timezone
import json
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from build_bundle import build

HERE=Path(__file__).resolve().parent
PREFIX='line-cutting-temperature-20261103'


def remote_path(profile,identity):
    if profile not in ['main-t02','t01-jams'] or not re.fullmatch('[0-9a-f]{64}',identity):
        raise ValueError('Invalid frozen temperature bundle identity')
    return PREFIX+'/'+profile+'/bundle_'+identity[:12]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo',type=Path,default=HERE.parents[1])
    parser.add_argument('--remote',default='julien10@orcd-login.mit.edu')
    parser.add_argument('--profile',choices=['main-t02','t01-jams'],default='main-t02')
    parser.add_argument('--include-t01-jams',action='store_true',help='Also run the separate nine-case T=.1 diagnostic, with one MIT login')
    parser.add_argument('--upload-only',action='store_true')
    parser.add_argument('--batch-mode',action='store_true')
    parser.add_argument('--partition',default='mit_normal')
    parser.add_argument('--max-outstanding',type=int,default=100)
    args=parser.parse_args()
    if not re.fullmatch('[A-Za-z0-9_.-]+@[A-Za-z0-9.-]+',args.remote):raise ValueError('Expected username@hostname')
    if args.max_outstanding<1:raise ValueError('Queue cap must be positive')
    profiles=[args.profile]
    if args.include_t01_jams and 't01-jams' not in profiles:profiles.append('t01-jams')
    receipt=dict(created_utc=datetime.now(timezone.utc).isoformat(),remote=args.remote,profiles=[])
    with tempfile.TemporaryDirectory(prefix='lines-temperature-main-',dir='/tmp') as folder:
        folder=Path(folder);payloads=[]
        for profile in profiles:
            target=folder/profile
            manifest=build(args.repo,target,profile)
            subprocess.run([sys.executable,str(target/'experiment.py'),'verify'],check=True)
            entry=dict(profile=profile,bundle_id=manifest['bundle_id'],remote_folder=remote_path(profile,manifest['bundle_id']),
                       expected=manifest['expected_simulations'],temperature=manifest['temperature'],
                       status='READY_NOT_UPLOADED')
            receipt['profiles'].append(entry);payloads.append((target,entry))
        receipt_path=HERE/'last_launch.json'
        receipt_path.write_text(json.dumps(receipt,indent=2)+'\n')
        socket=str(folder/'ssh')
        ssh=['ssh','-o','ConnectTimeout=20','-o','ControlMaster=auto','-o','ControlPersist=600','-S',socket]
        if args.batch_mode:ssh+=['-o','BatchMode=yes']
        try:
            print('Authenticate once to MIT/Duo. Existing cold-campaign jobs and results are unchanged.',flush=True)
            # The diagnostic is uploaded first so its very small queue can start promptly.
            for payload,entry in sorted(payloads,key=lambda item:item[1]['profile']!='t01-jams'):
                relative=entry['remote_folder']
                subprocess.run(ssh+[args.remote,'mkdir -p "$HOME/'+relative+'/data/simulations"'],check=True)
                subprocess.run(['rsync','-a','--checksum','--exclude=__pycache__','--exclude=data','--exclude=logs',
                                '-e',shlex.join(ssh),str(payload)+'/',args.remote+':'+relative+'/'],check=True)
                entry['status']='UPLOADED'
                receipt_path.write_text(json.dumps(receipt,indent=2)+'\n')
                command='set -e\nmodule load miniforge\ncd "$HOME/'+relative+'"\npython3 experiment.py verify\n'
                if not args.upload_only:
                    diagnostic=entry['profile']=='t01-jams'
                    command+=shlex.join(['python3','feeder.py','start','--partition',args.partition,
                        '--max-outstanding',str(args.max_outstanding),
                        '--max-active-conditions','2' if diagnostic else '5',
                        '--array-concurrency','2' if diagnostic else '4',
                        '--batch-size','4' if diagnostic else '16'])+'\n'
                command+='python3 feeder.py status --brief\n'
                subprocess.run(ssh+[args.remote,shlex.join(['bash','-l','-c',command])],check=True)
                entry['status']='UPLOADED' if args.upload_only else 'CONTROLLER_START_REQUESTED'
                receipt_path.write_text(json.dumps(receipt,indent=2)+'\n')
        finally:
            subprocess.run(['ssh','-S',socket,'-O','exit',args.remote],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    for entry in receipt['profiles']:
        print(entry['profile']+': ~/'+entry['remote_folder'])
    print('Check the printed initial state, then feeder.py status --brief and logs/feeder.log before disconnecting.')
    return 0


if __name__=='__main__':raise SystemExit(main())
