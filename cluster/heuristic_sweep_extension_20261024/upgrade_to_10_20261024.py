#!/usr/bin/env python3
"""Safely replace the submission controller, leaving all Slurm jobs intact."""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
FILES = ['heuristic_sweep_feeder_20261023.py', 'submit_heuristic_sweep_20261023.sh',
         'check_heuristic_sweep_20261023.py', 'run_heuristic_sweep_20261024.sbatch']


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def atomic_write(path, data, mode=0o644):
    path = Path(path)
    tmp = path.with_name(path.name + f'.{os.getpid()}.upgrade')
    with tmp.open('wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    tmp.chmod(mode)
    os.replace(tmp, path)


def atomic_json(path, obj):
    atomic_write(path, (json.dumps(obj, indent=2) + '\n').encode())


def verify_source(repo):
    def git(*args):
        result = subprocess.run(['git', '-C', str(repo), *args], text=True,
                                capture_output=True, timeout=30)
        if result.returncode:
            raise RuntimeError('Source verification failed: ' + result.stderr.strip())
        return result.stdout.strip()
    head, expected = git('rev-parse', 'HEAD'), git('rev-parse', '2622435^{commit}')
    if head != expected:
        raise RuntimeError('Frozen checkout must remain at 2622435')
    git('diff', '--exit-code', 'HEAD', '--', 'src')
    return head


def verify_kit():
    manifest = json.loads((HERE/'kit_manifest.json').read_text())
    for name, expected in manifest['files'].items():
        if digest(HERE/name) != expected:
            raise RuntimeError('Upgrade kit hash mismatch: ' + name)


def upgrade(args):
    verify_kit()
    repo, toolsdir = Path(args.repo).expanduser().resolve(), Path(args.tools_dir).expanduser().resolve()
    source = verify_source(repo)
    runtime = repo/'logs/feeder_20261023'
    runtime.mkdir(parents=True, exist_ok=True)
    with (runtime/'upgrade.lock').open('a') as upgrade_lock:
        try:
            fcntl.flock(upgrade_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('Another controller upgrade is already running')
        (runtime/'STOP').touch()
        print('Stop requested for the old feeder. Existing Slurm jobs keep running.', flush=True)
        daemon_lock = (runtime/'daemon.lock').open('a')
        deadline = time.monotonic() + args.stop_timeout
        while True:
            try:
                fcntl.flock(daemon_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    daemon_lock.close()
                    raise RuntimeError('Old feeder has not stopped yet. No scripts were replaced. Wait and rerun this command; do not cancel Slurm jobs.')
                time.sleep(1)
        try:
            # Hold both experiment locks during every installation mutation.
            with (repo/'logs/submission.lock').open('a') as submission_lock:
                try:
                    fcntl.flock(submission_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise RuntimeError('A manual submission is still active. No scripts were replaced; rerun after it finishes.')
                source = verify_source(repo)
                stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
                backup = repo/'logs/feeder_upgrade_backups'/stamp
                backup.mkdir(parents=True)
                for name in FILES + ['run_heuristic_sweep_20261023.sbatch']:
                    if (toolsdir/name).exists():
                        shutil.copy2(toolsdir/name, backup/name)
                for path in [runtime/'persistent.json', runtime/'state.json',
                             repo/'logs/submission_intent.json', repo/'logs/submitted_cells.jsonl',
                             repo/'logs/source_commit.txt', repo/'logs/sweep_target_20261024.json']:
                    if path.exists():
                        shutil.copy2(path, backup/(path.parent.name+'_'+path.name))
                for path in (repo/'logs').glob('*_jobids.txt'):
                    shutil.copy2(path, backup/path.name)
                for name in FILES:
                    atomic_write(toolsdir/name, (HERE/name).read_bytes(), 0o755)
                persistent_path = runtime/'persistent.json'
                saved = json.loads(persistent_path.read_text()) if persistent_path.exists() else {}
                saved['runs_per_map'] = 10
                atomic_json(persistent_path, saved)
                receipt = dict(created_utc=datetime.now(timezone.utc).isoformat(), source_commit=source,
                    target_runs_per_map=10, original_runs_per_map=5, n_maps=28, n_models=8,
                    total_expected=2240, first5_expected=1120, cell_schema='five_run_blocks_v1',
                    decode='block=cell//140;map_index=(cell%140)//5;global_run=(cell%5)+5*block',
                    first5_gate='All 1120 original CSVs must validate before any extra seed is submitted',
                    frozen_simulation_source_unchanged=True, slurm_jobs_modified=False,
                    backup=str(backup), installed_files={name:digest(toolsdir/name) for name in FILES})
                atomic_json(repo/'logs/sweep_target_20261024.json', receipt)
                print('Controller upgrade installed. Backups: ' + str(backup), flush=True)
        finally:
            fcntl.flock(daemon_lock, fcntl.LOCK_UN)
            daemon_lock.close()
    if args.no_start:
        print('Controller remains stopped (--no-start).', flush=True)
        return 0
    # Preserve this Python runtime (e.g. loaded Miniforge) in the detached child.
    cmd = [sys.executable, str(toolsdir/FILES[0]), 'start', '--repo', str(repo),
           '--helper', str(toolsdir/'submit_heuristic_sweep_20261023.sh'),
           '--runs-per-map', '10', '--max-outstanding', '400', '--batch-size', '25']
    result = subprocess.run(cmd, text=True, timeout=30)
    if result.returncode:
        print('Upgrade is installed, but the feeder needs attention. Inspect status and feeder.log; existing Slurm jobs are unchanged.', file=sys.stderr)
    return result.returncode


def main():
    if sys.version_info < (3,8):
        raise SystemExit('Load Miniforge before upgrading: Python 3.8 or newer is required.')
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repo', default=str(Path.home()/'line-cutting-heuristic-sweep'))
    p.add_argument('--tools-dir', default=str(Path.home()))
    p.add_argument('--stop-timeout', type=int, default=60)
    p.add_argument('--no-start', action='store_true')
    args = p.parse_args()
    try:
        return upgrade(args)
    except Exception as exc:
        print('Upgrade stopped: ' + str(exc), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
