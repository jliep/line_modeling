#!/usr/bin/env python3
"""Six independent current-code L1 rollout pilots: three map/seeds x ghost/park."""
import argparse
import csv
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import time

ROOT = Path(__file__).resolve().parent
# Runs below are CSV run numbers (1-based), not RUN_OFFSET (0-based).
CASES = [('new_maybe_6', 50, 19), ('yes_line_8', 1, 5), ('new_maybe_5', 1, 18)]
TASKS = [(m, run, index, finish) for m, run, index in CASES for finish in ('ghost', 'park')]

def manifest():
    return json.loads((ROOT / 'manifest.json').read_text())

def verify():
    data = manifest()
    identity = hashlib.sha256(json.dumps(data['sha256'], sort_keys=True).encode()).hexdigest()
    if identity != data['bundle_id']:
        raise RuntimeError('Bundle manifest identity mismatch')
    for name, digest in data['sha256'].items():
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest:
            raise RuntimeError('Frozen bundle changed: ' + name)
    return data

def task_spec(task):
    if task not in range(len(TASKS)):
        raise ValueError('Task must be 0..5')
    return TASKS[task]

def output_path(task):
    m, run, _, finish = task_spec(task)
    data = Path(os.environ.get('ROLLOUT_RESULTS_ROOT', str(ROOT / 'data/simulations')))
    return data / ('realL1_' + finish) / (m + '_run' + str(run-1)) / 'raw' / (m + '.csv')

def validate_result(task, require_bundle=True):
    p = output_path(task)
    if not p.is_file():
        return None
    with p.open() as f:
        reader = csv.DictReader(f)
        fields, rows = reader.fieldnames or [], list(reader)
    if not rows or (require_bundle and 'source_bundle_id' not in fields):
        return None  # pending/truncated/interrupted before metadata receipt
    if len(rows) != 1:
        raise ValueError('Expected one CSV row: ' + str(p))
    r = rows[0]
    m, run, index, finish = task_spec(task)
    def require(condition, message):
        if not condition:
            raise ValueError(message + ': ' + str(p))
    require((r['map'], int(r['run']), int(r['seed'])) == (m, run, 1234+10000*index+run), 'Map/run/seed mismatch')
    require((int(r['level']), int(r['depth']), int(r['prediction_budget'])) == (0, 2, 7), 'Reasoning settings mismatch')
    require(r['finish_behavior'] == finish and r['zap'].lower() == 'false', 'Finish settings mismatch')
    require(r['rollout_choice'] == 'boltzmann' and r['eval_stepcost'].lower() == 'true', 'Choice/scoring mismatch')
    require(r['prediction_selection'] == 'nearest_predecessors_manhattan_v1', 'Budget selection mismatch')
    require(r['stuck_patience'] == '0' and float(r['temperature']) == .0001, 'Stop/temperature mismatch')
    require(r['fallback_penalty'].lower() == 'inf' and r['tiebreak'] == 'first', 'Diagnostic settings mismatch')
    require(r['order'].replace(' ', '') == '[1,2,3,4,5,6,7,8]', 'Order mismatch')
    require(int(r['time_max']) == 1000 and int(r['n_agents']) == 8, 'World settings mismatch')
    require(r['parking_rule'] == ('shortest_round_start_v1' if finish == 'park' else 'none'), 'Parking rule mismatch')
    if require_bundle:
        require(r['source_bundle_id'] == manifest()['bundle_id'], 'Source bundle mismatch')
    times = [int(r['agent_' + str(k)]) for k in range(1, 9)]
    require(all(v == -1 or 1 <= v <= 1000 for v in times), 'Invalid deposit rounds')
    elapsed = float(r['run_elapsed_seconds'])
    require(math.isfinite(elapsed) and elapsed > 0, 'Invalid runtime')
    if r['termination_reason'] == 'all_deposited':
        require(all(v > 0 for v in times) and int(r['rounds_executed']) == max(times), 'Completion metadata mismatch')
    else:
        require(r['termination_reason'] == 'horizon' and int(r['rounds_executed']) == 1000 and -1 in times, 'Horizon metadata mismatch')
    return r

def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(value, indent=2) + '\n')
    os.replace(str(temp), str(path))

def run_task(task):
    if "ROLLOUT_RESULTS_ROOT" in os.environ:
        raise RuntimeError("Unset ROLLOUT_RESULTS_ROOT before running; it is for read-only result status")
    data = verify()
    m, run, _, finish = task_spec(task)
    locks = ROOT / 'logs/locks'
    locks.mkdir(parents=True, exist_ok=True)
    with (locks / (str(task) + '.lock')).open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if validate_result(task) is not None:
            print('SKIP validated ' + str(output_path(task)), flush=True)
            return
        path = output_path(task)
        if path.exists():
            path.rename(path.with_name(path.name + '.partial.' + str(time.time_ns())))
        env = dict(os.environ)
        env.update(MAPS=m, RUNS='1', RUN_OFFSET=str(run-1), LEVEL='0', DEPTH='2',
                   PREDICTION_BUDGET='7', ROLLOUT_CHOICE='boltzmann', EVAL_STEPCOST='true',
                   FINISH_BEHAVIOR=finish, ZAP='false', STUCK_PATIENCE='0', TEMPERATURE='0.0001',
                   ORDER='1,2,3,4,5,6,7,8', FALLBACK_PENALTY='inf', TIEBREAK='first',
                   RUN_LABEL='realL1_' + finish + '/' + m + '_run' + str(run-1),
                   USE_TIMESTAMP='false', TRAJECTORY_LEVEL='summary', WRITE_SNAPSHOT='true',
                   VERBOSE='false', DEBUG_EVAL='false')
        print('RUN task={} map={} CSV-run={} offset={} finish={}'.format(task, m, run, run-1, finish), flush=True)
        subprocess.run(['julia', '--project=src', '-t', '1', 'src/main.jl'], cwd=str(ROOT), env=env, check=True)
        row = validate_result(task, require_bundle=False)
        if row is None:
            raise RuntimeError('Julia exited without a complete result: ' + str(path))
        row['source_bundle_id'] = data['bundle_id']
        row['pilot_task'] = str(task)
        temp = path.with_name(path.name + '.metadata.tmp')
        with temp.open('w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=list(row))
            writer.writeheader(); writer.writerow(row)
        os.replace(str(temp), str(path))
        info = path.parent / 'run_info'
        info.mkdir(exist_ok=True)
        (info / 'pilot_manifest.json').write_text(json.dumps(data, indent=2) + '\n')
        if validate_result(task) is None:
            raise RuntimeError('Result receipt missing after atomic write')

def status():
    verify()
    print('Six independent L1 rollout simulations: LEVEL=0 DEPTH=2 budget=7 T=.0001.')
    print('A valid horizon CSV may have unfinished agents; missing CSVs are unknown outcomes.')
    print('Task  Map            CSV-run  Seed    Finish  Result               Deposited   Rounds   Seconds')
    for task in range(6):
        m, run, index, finish = task_spec(task)
        r = validate_result(task)
        if r is None:
            result, deposited, rounds, seconds = 'missing/incomplete', '—', '—', '—'
        else:
            result = r['termination_reason']
            deposited = str(sum(int(r['agent_' + str(k)]) > 0 for k in range(1, 9))) + '/8'
            rounds, seconds = r['rounds_executed'], '{:.1f}'.format(float(r['run_elapsed_seconds']))
        print('{:<5} {:<14} {:>7} {:>7}  {:<6}  {:<20} {:>7} {:>8} {:>9}'.format(task,m,run,1234+10000*index+run,finish,result,deposited,rounds,seconds))
    ledger = ROOT / 'logs/submissions.json'
    if ledger.exists():
        print('Submitted jobs: ' + ', '.join(r['jobid'] for r in json.loads(ledger.read_text())))

def submit(partition='mit_normal', walltime='02:00:00', concurrency=6):
    data = verify()
    if not 1 <= concurrency <= 6:
        raise ValueError('Concurrency must be 1..6')
    logs = ROOT / 'logs'; logs.mkdir(exist_ok=True)
    with (logs / 'submit.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ledger = logs / 'submissions.json'
        records = json.loads(ledger.read_text()) if ledger.exists() else []
        queued = subprocess.run(['squeue', '-h', '-u', os.environ.get('USER',''), '-o', '%F'], text=True, stdout=subprocess.PIPE, check=True)
        active_ids = set(queued.stdout.split())
        active = {t for r in records if r['jobid'] in active_ids for t in r['tasks']}
        complete = {t for t in range(6) if validate_result(t) is not None}
        missing = set(range(6)) - active - complete
        if missing:
            cmd = ['sbatch', '--parsable', '--array=' + ','.join(map(str,sorted(missing))) + '%' + str(concurrency),
                   '--job-name=roll_' + data['bundle_id'][:8], '--partition=' + partition, '--time=' + walltime,
                   '--output=' + str(logs / '%x_%A_%a.out'), '--error=' + str(logs / '%x_%A_%a.err'),
                   '--export=ALL,EXPERIMENT_ROOT=' + str(ROOT), str(ROOT / 'run_rollout.sbatch')]
            submitted = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, check=True)
            job = submitted.stdout.strip().split(';')[0]
            if not job.isdigit():
                raise RuntimeError('Unrecognized sbatch response: ' + submitted.stdout)
            records.append(dict(jobid=job,tasks=sorted(missing),partition=partition,walltime=walltime,
                                submitted_utc=datetime.now(timezone.utc).isoformat()))
            atomic_json(ledger, records)
            print('Submitted rollout pilot job {}: {} independent tasks'.format(job,len(missing)), flush=True)
        else:
            print('All tasks already completed or queued; no duplicates submitted.')
    status()

def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    sub.add_parser('verify'); sub.add_parser('status')
    s = sub.add_parser('submit')
    s.add_argument('--partition', default='mit_normal'); s.add_argument('--time', default='02:00:00')
    s.add_argument('--concurrency', type=int, default=6)
    r = sub.add_parser('run-task'); r.add_argument('task', type=int)
    args = p.parse_args()
    if args.command == 'verify':
        print('Verified frozen bundle ' + verify()['bundle_id'])
    elif args.command == 'status':status()
    elif args.command == 'run-task':run_task(args.task)
    else:submit(args.partition,args.time,args.concurrency)

if __name__ == '__main__': main()
