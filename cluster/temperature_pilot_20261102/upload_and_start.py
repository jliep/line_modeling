#!/usr/bin/env python3
"""Build, validate, upload and start the small matched temperature pilot."""
import argparse,json,shlex,subprocess,tempfile
from pathlib import Path
from build_bundle import build
HERE=Path(__file__).resolve().parent

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--repo',type=Path)
    p.add_argument('--remote',default='julien10@orcd-login.mit.edu');p.add_argument('--batch-mode',action='store_true')
    p.add_argument('--upload-only',action='store_true');p.add_argument('--partition',default='mit_normal')
    a=p.parse_args();repo=a.repo or HERE.parents[1]
    with tempfile.TemporaryDirectory(prefix='lines-temperature-pilot-',dir='/tmp') as temp:
        payload=Path(temp)/'bundle';m=build(repo,payload)
        subprocess.run(['python3',str(payload/'experiment.py'),'verify'],check=True)
        # Reindex also verifies all72 immutable reused baseline settings.
        subprocess.run(['python3',str(payload/'feeder.py'),'reindex'],check=True)
        identity=m['bundle_id'];relative='line-cutting-temperature-20261102/bundle_'+identity[:12]
        receipt=dict(bundle_id=identity,remote_folder=relative,expected=216,reused=72,new=144,
                     status='READY_NOT_SUBMITTED',remote=a.remote)
        (HERE/'last_launch.json').write_text(json.dumps(receipt,indent=2)+'\n')
        socket=str(Path(temp)/'ssh');ssh=['ssh','-o','ConnectTimeout=20','-o','ControlMaster=auto','-o','ControlPersist=600','-S',socket]
        if a.batch_mode:ssh+=['-o','BatchMode=yes']
        try:
            print('Authenticate to MIT/Duo normally. This creates a separate pilot; the paused main feeder stays paused and existing jobs are unchanged.',flush=True)
            subprocess.run(ssh+[a.remote,'mkdir -p "$HOME/'+relative+'"'],check=True)
            subprocess.run(['rsync','-a','--checksum','--exclude=__pycache__','--exclude=data','--exclude=logs',
                            '-e',shlex.join(ssh),str(payload)+'/',a.remote+':'+relative+'/'],check=True)
            cmd='set -e\nmodule load miniforge\ncd "$HOME/'+relative+'"\npython3 experiment.py verify\n'
            if not a.upload_only:
                cmd+=shlex.join(['python3','feeder.py','start','--partition',a.partition,
                    '--max-active-conditions','2','--array-concurrency','1','--batch-size','4','--max-outstanding','400'])+'\n'
            cmd+='python3 feeder.py status --brief\n'
            subprocess.run(ssh+[a.remote,shlex.join(['bash','-l','-c',cmd])],check=True)
            receipt['status']='UPLOADED' if a.upload_only else 'CONTROLLER_START_REQUESTED'
            (HERE/'last_launch.json').write_text(json.dumps(receipt,indent=2)+'\n')
        finally:subprocess.run(['ssh','-S',socket,'-O','exit',a.remote],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    print('Pilot cluster folder: ~/'+relative)
    print('After reconnecting: module load miniforge; cd ~/'+relative+'; python3 feeder.py status --brief')
    print('Confirm a fresh heartbeat and accepted job IDs in logs/feeder.log; then you can disconnect.')

if __name__=='__main__':main()
