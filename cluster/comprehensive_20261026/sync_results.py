#!/usr/bin/env python3
"""Download campaign/pilot results and live queue status through one MIT login."""
import argparse,collections,json,re,shlex,subprocess,tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent

def receipt(repo,kit,prefix):
    value=json.loads((repo/'cluster'/kit/'last_launch.json').read_text())
    identity=value['bundle_id'];relative=value['remote_folder']
    if not re.fullmatch(r'[0-9a-f]{64}',identity) or relative!=prefix+'/bundle_'+identity[:12]:
        raise ValueError('Unexpected launch receipt for '+kit)
    return identity,relative

def pilot_sync(ssh,remote,repo,kit,prefix,datafolder):
    identity,relative=receipt(repo,kit,prefix)
    target=repo/'data'/datafolder/identity[:12]
    for directory in ['data/simulations','references','logs']:
        dest=target/directory;dest.mkdir(parents=True,exist_ok=True)
        subprocess.run(['rsync','-a','--prune-empty-dirs','--include=*/','--include=*.csv','--include=*.json',
            '--include=feeder.log','--exclude=*','-e',shlex.join(ssh),remote+':'+relative+'/'+directory+'/',str(dest)+'/'],check=True)
    for name in ['manifest.json','design.json']:
        subprocess.run(['rsync','-a','-e',shlex.join(ssh),remote+':'+relative+'/'+name,str(target/name)],check=True)
    if json.loads((target/'manifest.json').read_text())['bundle_id']!=identity:
        raise ValueError('Pilot source receipt mismatch: '+kit)
    print('Pilot downloaded to:',target)
    return target/'logs/state.json'

def queue_summary(output):
    groups={}
    for line in output.splitlines():
        fields=line.split('|',2)
        if len(fields)!=3:raise ValueError('Unexpected queue row: '+line)
        name,state,reason=fields
        group=next((label for prefix,label in [('c26_','main'),('jam11_','jams'),('tmp11_','temperature')] if name.startswith(prefix)),'other')
        entry=groups.setdefault(group,dict(states={},pending_reasons={}))
        entry['states'][state]=entry['states'].get(state,0)+1
        if state=='PENDING':entry['pending_reasons'][reason]=entry['pending_reasons'].get(reason,0)+1
    return groups

def print_state(label,path):
    if not path.exists():print(label+': no saved controller state');return
    state=json.loads(path.read_text())
    keys=['phase','heartbeat_utc','host','pid','complete','expected','unfinished_runs','stop_requested','blocked_conditions']
    print(label+':',json.dumps({k:state.get(k) for k in keys},indent=2))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--remote',default='julien10@orcd-login.mit.edu');p.add_argument('--logs',action='store_true')
    p.add_argument('--out',type=Path)
    p.add_argument('--check-jam-pilot',action='store_true')
    p.add_argument('--check-temperature-pilot',action='store_true')
    a=p.parse_args();repo=HERE.parents[1];identity=json.loads((HERE/'bundle/manifest.json').read_text())['bundle_id']
    relative='line-cutting-comprehensive-20261026/bundle_'+identity[:12]
    target=a.out or repo/'data/comprehensive_20261026'/identity[:12]
    (target/'simulations').mkdir(parents=True,exist_ok=True);states=[]
    with tempfile.TemporaryDirectory(prefix='lines-campaign-sync-',dir='/tmp') as tmp:
        socket=str(Path(tmp)/'ssh');ssh=['ssh','-o','ControlMaster=auto','-o','ControlPersist=600','-S',socket]
        try:
            subprocess.run(ssh+[a.remote,'true'],check=True)
            cmd=['rsync','-a','--prune-empty-dirs','--include=*/','--include=*.csv']
            if a.logs:cmd.append('--include=*.log')
            cmd+=['--exclude=*','-e',shlex.join(ssh),a.remote+':'+relative+'/data/simulations/',str(target/'simulations')+'/']
            subprocess.run(cmd,check=True)
            for name in ['manifest.json','SCORING_PLAN.json']:
                subprocess.run(['rsync','-a','-e',shlex.join(ssh),a.remote+':'+relative+'/'+name,str(target/name)],check=True)
            (target/'controller').mkdir(exist_ok=True)
            subprocess.run(['rsync','-a','--include=state.json','--include=feeder_config.json','--include=feeder.log',
                '--exclude=*','-e',shlex.join(ssh),a.remote+':'+relative+'/logs/',str(target/'controller')+'/'],check=True)
            (target/'controller/batches').mkdir(exist_ok=True)
            subprocess.run(['rsync','-a','--prune-empty-dirs','--include=*/','--include=*.json','--exclude=*',
                '-e',shlex.join(ssh),a.remote+':'+relative+'/logs/batches/',str(target/'controller/batches')+'/'],check=True)
            states.append(('main',target/'controller/state.json'))
            if a.check_jam_pilot:
                states.append(('jams',pilot_sync(ssh,a.remote,repo,'rollout_jam_pilot_20261102','line-cutting-rollout-jams-20261102','rollout_jam_pilot_20261102')))
            if a.check_temperature_pilot:
                states.append(('temperature',pilot_sync(ssh,a.remote,repo,'temperature_pilot_20261102','line-cutting-temperature-20261102','temperature_pilot_20261102')))
            from datetime import datetime,timezone
            username=a.remote.split('@')[0]
            command=shlex.join(['squeue','-h','-r','-u',username,'-o','%j|%T|%R'])
            q=subprocess.run(ssh+[a.remote,command],capture_output=True,text=True,check=True)
            status=dict(downloaded_utc=datetime.now(timezone.utc).isoformat(),groups=queue_summary(q.stdout))
            (target/'controller/live_queue_summary.json').write_text(json.dumps(status,indent=2)+'\n')
            print('Live queue:',json.dumps(status,indent=2))
        finally:subprocess.run(['ssh','-S',socket,'-O','exit',a.remote],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    if json.loads((target/'manifest.json').read_text())['bundle_id']!=identity:raise RuntimeError('Downloaded source receipt mismatch')
    print('Results downloaded to:',target)
    for label,path in states:print_state(label,path)

if __name__=='__main__':main()
