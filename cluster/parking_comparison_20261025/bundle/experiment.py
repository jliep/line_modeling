#!/usr/bin/env python3
"""Frozen parking comparison: four independent processes per map/seed task."""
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
import sys
import time

ROOT = Path(__file__).resolve().parent
MAPS = ['no_line_1', 'no_line_2', 'no_line_3', 'yes_line_7', 'yes_line_8',
        'yes_line_9', 'yes_line_10', '7esque', '9esque', '10esque', 'maybe_4',
        'maybe_5', 'maybe_6', 'new_maybe_1', 'new_maybe_2', 'new_maybe_3',
        'new_maybe_4', 'new_maybe_5', 'new_maybe_6', 'no_line_A', 'no_line_B',
        'no_line_C', 'no_line_D', 'yes_line_B', 'yes_line_C', 'yes_line_D',
        'yes_line_E', 'yes_line_F']
ARMS = {
    'L0_park': (0, 0, 'park', 'corrected'),
    'new_L1_park': (0, 1, 'park', 'corrected'),
    'legacy_L1_ghost': (0, 1, 'ghost', 'legacy_prefix'),
    'legacy_L1_park': (0, 1, 'park', 'legacy_prefix'),
    'L0_ghost_stop0': (0, 0, 'ghost', 'corrected'),
}
PILOT = [5, 20, 85]  # no_line_2, yes_line_8, new_maybe_5; first seed
CORRECTIONS = {41, 135}  # 9esque run-folder1; yes_line_F run-folder0

def manifest():
    return json.loads((ROOT / 'manifest.json').read_text())

def verify():
    data = manifest()
    for relative, digest in data['sha256'].items():
        if hashlib.sha256((ROOT / relative).read_bytes()).hexdigest() != digest:
            raise RuntimeError('Frozen bundle changed: ' + relative)
    return data

def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(value, indent=2) + '\n')
    os.replace(str(tmp), str(path))

def arms_for(cell):
    if cell not in range(140):
        raise ValueError('Cell must be 0..139')
    arms = list(ARMS)[:4]
    if cell in CORRECTIONS:
        arms.append('L0_ghost_stop0')
    return arms

def output_path(arm, cell):
    m, run = MAPS[cell // 5], cell % 5
    data = Path(os.environ.get('PARK_RESULTS_ROOT', str(ROOT / 'data/simulations')))
    return data / arm / (m + '_run' + str(run)) / 'raw' / (m + '.csv')

def validate_result(arm, cell):
    path = output_path(arm, cell)
    if not path.exists():
        return None
    with path.open() as handle:
        reader = csv.DictReader(handle)
        fields, rows = reader.fieldnames or [], list(reader)
    if not rows or 'source_bundle_id' not in fields:
        return None  # interrupted metadata write; retained and rerun under lock
    if len(rows) != 1:
        raise ValueError('Expected one row: ' + str(path))
    r = rows[0]
    level, depth, finish, rule = ARMS[arm]
    m, run = MAPS[cell // 5], cell % 5
    assert (r['map'], int(r['run']), int(r['seed'])) == (m, run+1, 1234+10000*(cell//5+1)+run+1)
    assert (int(r['level']), int(r['depth'])) == (level, depth)
    assert r['finish_behavior'] == finish and r['prediction_rule'] == rule
    assert r['source_bundle_id'] == manifest()['bundle_id']
    assert r['zap'].lower() == 'false' and r['stuck_patience'] == '0'
    assert float(r['temperature']) == .0001 and int(r['time_max']) == 1000
    assert r['order'].replace(' ', '') == '[1,2,3,4,5,6,7,8]'
    assert r['fallback_penalty'].lower() == 'inf'
    assert r['eval_stepcost'].lower() == 'false' and r['tiebreak'] == 'first'
    assert int(r['n_agents']) == 8
    times = [int(r['agent_' + str(i)]) for i in range(1, 9)]
    assert all(t == -1 or 1 <= t <= 1000 for t in times)
    seconds = float(r['run_elapsed_seconds'])
    assert math.isfinite(seconds) and seconds > 0
    rounds = int(r['rounds_executed'])
    if r['termination_reason'] == 'all_deposited':
        assert all(t > 0 for t in times) and rounds == max(times)
    else:
        assert r['termination_reason'] == 'horizon' and rounds == 1000 and -1 in times
    return r

def run_cell(cell):
    data = verify()
    (ROOT / 'logs/locks').mkdir(parents=True, exist_ok=True)
    with (ROOT / 'logs/locks' / (str(cell) + '.lock')).open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for arm in arms_for(cell):
            existing = validate_result(arm, cell)
            if existing is not None:
                print('SKIP validated ' + str(output_path(arm, cell)), flush=True)
                continue
            path = output_path(arm, cell)
            if path.exists():
                path.rename(path.with_name(path.name + '.partial.' + str(time.time_ns())))
            level, depth, finish, rule = ARMS[arm]
            m, run = MAPS[cell // 5], cell % 5
            env = dict(os.environ)
            env.update(MAPS=m, RUNS='1', RUN_OFFSET=str(run), LEVEL=str(level), DEPTH=str(depth),
                       FINISH_BEHAVIOR=finish, ZAP='false', STUCK_PATIENCE='0', TEMPERATURE='0.0001',
                       ORDER='1,2,3,4,5,6,7,8', FALLBACK_PENALTY='inf', EVAL_STEPCOST='false',
                       TIEBREAK='first', USE_TIMESTAMP='false', TRAJECTORY_LEVEL='summary',
                       WRITE_SNAPSHOT='true', VERBOSE='false', DEBUG_EVAL='false',
                       RUN_LABEL=arm + '/' + m + '_run' + str(run), PREDICTION_RULE=rule,
                       SOURCE_BUNDLE_ID=data['bundle_id'])
            print('RUN ' + arm + ' ' + m + ' run-folder ' + str(run), flush=True)
            subprocess.run(['julia', '--project=src', '-t', '1', 'experiment_main.jl'],
                           cwd=str(ROOT), env=env, check=True)
            assert validate_result(arm, cell) is not None

def status():
    verify()
    print('Four arms; each expects 140 CSVs. A completed CSV may contain unfinished agents.')
    print('Arm                    Valid / expected    Runs with unfinished agents')
    for arm in ARMS:
        cells = sorted(CORRECTIONS) if arm == 'L0_ghost_stop0' else range(140)
        valid, failed = 0, 0
        for cell in cells:
            r = validate_result(arm, cell)
            if r is not None:
                valid += 1
                failed += any(r['agent_' + str(i)] == '-1' for i in range(1, 9))
        print('{:<23s} {:>3d} / {:<3d}             {:>3d}'.format(arm, valid, len(cells), failed))
    ledger = ROOT / 'logs/submissions.json'
    if ledger.exists():
        print('Submitted jobs: ' + ', '.join(r['jobid'] for r in json.loads(ledger.read_text())))

def submit():
    data = verify()
    logs = ROOT / 'logs'
    logs.mkdir(exist_ok=True)
    with (logs / 'submit.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ledger = logs / 'submissions.json'
        records = json.loads(ledger.read_text()) if ledger.exists() else []
        queued = subprocess.run(['squeue', '-h', '-u', os.environ.get('USER', ''), '-o', '%F'],
                                text=True, stdout=subprocess.PIPE, check=True)
        active_ids = set(queued.stdout.split())
        active_cells = {c for r in records if r['jobid'] in active_ids for c in r['cells']}
        complete = {c for c in range(140) if all(validate_result(a, c) is not None for a in arms_for(c))}
        missing = set(range(140)) - complete - active_cells
        dependencies = [r['jobid'] for r in records if r['kind'] == 'pilot' and r['jobid'] in active_ids]
        def launch(cells, kind, deps):
            if not cells:
                return None
            concurrency = '3' if kind == 'pilot' else os.environ.get('PARK_CONCURRENCY', '12')
            cmd = ['sbatch', '--parsable', '--array=' + ','.join(map(str, sorted(cells))) + '%' + concurrency,
                   '--job-name=park_' + data['bundle_id'][:8] + '_' + kind,
                   '--partition=' + os.environ.get('PARK_PARTITION', 'mit_normal'),
                   '--time=' + os.environ.get('PARK_TIME', '02:00:00'),
                   '--output=' + str(logs / '%x_%A_%a.out'),
                   '--error=' + str(logs / '%x_%A_%a.err'),
                   '--export=ALL,EXPERIMENT_ROOT=' + str(ROOT)]
            if deps:
                cmd.append('--dependency=afterok:' + ':'.join(deps))
            cmd.append(str(ROOT / 'run_parking.sbatch'))
            result = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, check=True)
            job = result.stdout.strip().split(';')[0]
            if not job.isdigit():
                raise RuntimeError('Unrecognized sbatch response: ' + result.stdout)
            records.append(dict(jobid=job, kind=kind, cells=sorted(cells),
                                submitted_utc=datetime.now(timezone.utc).isoformat()))
            atomic_json(ledger, records)
            print('Submitted ' + kind + ' job ' + job + ': ' + str(len(cells)) + ' map/seed tasks', flush=True)
            return job
        pilot = launch(missing.intersection(PILOT), 'pilot', [])
        if pilot:
            dependencies.append(pilot)
        launch(missing.difference(PILOT), 'main', dependencies)
        if not missing:
            print('All cells are completed or already queued; no duplicate jobs submitted.')
    status()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('verify')
    sub.add_parser('status')
    sub.add_parser('submit')
    run = sub.add_parser('run-cell')
    run.add_argument('cell', type=int)
    args = parser.parse_args()
    if args.command == 'verify':
        print('Verified frozen bundle ' + verify()['bundle_id'])
    elif args.command == 'status':
        status()
    elif args.command == 'submit':
        submit()
    else:
        run_cell(args.cell)

if __name__ == '__main__':
    main()
