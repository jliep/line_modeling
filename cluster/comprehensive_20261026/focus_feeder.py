#!/usr/bin/env python3
"""Schedule a chosen subset of an unchanged, frozen comprehensive campaign.

This controller lives outside the hashed bundle. Simulation source, condition IDs,
result locations, validation, submission receipts, and the daemon lock are shared
with the original controller. STOP stops either controller; explicit start resumes.
"""
import argparse
import fcntl
import importlib
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

C = E = F = None
ROOT = LOGS = None


def load_campaign(root):
    global C, E, F, ROOT, LOGS
    ROOT = Path(root).expanduser().resolve()
    if not (ROOT / 'manifest.json').is_file():
        raise ValueError('Campaign manifest not found: ' + str(ROOT))
    sys.path.insert(0, str(ROOT))
    C = importlib.import_module('campaign')
    E = importlib.import_module('experiment')
    F = importlib.import_module('feeder')
    if Path(C.ROOT).resolve() != ROOT:
        raise ValueError('A different campaign has already been imported')
    LOGS = ROOT / 'logs'


def make_policy(config):
    """Validate a runtime selection without modifying the frozen catalogue."""
    if config.get('source_bundle_id') != E.manifest()['bundle_id']:
        raise ValueError('Focus configuration belongs to another source bundle')
    ids = config.get('priority_ids')
    valid = {c['id']: i for i, c in enumerate(C.CONDITIONS)}
    if not isinstance(ids, list) or not ids or len(ids) != len(set(ids)):
        raise ValueError('priority_ids must be a nonempty list of distinct condition IDs')
    if any(not isinstance(k, str) or k not in valid for k in ids):
        raise ValueError('Unknown focus condition ID')
    target = config.get('target_runs')
    if isinstance(target, bool) or not isinstance(target, int) or not 1 <= target <= C.RUNS:
        raise ValueError('target_runs must be an integer from 1 through ' + str(C.RUNS))
    phases = config.get('phases', [5, 10, 20])
    if (not isinstance(phases, list) or not phases
            or any(isinstance(p, bool) or not isinstance(p, int) or p < 1 or p > target for p in phases)
            or sorted(set(phases)) != phases or phases[-1] != target):
        raise ValueError('phases must increase strictly and end at target_runs')
    return dict(source_bundle_id=config['source_bundle_id'], priority_ids=list(ids),
                indices=[valid[k] for k in ids], target_runs=target, phases=list(phases))


def desired_targets(policy):
    return {c['id']: policy['target_runs'] if i in policy['indices'] else 0
            for i, c in enumerate(C.CONDITIONS)}


def allowed_cell(cell, policy):
    ci, _, ri = C.decode(cell)
    return ci in policy['indices'] and ri < policy['target_runs']


def selected_phase(done, policy):
    for phase in policy['phases']:
        if any(cell not in done for ci in policy['indices'] for cell in C.phase_cells(ci, phase)):
            return phase
    return None


def build_feeder_class():
    class FocusFeeder(F.Feeder):
        def __init__(self, args, policy):
            super().__init__(args)
            self.policy = policy

        def publish(self, phase, **values):
            policy = self.policy
            selected = [cell for ci in policy['indices']
                        for cell in C.phase_cells(ci, policy['target_runs'])]
            self.status.update(values)
            self.status.update(
                phase=phase, heartbeat_utc=E.now(), host=socket.gethostname(), pid=os.getpid(),
                source_bundle_id=E.manifest()['bundle_id'], target_runs_per_map=20,
                expected=C.EXPECTED, complete=len(self.done),
                unfinished_runs=sum(n > 0 for n, _ in self.done.values()),
                stop_requested=(LOGS / 'STOP').exists(), controller='focus_v1',
                focus_ids=policy['priority_ids'], focus_target_runs=policy['target_runs'],
                focus_expected=len(selected), focus_complete=sum(x in self.done for x in selected),
                focus_unfinished_runs=sum(self.done[x][0] > 0 for x in selected if x in self.done),
                paused_conditions=[c['id'] for i, c in enumerate(C.CONDITIONS)
                                   if i not in policy['indices']])
            E.atomic(LOGS / 'state.json', self.status)

        def inspect_focus_attempts(self, batches, queue):
            """Preserve original array indices while ignoring out-of-scope attempts."""
            active = {(q['job'], q['index']) for q in queue}
            latest = {}
            attempts = {}
            for b in sorted((b for b in batches if b['status'] == 'accepted'),
                            key=lambda b: b['created_utc']):
                for index, cell in enumerate(b['cells']):
                    if not allowed_cell(cell, self.policy):
                        continue
                    attempts[cell] = attempts.get(cell, 0) + 1
                    latest[cell] = (b, index)
            pending_roots = {
                b['jobid'] for cell, (b, index) in latest.items()
                if cell not in self.done and (b['jobid'], index) not in active
                and str(index) not in b.get('terminal', {})}
            accounting = []
            if pending_roots:
                a = F.command(['sacct', '-X', '--array', '-n', '-P', '-j',
                               ','.join(sorted(pending_roots)),
                               '--format=JobID%64,JobName%64,State%64,ExitCode'])
                if a.returncode:
                    raise RuntimeError('sacct unavailable: ' + a.stderr.strip())
                accounting = F.accounting_rows(a.stdout)
            table = {(r['job'], r['index']): r for r in accounting}
            blocked, waiting, active_conditions, retry = {}, set(), set(), {}
            acknowledgements = F.read(LOGS / 'retry_acknowledgements.json', {})
            for cell, (b, index) in latest.items():
                if cell in self.done:
                    continue
                ci, _, _ = C.decode(cell)
                if (b['jobid'], index) in active:
                    waiting.add(cell)
                    active_conditions.add(ci)
                    continue
                row = table.get((b['jobid'], index)) or b.get('terminal', {}).get(str(index))
                if row and row['state'] not in F.ACTIVE:
                    if str(index) not in b.setdefault('terminal', {}):
                        row = dict(row, seen=time.time())
                        b['terminal'][str(index)] = row
                        self.save_batch(b)
                    row = b['terminal'][str(index)]
                    if row['state'] == 'COMPLETED' and time.time() - row['seen'] < self.args.grace:
                        waiting.add(cell)
                        continue
                    acknowledged = acknowledgements.get(str(cell), '') > b['created_utc']
                    if (row['state'] in F.RETRYABLE and attempts[cell] < 3) or acknowledged:
                        retry[cell] = attempts[cell] + 1
                    else:
                        blocked.setdefault(ci, []).append(
                            '%d: job %s_%d %s, no valid CSV' % (cell, b['jobid'], index, row['state']))
                else:
                    since = b.setdefault('unknown_since', {}).setdefault(str(index), time.time())
                    self.save_batch(b)
                    if time.time() - since < self.args.grace:
                        waiting.add(cell)
                    else:
                        blocked.setdefault(ci, []).append(
                            '%d: job %s_%d accounting/output unknown' % (cell, b['jobid'], index))
            return blocked, waiting, active_conditions, retry, attempts

        def cycle(self):
            if self.stopped or (LOGS / 'STOP').exists():
                self.publish('STOPPED')
                return True
            E.verify()
            batches = self.batches()
            invalid = self.refresh(batches)
            phase = selected_phase(self.done, self.policy)
            counts = {
                c['id']: dict(complete=sum(x in self.done for x in C.phase_cells(ci, 20)), expected=560,
                              unfinished_runs=sum(self.done[x][0] > 0 for x in C.phase_cells(ci, 20)
                                                  if x in self.done))
                for ci, c in enumerate(C.CONDITIONS)}
            focus_counts = {
                C.CONDITIONS[ci]['id']: dict(
                    complete=sum(x in self.done for x in C.phase_cells(ci, self.policy['target_runs'])),
                    expected=28 * self.policy['target_runs'],
                    phase_complete=sum(x in self.done for x in C.phase_cells(ci, phase)) if phase else None,
                    phase_expected=28 * phase if phase else None)
                for ci in self.policy['indices']}
            self.status.update(conditions=counts, focus_conditions=focus_counts, seed_phase=phase)
            if phase is None:
                self.publish('FOCUS_DONE', blocked_conditions={}, outstanding=len(self.queue()),
                             focus_outstanding=0, submitted_this_cycle=0,
                             message='Focus targets complete; other conditions remain paused')
                return True
            queue = self.queue()
            if not self.reconcile_intents(batches, queue):
                self.publish('WAITING_ACCOUNTING', outstanding=len(queue))
                return False
            blocked, waiting, active, retry, attempts = self.inspect_focus_attempts(batches, queue)
            owned = {b['jobid']: b for b in batches if b['status'] == 'accepted'}
            visible = {owned[q['job']]['cells'][q['index']] for q in queue if q['job'] in owned
                       and q['index'] is not None and 0 <= q['index'] < len(owned[q['job']]['cells'])}
            reserved = len(waiting - visible)
            active.update(C.decode(cell)[0] for cell in waiting)
            for cell, error in invalid.items():
                if allowed_cell(cell, self.policy):
                    blocked.setdefault(C.decode(cell)[0], []).append('Invalid CSV: ' + error)
            self.status.update(
                blocked_conditions={C.CONDITIONS[ci]['id']: v for ci, v in blocked.items()},
                outstanding=len(queue) + reserved)
            room = self.args.max_outstanding - len(queue) - reserved
            limit = self.args.max_active_conditions - len(active)
            candidates = []
            for rank, ci in enumerate(self.policy['indices']):
                if ci in blocked or ci in active:
                    continue
                pilot = C.pilot_cells(ci)
                allowed = pilot if any(x not in self.done for x in pilot) else C.phase_cells(ci, phase)
                missing = [x for x in allowed if allowed_cell(x, self.policy)
                           and x not in self.done and x not in waiting]
                if missing:
                    count = sum(x in self.done for x in C.phase_cells(ci, phase))
                    candidates.append((count, rank, ci, missing))
            submitted = 0
            for _, _, ci, missing in sorted(candidates):
                if room <= 0 or limit <= 0 or self.stopped or (LOGS / 'STOP').exists():
                    break
                attempt = min(retry.get(x, attempts.get(x, 0) + 1) for x in missing)
                selected = [x for x in missing if retry.get(x, attempts.get(x, 0) + 1) == attempt]
                selected = selected[:min(room, self.batch_size)]
                if any(not allowed_cell(x, self.policy) for x in selected):
                    raise ValueError('Refusing out-of-scope submission')
                b = self.submit(ci, selected, attempt)
                if b is None:
                    break
                submitted += len(selected)
                room -= len(selected)
                limit -= 1
            self.publish('WAITING_WITH_BLOCKS' if blocked else 'WAITING',
                         message='Focus conditions only; matched seed phases ' + ', '.join(map(str, self.policy['phases'])),
                         outstanding=len(queue) + reserved + submitted, submitted_this_cycle=submitted)
            return False
    return FocusFeeder


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', required=True, help='Existing frozen campaign folder')
    p.add_argument('action', choices=('start', 'run', 'status', 'stop'))
    p.add_argument('--brief', action='store_true')
    return p


def resource_args():
    defaults = F.parser().parse_args(['run'])
    config = F.read(LOGS / 'feeder_config.json', {})
    names = ('username', 'partition', 'interval', 'batch_size', 'max_outstanding',
             'max_active_conditions', 'array_concurrency', 'grace')
    for name in names:
        if name in config:
            setattr(defaults, name, config[name])
    if (defaults.interval < 60 or not 1 <= defaults.batch_size <= 100 or defaults.max_outstanding < 1
            or defaults.max_active_conditions < 1 or defaults.array_concurrency < 1):
        raise ValueError('Invalid controller resource limits')
    return defaults


def main():
    if sys.version_info < (3, 8):
        raise SystemExit('Load miniforge: Python 3.8+ required')
    a = parser().parse_args()
    load_campaign(a.root)
    LOGS.mkdir(parents=True, exist_ok=True)
    if a.action == 'status':
        state = F.read(LOGS / 'state.json', dict(phase='NOT_STARTED', expected=C.EXPECTED))
        state['stop_requested'] = (LOGS / 'STOP').exists()
        if a.brief:
            state.pop('conditions', None)
            state.pop('paused_conditions', None)
        print(json.dumps(state, indent=2))
        return 0
    if a.action == 'stop':
        (LOGS / 'STOP').touch()
        print('Controller stop requested; existing Slurm jobs continue')
        return 0
    E.verify()
    config_path = LOGS / 'focus_config.json'
    if not config_path.is_file():
        raise ValueError('Missing runtime focus configuration: ' + str(config_path))
    policy = make_policy(F.read(config_path))
    args = resource_args()
    if a.action == 'run':
        return build_feeder_class()(args, policy).run()
    # Only an explicit start clears STOP, while holding the common controller lock.
    with (LOGS / 'daemon.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('A campaign controller is already running; use status')
            return 0
        (LOGS / 'STOP').unlink(missing_ok=True)
        command = [sys.executable, str(Path(__file__).resolve()), '--root', str(ROOT), 'run']
    # The original Feeder.run() acquires the common lock. Spawn only after the
    # parent releases it, so a fast child cannot race its own starter. Concurrent
    # starters remain safe: only one child can acquire the campaign lock.
    with (LOGS / 'feeder.log').open('a') as output:
        child = subprocess.Popen(command, cwd=str(ROOT), stdin=subprocess.DEVNULL,
                                 stdout=output, stderr=subprocess.STDOUT,
                                 start_new_session=True, close_fds=True)
    print('Detached focus feeder PID', child.pid, 'logs:', LOGS / 'feeder.log')
    for _ in range(20):
        state = F.read(LOGS / 'state.json', {})
        if state.get('pid') == child.pid:
            print('Initial focus controller state:', state['phase'])
            return 0 if state['phase'] != 'NEEDS_ATTENTION' else 2
        if child.poll() is not None:
            raise SystemExit('Focus feeder exited; inspect ' + str(LOGS / 'feeder.log'))
        time.sleep(.25)
    print('Controller is initializing; check status and the first submitted job')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
