#!/usr/bin/env python3
"""Sync (optional), build frozen scores and rerun the meeting analyses.

An optional companion ordinal queue waits for the existing queue to finish.
This never submits simulations or changes/interrupts the existing ordinal queue.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys


def find_repo(start):
    for parent in [start] + list(start.parents):
        if (parent / 'analysis/validation_sweep/build.py').is_file():
            return parent
    raise ValueError('Pass --repo with the model-validation checkout')


def ordinal_preflight(python, tool, pointer, runs, repo):
    if runs != 5:
        raise ValueError('--ordinal currently requires --runs 5 to match the existing frozen comparison queue')
    result = subprocess.run([str(python), str(tool), 'preflight', '--pointer', str(pointer),
                             '--runs', str(runs)], check=True, cwd=repo,
                            capture_output=True, text=True)
    return json.loads(result.stdout)


def ordinal_commands(python, tool, config, snapshot, out, requested):
    models = [m for m in config['companion_models'] if m in requested]
    if not models:
        return []
    output = out / 'ordinal_companion'
    return [[str(python), str(tool), 'prepare', '--base-root', config['base_root'],
             '--snapshot', str(snapshot), '--output', str(output), '--models', *models],
            [str(python), str(tool), 'start-when-ready', '--output', str(output)]]


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repo', type=Path)
    p.add_argument('--runs', type=int, choices=[5, 10], default=5)
    p.add_argument('--sync', action='store_true', help='Use the existing interactive MIT authentication sync')
    p.add_argument('--remote', default='julien10@orcd-login.mit.edu')
    p.add_argument('--session-trials', type=Path)
    p.add_argument('--out', type=Path)
    p.add_argument('--n-boot', type=int, default=2000)
    p.add_argument('--countries', action='store_true')
    p.add_argument('--ordinal', action='store_true',
                   help='Prepare missing L3–L7 ordinal fits and wait for the current frozen queue before starting them')
    p.add_argument('--models', nargs='+', default=['new_L0'] + [f'new_L{i}h' for i in range(1, 8)])
    args = p.parse_args(argv)
    if args.ordinal and args.runs != 5:
        p.error('--ordinal requires --runs 5; ten-run scores must not mix with the existing five-run ordinal queue')
    here = Path(__file__).resolve().parent
    repo = (args.repo or find_repo(here)).resolve()
    analysis = repo / 'analysis/validation_sweep'
    python = repo / '.venv/bin/python'
    if not python.is_file():
        raise ValueError('The scientific Python environment .venv/bin/python is required')
    ordinal = None
    companion_tool = here / 'prepare_companion_queue.py'
    if args.ordinal:
        ordinal = ordinal_preflight(python, companion_tool,
            repo / 'analysis/results/ordinal_queue_2622435_location.json', args.runs, repo)
    trials = args.session_trials or (repo / 'analysis/results/reproduction_2622435/20261024T135604018338Z/crosscultural_provenance/actual_main_nonrepeat_trials.csv')
    if not trials.is_file():
        raise ValueError('Pass --session-trials with the audited main non-repeat anonymous session CSV')
    if args.sync:
        sync = analysis / ('sync_n10_from_cluster.sh' if args.runs == 10 else 'sync_from_cluster.sh')
        subprocess.run(['bash', str(sync), args.remote], check=True, cwd=repo)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    out = args.out or repo / f'analysis/results/meeting_2622435_n{args.runs}' / stamp
    if out.exists() and any(out.iterdir()):
        raise ValueError('Output must be new or empty')
    out.mkdir(parents=True, exist_ok=True)
    config = analysis / ('datasets_20261024_n10.json' if args.runs == 10 else 'datasets_20261023.json')
    snapshot = out / 'score_snapshot'
    commands = [[str(python), str(analysis / 'build.py'), '--repo', str(repo),
                 '--config', str(config), '--out', str(snapshot)],
        [str(python), str(here / 'bootstrap_all_models.py'), '--repo', str(repo),
         '--snapshot', str(snapshot), '--bootstrap-engine', str(analysis / 'reproduction/bootstrap_reproduction.py'),
         '--session-trials', str(trials), '--out', str(out / 'bootstrap'),
         '--n-boot', str(args.n_boot), '--models', *args.models],
        [str(python), str(here / 'plot_meeting.py'), '--results', str(out / 'bootstrap'),
         '--out', str(out / 'figures')]]
    if args.countries:
        commands[1].append('--countries')
    env = os.environ.copy()
    env.setdefault('MPLCONFIGDIR', '/tmp/lines-analysis-plot-cache')
    env.setdefault('XDG_CACHE_HOME', '/tmp/lines-analysis-xdg-cache')
    for command in commands:
        subprocess.run(command, check=True, cwd=repo, env=env)
    companion_commands = ordinal_commands(python, companion_tool, ordinal, snapshot, out, args.models) if ordinal else []
    for command in companion_commands:
        subprocess.run(command, check=True, cwd=repo, env=env)
    (out / 'run_receipt.json').write_text(json.dumps(dict(
        runs_per_map=args.runs, commands=commands, requested_models=args.models,
        simulation_code_changed=False, ordinal_queue_changed=False,
        ordinal_companion_requested=args.ordinal, ordinal_companion_commands=companion_commands,
        note='The requested comparison is the existing eight models, L0–L7. Missing or partial inputs are recorded explicitly.'), indent=2) + '\n')
    print('Meeting OLS/bootstrap results:', out.resolve())
    print('Logan hierarchical ordinal fits remain in their separate queue and require convergence checks.')
    if companion_commands:
        print('The companion ordinal watcher will start new L3–L7 fits after the frozen existing queue finishes; keep this Mac awake.')


if __name__ == '__main__':
    main()
