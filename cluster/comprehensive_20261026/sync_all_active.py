#!/usr/bin/env python3
"""Read-only cold/warm campaign refresh and queue check through one MIT login."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import re
import shlex
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
COLD = 'b6c464e189ad87fc5a3245882607358bca397f34e66a8c757ff0bd2f7cb68fe6'
WARM_PREFIX = 'line-cutting-temperature-20261103'


def valid_remote(value):
    if not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*@[A-Za-z0-9][A-Za-z0-9.-]*', value):
        raise ValueError('Expected username@hostname')
    return value


def verify_manifest(path, identity, profile=None):
    manifest = json.loads(Path(path).read_text())
    if not re.fullmatch(r'[0-9a-f]{64}', identity):
        raise ValueError('Invalid expected source identity')
    calculated = hashlib.sha256(json.dumps(manifest['sha256'], sort_keys=True).encode()).hexdigest()
    if calculated != identity or manifest['bundle_id'] != identity:
        raise ValueError('Source receipt mismatch: ' + str(path))
    if profile is not None:
        if manifest.get('profile') != profile or manifest.get('parent_source_bundle_id') != COLD:
            raise ValueError('Temperature profile/parent receipt mismatch')
    return manifest


def launch_profiles(repo):
    path = Path(repo) / 'cluster/temperature_main_20261103/last_launch.json'
    if not path.exists():
        return [], None
    receipt = json.loads(path.read_text())
    remote = valid_remote(receipt['remote'])
    entries, seen = [], set()
    for item in receipt['profiles']:
        profile, identity = item['profile'], item['bundle_id']
        if profile not in ('main-t02', 't01-jams') or profile in seen:
            raise ValueError('Unexpected or duplicate temperature profile')
        if not re.fullmatch(r'[0-9a-f]{64}', identity):
            raise ValueError('Invalid temperature source identity')
        relative = WARM_PREFIX + '/' + profile + '/bundle_' + identity[:12]
        if item['remote_folder'] != relative:
            raise ValueError('Unexpected temperature launch folder')
        if item.get('status') not in ('UPLOADED', 'CONTROLLER_START_REQUESTED'):
            continue  # A local preparation receipt is not evidence of a remote upload.
        entries.append(dict(item))
        seen.add(profile)
    return entries, remote


def queue_summary(output):
    groups = {}
    prefixes = [('c26_', 'cold'), ('t23_', 'temperature_followup'),
                ('jam11_', 'coordination_pilot'), ('tmp11_', 'temperature_pilot')]
    for line in output.splitlines():
        if not line.strip():
            continue
        fields = line.split('|', 2)
        if len(fields) != 3:
            raise ValueError('Unexpected queue row: ' + line)
        name, state, reason = fields
        group = next((label for prefix, label in prefixes if name.startswith(prefix)), 'other')
        entry = groups.setdefault(group, dict(states={}, pending_reasons={}))
        entry['states'][state] = entry['states'].get(state, 0) + 1
        if state == 'PENDING':
            entry['pending_reasons'][reason] = entry['pending_reasons'].get(reason, 0) + 1
    return groups


def copy_file(ssh, remote, relative, target):
    subprocess.run(['rsync', '-a', '-e', shlex.join(ssh), remote + ':' + relative,
                    str(target)], check=True)


def sync_campaign(ssh, remote, relative, target, identity, profile=None, logs=False):
    target = Path(target)
    (target / 'simulations').mkdir(parents=True, exist_ok=True)
    command = ['rsync', '-a', '--prune-empty-dirs', '--include=*/', '--include=*.csv']
    if logs:
        command.append('--include=*.log')
    command += ['--exclude=*', '-e', shlex.join(ssh),
                remote + ':' + relative + '/data/simulations/', str(target / 'simulations') + '/']
    subprocess.run(command, check=True)
    names = ['manifest.json', 'SCORING_PLAN.json']
    if profile is not None:
        names.append('design.json')
    for name in names:
        copy_file(ssh, remote, relative + '/' + name, target / name)
    verify_manifest(target / 'manifest.json', identity, profile)
    (target / 'controller/batches').mkdir(parents=True, exist_ok=True)
    subprocess.run(['rsync', '-a', '--include=state.json', '--include=feeder_config.json',
                    '--include=focus_config.json', '--include=feeder.log', '--exclude=*',
                    '-e', shlex.join(ssh), remote + ':' + relative + '/logs/',
                    str(target / 'controller') + '/'], check=True)
    subprocess.run(['rsync', '-a', '--prune-empty-dirs', '--include=*/', '--include=*.json',
                    '--exclude=*', '-e', shlex.join(ssh),
                    remote + ':' + relative + '/logs/batches/',
                    str(target / 'controller/batches') + '/'], check=True)
    return target / 'controller/state.json'


def concise_state(label, path):
    if not Path(path).exists():
        return dict(experiment=label, phase='NO_SAVED_STATE')
    state = json.loads(Path(path).read_text())
    keys = ['phase', 'heartbeat_utc', 'complete', 'expected', 'unfinished_runs',
            'blocked_conditions', 'stop_requested', 'focus_complete', 'focus_expected']
    result = dict(experiment=label, **{k: state[k] for k in keys if k in state})
    if state.get('focus_conditions'):
        result['models'] = {
            name: dict(complete=value['complete'], expected=value['expected'])
            for name, value in state['focus_conditions'].items()}
    elif state.get('conditions'):
        result['models'] = state['conditions']
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=HERE.parents[1])
    parser.add_argument('--remote')
    parser.add_argument('--logs', action='store_true', help='Also download trajectories')
    parser.add_argument('--batch-mode', action='store_true', help='Use existing authentication only')
    args = parser.parse_args()
    repo = args.repo.resolve()
    verify_manifest(repo / 'cluster/comprehensive_20261026/bundle/manifest.json', COLD)
    profiles, receipt_remote = launch_profiles(repo)
    remote = valid_remote(args.remote or receipt_remote or 'julien10@orcd-login.mit.edu')
    cold_root = repo / 'data/comprehensive_20261026' / COLD[:12]
    reports = []
    print('One MIT/Duo login. Downloads and queue checks only; no jobs are changed.', flush=True)
    with tempfile.TemporaryDirectory(prefix='lines-active-sync-', dir='/tmp') as temporary:
        socket = str(Path(temporary) / 'ssh')
        ssh = ['ssh', '-o', 'ConnectTimeout=20', '-o', 'ControlMaster=auto',
               '-o', 'ControlPersist=600', '-S', socket]
        if args.batch_mode:
            ssh += ['-o', 'BatchMode=yes']
        try:
            subprocess.run(ssh + [remote, 'true'], check=True)
            relative = 'line-cutting-comprehensive-20261026/bundle_' + COLD[:12]
            path = sync_campaign(ssh, remote, relative, cold_root, COLD, logs=args.logs)
            reports.append(concise_state('cold', path))
            for entry in profiles:
                target = (repo / 'data/temperature_main_20261103' / entry['profile']
                          / entry['bundle_id'][:12])
                path = sync_campaign(ssh, remote, entry['remote_folder'], target,
                                     entry['bundle_id'], entry['profile'], args.logs)
                reports.append(concise_state(entry['profile'], path))
            command = shlex.join(['squeue', '-h', '-r', '-u', remote.split('@')[0],
                                  '-o', '%j|%T|%R'])
            queue = subprocess.run(ssh + [remote, command], capture_output=True,
                                   text=True, check=True)
            timestamp = datetime.now(timezone.utc).isoformat()
            live = dict(downloaded_utc=timestamp, groups=queue_summary(queue.stdout))
            (cold_root / 'controller/live_queue_summary.json').write_text(json.dumps(live, indent=2) + '\n')
            combined = dict(downloaded_utc=timestamp, experiments=reports, live_queue=live['groups'])
            (cold_root / 'controller/all_active_status.json').write_text(json.dumps(combined, indent=2) + '\n')
            print(json.dumps(combined, indent=2), flush=True)
            if not profiles:
                print('No uploaded temperature follow-up receipt was found; only the cold campaign was refreshed.')
        finally:
            subprocess.run(['ssh', '-S', socket, '-O', 'exit', remote],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
