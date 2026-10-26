#!/usr/bin/env python3
"""Upload the immutable campaign and start its detached cluster-side feeder."""
import argparse,json,shlex,subprocess,tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--remote',default='julien10@orcd-login.mit.edu')
    p.add_argument('--batch-mode',action='store_true',help='Use existing authentication only; do not prompt')
    p.add_argument('--upload-only',action='store_true')
    p.add_argument('--partition',default='mit_normal')
    p.add_argument('--max-outstanding',type=int,default=400)
    a=p.parse_args();bundle=HERE/'bundle'
    subprocess.run(['python3',str(bundle/'experiment.py'),'verify'],check=True)
    identity=json.loads((bundle/'manifest.json').read_text())['bundle_id']
    relative='line-cutting-comprehensive-20261026/bundle_'+identity[:12]
    with tempfile.TemporaryDirectory(prefix='lines-campaign-',dir='/tmp') as tmp:
        socket=str(Path(tmp)/'ssh')
        ssh=['ssh','-o','ConnectTimeout=20','-o','ControlMaster=auto','-o','ControlPersist=600','-S',socket]
        if a.batch_mode:ssh+=['-o','BatchMode=yes']
        try:
            print('Authenticate to MIT and Duo normally. The feeder runs on the cluster after disconnecting.',flush=True)
            subprocess.run(ssh+[a.remote,'mkdir -p "$HOME/'+relative+'/data/simulations"'],check=True)
            subprocess.run(['rsync','-a','--checksum','--exclude=__pycache__','--exclude=data','--exclude=logs',
                '-e',shlex.join(ssh),str(bundle)+'/',a.remote+':'+relative+'/'],check=True)
            command='set -e\nmodule load miniforge\ncd "$HOME/'+relative+'"\npython3 experiment.py verify\n'
            if not a.upload_only:
                command+=shlex.join(['python3','feeder.py','start','--partition',a.partition,'--max-outstanding',str(a.max_outstanding)])+'\n'
            command+='python3 feeder.py status --brief\n'
            subprocess.run(ssh+[a.remote,shlex.join(['bash','-l','-c',command])],check=True)
        finally:
            subprocess.run(['ssh','-S',socket,'-O','exit',a.remote],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    print('Cluster folder: ~/'+relative)
    print('After reconnecting: module load miniforge; cd ~/'+relative+'; python3 feeder.py status --brief')

if __name__=='__main__':main()
