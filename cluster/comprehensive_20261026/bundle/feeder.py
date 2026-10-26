#!/usr/bin/env python3
"""Restartable cluster-side submission controller. No simulation runs on a login node."""
import argparse,fcntl,getpass,json,os,re,signal,socket,sqlite3,subprocess,sys,time,uuid
from pathlib import Path
from datetime import datetime,timezone,timedelta
import campaign as C
import experiment as E

ROOT=C.ROOT
LOGS=ROOT/'logs'
ACTIVE={'PENDING','RUNNING','COMPLETING','CONFIGURING','REQUEUED','RESIZING','SUSPENDED','REQUEUE_FED','REQUEUE_HOLD'}
RETRYABLE={'TIMEOUT','OUT_OF_MEMORY','NODE_FAIL','PREEMPTED','BOOT_FAIL'}
QUOTA=('QOSMaxSubmit','AssocMaxSubmit','MaxSubmitJob','QOSMaxJobs')

def command(args,timeout=90):
    return subprocess.run(args,text=True,capture_output=True,timeout=timeout)

def read(path,default=None):return json.loads(path.read_text()) if path.exists() else default

def queue_rows(text):
    rows=[]
    for line in text.splitlines():
        if not line.strip():continue
        fields=[x.strip() for x in line.split('|')]
        if len(fields)!=4:raise ValueError('Unrecognized squeue row: '+line)
        rows.append(dict(job=fields[0],index=int(fields[1]) if fields[1].isdigit() else None,name=fields[2],state=fields[3]))
    return rows

def accounting_rows(text):
    rows=[]
    for line in text.splitlines():
        f=[x.strip() for x in line.split('|')]
        if f and not f[-1]:f.pop()
        if not f:continue
        if len(f)!=4:raise ValueError('Unrecognized sacct row: '+line)
        m=re.fullmatch(r'(\d+)_(\d+)',f[0])
        if m:rows.append(dict(job=m[1],index=int(m[2]),state=f[2].split()[0].rstrip('+'),exit=f[3]))
    return rows

def selected_phase(done):
    for phase in C.PHASES:
        if not all(cell in done for ci in range(len(C.CONDITIONS)) for cell in C.phase_cells(ci,phase)):
            return phase
    return None

def resource_limits(condition,attempt):
    index=min(max(attempt-1,0),2)
    hours=((8,24,48) if condition['depth']==2 else (4,12,24))[index]
    return '%02d:00:00'%hours,(16,32,64)[index]

class Feeder:
    def __init__(self,args):
        self.args=args;LOGS.mkdir(parents=True,exist_ok=True)
        (LOGS/'batches').mkdir(exist_ok=True);(LOGS/'arrays').mkdir(exist_ok=True)
        self.db=sqlite3.connect(str(LOGS/'results_index.sqlite3'),timeout=30)
        self.db.execute('CREATE TABLE IF NOT EXISTS results (cell INTEGER PRIMARY KEY, unfinished INTEGER, seconds REAL)')
        self.done={r[0]:(r[1],r[2]) for r in self.db.execute('SELECT cell,unfinished,seconds FROM results')}
        self.stopped=False;self.batch_size=args.batch_size
        self.status=read(LOGS/'state.json',{})

    def log(self,message):print(E.now(),message,flush=True)

    def publish(self,phase,**values):
        self.status.update(values);self.status.update(phase=phase,heartbeat_utc=E.now(),host=socket.gethostname(),pid=os.getpid(),
            source_bundle_id=E.manifest()['bundle_id'],target_runs_per_map=20,expected=C.EXPECTED,complete=len(self.done),
            unfinished_runs=sum(n>0 for n,_ in self.done.values()),stop_requested=(LOGS/'STOP').exists())
        E.atomic(LOGS/'state.json',self.status)

    def batches(self):return [read(p) for p in sorted((LOGS/'batches').glob('*.json'))]

    def save_batch(self,batch):E.atomic(LOGS/'batches'/(batch['nonce']+'.json'),batch)

    def refresh(self,batches,full=False):
        self.done.update({r[0]:(r[1],r[2]) for r in self.db.execute('SELECT cell,unfinished,seconds FROM results')})
        candidates=range(C.EXPECTED) if full else {cell for b in batches if b['status']=='accepted' for cell in b['cells'] if cell not in self.done}
        invalid={}
        for cell in candidates:
            if cell in self.done and not full:continue
            try:r=E.validate(cell)
            except (ValueError,KeyError,OSError,csv_error()) as exc:
                self.done.pop(cell,None);self.db.execute('DELETE FROM results WHERE cell=?',(cell,))
                invalid[cell]=str(exc);continue
            if r is None:
                if full:self.done.pop(cell,None);self.db.execute('DELETE FROM results WHERE cell=?',(cell,))
                continue
            item=(sum(int(r['agent_%d'%k])==-1 for k in range(1,9)),float(r['run_elapsed_seconds']))
            self.done[cell]=item
            self.db.execute('INSERT OR REPLACE INTO results VALUES (?,?,?)',(cell,*item))
        self.db.commit()
        return invalid

    def queue(self):
        q=command(['squeue','-r','-h','-u',self.args.username,'-o','%F|%K|%j|%T'])
        if q.returncode:raise RuntimeError('squeue unavailable: '+q.stderr.strip())
        return queue_rows(q.stdout)

    def reconcile_intents(self,batches,queue):
        for b in batches:
            if b['status'] not in ('prepared','uncertain'):continue
            roots={q['job'] for q in queue if q['name']==b['name']}
            if not roots:
                start=(datetime.fromisoformat(b['created_utc'])-timedelta(days=1)).date().isoformat()
                a=command(['sacct','-X','--array','-n','-P','-u',self.args.username,'-S',start,'--name='+b['name'],'--format=JobID%64,JobName%64'])
                if a.returncode:raise RuntimeError('Cannot reconcile submission: '+a.stderr.strip())
                for line in a.stdout.splitlines():
                    f=line.strip().split('|')
                    if len(f)>=2 and f[1]==b['name'] and re.fullmatch(r'\d+(?:_\d+)?',f[0]):roots.add(f[0].split('_')[0])
            if len(roots)>1:raise ValueError('Multiple jobs share submission intent '+b['nonce'])
            if roots:
                b.update(status='accepted',jobid=roots.pop());self.save_batch(b)
            elif time.time()-datetime.fromisoformat(b['created_utc']).timestamp()>self.args.grace:
                raise ValueError('Submission acceptance unresolved: '+b['nonce']+'; inspect Slurm before retrying')
            else:return False
        return True

    def inspect_attempts(self,batches,queue):
        active={(q['job'],q['index']) for q in queue}
        accepted=[b for b in batches if b['status']=='accepted']
        latest={};attempts={}
        for b in sorted(accepted,key=lambda b:b['created_utc']):
            for index,cell in enumerate(b['cells']):
                attempts[cell]=attempts.get(cell,0)+1;latest[cell]=(b,index)
        pending_roots=set()
        for cell,(b,index) in latest.items():
            if cell not in self.done and (b['jobid'],index) not in active and str(index) not in b.get('terminal',{}):
                pending_roots.add(b['jobid'])
        accounting=[]
        if pending_roots:
            a=command(['sacct','-X','--array','-n','-P','-j',','.join(sorted(pending_roots)),
                '--format=JobID%64,JobName%64,State%64,ExitCode'])
            if a.returncode:raise RuntimeError('sacct unavailable: '+a.stderr.strip())
            accounting=accounting_rows(a.stdout)
        table={(r['job'],r['index']):r for r in accounting}
        blocked={};waiting=set();active_conditions=set();retry={}
        acknowledgements=read(LOGS/'retry_acknowledgements.json',{})
        for cell,(b,index) in latest.items():
            if cell in self.done:continue
            ci,_,_=C.decode(cell)
            if (b['jobid'],index) in active:
                waiting.add(cell);active_conditions.add(ci);continue
            row=table.get((b['jobid'],index)) or b.get('terminal',{}).get(str(index))
            if row and row['state'] not in ACTIVE:
                if str(index) not in b.setdefault('terminal',{}):
                    row=dict(row,seen=time.time());b['terminal'][str(index)]=row;self.save_batch(b)
                row=b['terminal'][str(index)]
                if row['state']=='COMPLETED' and time.time()-row['seen']<self.args.grace:
                    waiting.add(cell);continue
                acknowledged=acknowledgements.get(str(cell),'')>b['created_utc']
                if (row['state'] in RETRYABLE and attempts[cell]<3) or acknowledged:
                    retry[cell]=attempts[cell]+1
                else:blocked.setdefault(ci,[]).append('%d: job %s_%d %s, no valid CSV'%(cell,b['jobid'],index,row['state']))
            else:
                since=b.setdefault('unknown_since',{}).setdefault(str(index),time.time());self.save_batch(b)
                if time.time()-since<self.args.grace:waiting.add(cell)
                else:blocked.setdefault(ci,[]).append('%d: job %s_%d accounting/output unknown'%(cell,b['jobid'],index))
        return blocked,waiting,active_conditions,retry,attempts

    def submit(self,ci,cells,attempt):
        c=C.CONDITIONS[ci];nonce=uuid.uuid4().hex[:16];data=E.manifest()
        b=dict(nonce=nonce,bundle_id=data['bundle_id'],condition=ci,cells=cells,
            name='c26_'+data['bundle_id'][:6]+'_'+nonce[:10],created_utc=E.now(),status='prepared',attempt=attempt)
        self.save_batch(b)
        path=LOGS/'batches'/(nonce+'.json');walltime,memory=resource_limits(c,attempt)
        cmd=['sbatch','--parsable','--job-name='+b['name'],'--partition='+self.args.partition,
            '--array=0-%d%%%d'%(len(cells)-1,self.args.array_concurrency),'--time='+walltime,'--mem=%dG'%memory,
            '--output='+str(LOGS/'arrays/%A_%a.out'),'--error='+str(LOGS/'arrays/%A_%a.err'),
            '--chdir='+str(ROOT),'--export=ALL,EXPERIMENT_ROOT='+str(ROOT)+',CAMPAIGN_BATCH='+str(path),
            str(ROOT/'run_campaign.sbatch')]
        try:r=command(cmd,timeout=90)
        except subprocess.TimeoutExpired:
            b['status']='uncertain';self.save_batch(b);raise RuntimeError('Submission timed out; saved intent '+nonce)
        if r.returncode:
            b.update(status='rejected',error=r.stderr.strip());self.save_batch(b)
            if any(x in r.stderr+r.stdout for x in QUOTA):
                self.batch_size=max(1,self.batch_size//2);self.log('Queue quota reached; backing off');return None
            raise ValueError('Submission rejected: '+r.stderr.strip())
        job=r.stdout.strip().split(';')[0]
        if not job.isdigit():
            b.update(status='uncertain',response=r.stdout);self.save_batch(b)
            raise RuntimeError('Unrecognized sbatch response; saved intent '+nonce)
        b.update(status='accepted',jobid=job,walltime=walltime,memory_gb=memory);self.save_batch(b)
        self.log('Submitted batch job %s: %s, %d cells, attempt %d, %s'%(job,c['id'],len(cells),attempt,walltime))
        return b

    def cycle(self):
        if self.stopped or (LOGS/'STOP').exists():self.publish('STOPPED');return True
        E.verify();batches=self.batches();invalid=self.refresh(batches)
        phase=selected_phase(self.done)
        counts={c['id']:dict(complete=sum(x in self.done for x in C.phase_cells(ci,20)),expected=560,
            unfinished_runs=sum(self.done[x][0]>0 for x in C.phase_cells(ci,20) if x in self.done)) for ci,c in enumerate(C.CONDITIONS)}
        self.status.update(conditions=counts,seed_phase=phase)
        if phase is None:self.publish('DONE',blocked_conditions={},outstanding=0);return True
        queue=self.queue()
        if not self.reconcile_intents(batches,queue):self.publish('WAITING_ACCOUNTING',outstanding=len(queue));return False
        blocked,waiting,active,retry,attempts=self.inspect_attempts(batches,queue)
        owned={b['jobid']:b for b in batches if b['status']=='accepted'}
        visible={owned[q['job']]['cells'][q['index']] for q in queue if q['job'] in owned
                 and q['index'] is not None and 0<=q['index']<len(owned[q['job']]['cells'])}
        reserved=len(waiting-visible)
        active.update(C.decode(cell)[0] for cell in waiting)
        for cell,error in invalid.items():blocked.setdefault(C.decode(cell)[0],[]).append('Invalid CSV: '+error)
        self.status.update(blocked_conditions={C.CONDITIONS[ci]['id']:v for ci,v in blocked.items()},outstanding=len(queue)+reserved)
        room=self.args.max_outstanding-len(queue)-reserved
        limit=self.args.max_active_conditions-len(active)
        candidates=[]
        for ci,c in enumerate(C.CONDITIONS):
            if ci in blocked or ci in active:continue
            pilot=C.pilot_cells(ci)
            allowed=pilot if any(x not in self.done for x in pilot) else C.phase_cells(ci,phase)
            missing=[x for x in allowed if x not in self.done and x not in waiting]
            if not missing:continue
            count=sum(x in self.done for x in C.phase_cells(ci,phase))
            candidates.append((count,c['priority'],ci,missing))
        submitted=0
        for _,_,ci,missing in sorted(candidates):
            if room<=0 or limit<=0 or self.stopped or (LOGS/'STOP').exists():break
            attempt=min(retry.get(x,attempts.get(x,0)+1) for x in missing)
            selected=[x for x in missing if retry.get(x,attempts.get(x,0)+1)==attempt][:min(room,self.batch_size)]
            b=self.submit(ci,selected,attempt)
            if b is None:break
            submitted+=len(selected);room-=len(selected);limit-=1
        self.publish('WAITING_WITH_BLOCKS' if blocked else 'WAITING',
            message='First two pilot cells gate each condition; balanced seed phases 5, 10, 20',
            outstanding=len(queue)+reserved+submitted,submitted_this_cycle=submitted)
        return False

    def run(self):
        with (LOGS/'daemon.lock').open('a') as lock:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:print('A feeder already holds this campaign lock');return 3
            signal.signal(signal.SIGTERM,lambda *_:setattr(self,'stopped',True))
            signal.signal(signal.SIGINT,lambda *_:setattr(self,'stopped',True))
            self.log('Feeder starting on %s PID %d'%(socket.gethostname(),os.getpid()))
            while True:
                try:done=self.cycle()
                except (RuntimeError,subprocess.TimeoutExpired) as exc:
                    self.log('Transient controller error: '+str(exc));self.publish('WAITING_ACCOUNTING',message=str(exc));done=False
                except Exception as exc:
                    self.log('NEEDS_ATTENTION: '+str(exc));self.publish('NEEDS_ATTENTION',message=str(exc));return 2
                if done or self.args.once:return 0
                until=time.monotonic()+self.args.interval
                while time.monotonic()<until and not self.stopped and not (LOGS/'STOP').exists():time.sleep(min(5,max(0,until-time.monotonic())))

def csv_error():
    import csv
    return csv.Error

def parser():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=('start','run','status','stop','reindex','retry'))
    p.add_argument('--username',default=getpass.getuser());p.add_argument('--partition',default='mit_normal')
    p.add_argument('--interval',type=int,default=120);p.add_argument('--batch-size',type=int,default=16)
    p.add_argument('--max-outstanding',type=int,default=400);p.add_argument('--max-active-conditions',type=int,default=24)
    p.add_argument('--array-concurrency',type=int,default=4);p.add_argument('--grace',type=int,default=600)
    p.add_argument('--once',action='store_true');p.add_argument('--cell',type=int)
    p.add_argument('--brief',action='store_true')
    return p

def main():
    if sys.version_info<(3,8):raise SystemExit('Load miniforge: Python 3.8+ required')
    a=parser().parse_args()
    if a.interval<60 or not 1<=a.batch_size<=100 or a.max_outstanding<1 or a.max_active_conditions<1 or a.array_concurrency<1:raise SystemExit('Invalid controller limits')
    LOGS.mkdir(parents=True,exist_ok=True)
    if a.action=='status':
        state=read(LOGS/'state.json',dict(phase='NOT_STARTED',expected=C.EXPECTED))
        state['stop_requested']=(LOGS/'STOP').exists()
        if a.brief and 'conditions' in state:
            state['conditions_complete']=sum(v['complete']==v['expected'] for v in state.pop('conditions').values())
        print(json.dumps(state,indent=2));return 0
    if a.action=='stop':(LOGS/'STOP').touch();print('Feeder stop requested; Slurm jobs continue');return 0
    E.verify()
    if a.action=='retry':
        if a.cell is None:raise SystemExit('--cell required after inspecting its Slurm logs')
        C.decode(a.cell);path=LOGS/'retry_acknowledgements.json'
        values=read(path,{});values[str(a.cell)]=E.now();E.atomic(path,values)
        print('Authorized one further attempt for cell',a.cell);return 0
    f=Feeder(a)
    if a.action=='reindex':
        invalid=f.refresh(f.batches(),full=True);print(json.dumps(dict(complete=len(f.done),invalid=invalid),indent=2));return 0
    if a.action=='run':return f.run()
    with (LOGS/'daemon.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:print('Feeder already running; use status');return 0
    (LOGS/'STOP').unlink(missing_ok=True)
    config={k:getattr(a,k) for k in ('username','partition','interval','batch_size','max_outstanding','max_active_conditions','array_concurrency','grace')}
    E.atomic(LOGS/'feeder_config.json',config)
    args=[sys.executable,str(ROOT/'feeder.py'),'run']
    for k,v in config.items():args+=['--'+k.replace('_','-'),str(v)]
    with (LOGS/'feeder.log').open('a') as output:
        child=subprocess.Popen(args,cwd=str(ROOT),stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.STDOUT,start_new_session=True,close_fds=True)
    print('Detached feeder PID',child.pid,'logs:',LOGS/'feeder.log')
    for _ in range(20):
        state=read(LOGS/'state.json',{})
        if state.get('pid')==child.pid:
            print('Initial controller state:',state['phase']);return 0 if state['phase']!='NEEDS_ATTENTION' else 2
        if child.poll() is not None:raise SystemExit('Feeder exited; inspect '+str(LOGS/'feeder.log'))
        time.sleep(.25)
    print('Controller is initializing; check status and first submitted job before disconnecting')
    return 0

if __name__=='__main__':raise SystemExit(main())
