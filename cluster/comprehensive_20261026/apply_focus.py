#!/usr/bin/env python3
"""Switch the existing campaign to a focused scheduler without changing its source."""
import argparse
import fcntl
import importlib
import json
import subprocess
import sys
import time
from pathlib import Path

PRIORITY_IDS = ['L0', 'H1_b7', 'H2_b7', 'H7_b7',
                'H1_b1_nearest', 'H1_b1_queue']
SOURCE_ID = 'b6c464e189ad87fc5a3245882607358bca397f34e66a8c757ff0bd2f7cb68fe6'


def plan_pending(queue, batches, catalogue, decode, allowed_ids, target_runs):
    """Only exact, receipt-matched pending task IDs can enter the cancellation plan."""
    owned = {}
    for batch in batches:
        if batch['status'] != 'accepted':
            continue
        job = batch['jobid']
        if not str(job).isdigit() or job in owned:
            raise ValueError('Invalid or duplicate accepted array receipt')
        if batch['bundle_id'] != SOURCE_ID:
            raise ValueError('Batch source receipt mismatch')
        owned[job] = batch
    cancel, keep, running = [], [], []
    for row in queue:
        batch = owned.get(row['job'])
        if batch is None:
            continue  # Other campaigns and pilots are never touched.
        index = row['index']
        if row['name'] != batch['name'] or index is None or not 0 <= index < len(batch['cells']):
            raise ValueError('Live queue does not match its saved array receipt')
        cell = batch['cells'][index]
        ci, mi, ri = decode(cell)
        if ci != batch['condition']:
            raise ValueError('Batch condition differs from its cell')
        condition = catalogue[ci]['id']
        item = dict(task=row['job'] + '_' + str(index), cell=cell,
                    condition=condition, state=row['state'])
        allowed = condition in allowed_ids and ri < target_runs
        if row['state'] == 'PENDING' and not allowed:
            cancel.append(item)
        elif row['state'] == 'PENDING':
            keep.append(item)
        else:
            running.append(item)
    return dict(cancel_pending=cancel, keep_pending=keep, leave_running=running)


def acquire_after_stop(path, timeout):
    lock = path.open('a')
    end = time.monotonic() + timeout
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return lock
        except BlockingIOError:
            if time.monotonic() >= end:
                lock.close()
                raise RuntimeError('Old feeder has not released its lock. Stop is still requested; no jobs canceled.')
            time.sleep(1)


def summarize(plan):
    counts = {}
    for row in plan['cancel_pending']:
        counts[row['condition']] = counts.get(row['condition'], 0) + 1
    return dict(cancel_pending=len(plan['cancel_pending']),
                cancel_by_condition=counts, keep_pending=len(plan['keep_pending']),
                leave_running=len(plan['leave_running']))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.cwd())
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--target-runs', type=int, choices=[5, 10, 20], default=20)
    parser.add_argument('--wait-seconds', type=int, default=300)
    args = parser.parse_args()
    root = args.root.resolve()
    sys.path.insert(0, str(root))
    C = importlib.import_module('campaign')
    E = importlib.import_module('experiment')
    F = importlib.import_module('feeder')
    if C.ROOT.resolve() != root or E.verify()['bundle_id'] != SOURCE_ID:
        raise ValueError('Unexpected campaign folder or frozen source')
    logs = root / 'logs'
    control = logs / 'control'
    control.mkdir(exist_ok=True)
    addon = control / 'focus_feeder.py'
    if not addon.is_file():
        raise ValueError('Focused feeder has not been uploaded')
    config = dict(source_bundle_id=SOURCE_ID, priority_ids=PRIORITY_IDS,
                  target_runs=args.target_runs, phases=[n for n in [5, 10, 20] if n <= args.target_runs],
                  created_utc=E.now())
    fa = F.parser().parse_args(['run'])
    saved = F.read(logs / 'feeder_config.json', {})
    for key in ['username', 'partition', 'interval', 'batch_size', 'max_outstanding',
                'max_active_conditions', 'array_concurrency', 'grace']:
        if key in saved:
            setattr(fa, key, saved[key])
    # A second apply command must not race the stop/cancel/start transition.
    with (control / 'apply.lock').open('a') as apply_lock:
        fcntl.flock(apply_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        feeder = F.Feeder(fa)
        if not args.apply:
            plan = plan_pending(feeder.queue(), feeder.batches(), C.CONDITIONS,
                                C.decode, set(PRIORITY_IDS), args.target_runs)
            print(json.dumps(dict(mode='PREVIEW_ONLY', priorities=PRIORITY_IDS,
                                  target_runs=args.target_runs, **summarize(plan)), indent=2))
            return 0
        audit_id = str(time.time_ns())
        E.atomic(control / ('switch_' + audit_id + '_requested.json'), config)
        (logs / 'STOP').touch()
        print('Old feeder stop requested; waiting for its shared lock. Running simulations continue.', flush=True)
        lock = acquire_after_stop(logs / 'daemon.lock', args.wait_seconds)
        try:
            batches = feeder.batches()
            queue = feeder.queue()
            if not feeder.reconcile_intents(batches, queue):
                raise RuntimeError('Submission acceptance is still being reconciled. Campaign stays paused; rerun later.')
            batches = feeder.batches()
            plan = plan_pending(queue, batches, C.CONDITIONS, C.decode,
                                set(PRIORITY_IDS), args.target_runs)
            audit = dict(created_utc=E.now(), config=config, summary=summarize(plan), **plan)
            path = control / ('switch_' + audit_id + '_plan.json')
            E.atomic(path, audit)
            print(json.dumps(audit['summary'], indent=2), flush=True)
            tasks = [row['task'] for row in plan['cancel_pending']]
            for start in range(0, len(tasks), 100):
                # State filtering also protects a task that starts after the queue snapshot.
                command = ['scancel', '--state=PENDING'] + tasks[start:start + 100]
                response = F.command(command)
                if response.returncode:
                    raise RuntimeError('Cancellation was not fully acknowledged; campaign remains paused: ' + response.stderr)
            E.atomic(logs / 'focus_config.json', config)
            audit.update(applied_utc=E.now(), status='APPLIED')
            E.atomic(control / ('switch_' + audit_id + '_applied.json'), audit)
        finally:
            lock.close()
        # The old daemon has exited. The new daemon takes the SAME lock and is detached.
        subprocess.run([sys.executable, str(addon), '--root', str(root), 'start'], check=True)
        subprocess.run([sys.executable, str(addon), '--root', str(root), 'status', '--brief'], check=True)
        print('Use the focused feeder to resume: python3 logs/control/focus_feeder.py --root . start')
        print('All existing results retained. Separate pilot jobs were not changed.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
