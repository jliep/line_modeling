#!/usr/bin/env python3
"""Download this experiment's CSVs; optionally include trajectory logs."""
import argparse
import json
import os
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--remote', default='julien10@orcd-login.mit.edu')
    parser.add_argument('--logs', action='store_true')
    args = parser.parse_args()
    bundle = HERE / 'bundle'
    identity = json.loads((bundle / 'manifest.json').read_text())['bundle_id']
    relative = 'line-cutting-parking-20261025/bundle_' + identity[:12]
    target = HERE.parents[1] / 'data/parking_comparison_20261025' / identity[:12]
    (target / 'simulations').mkdir(parents=True, exist_ok=True)
    cmd = ['rsync', '-a', '--prune-empty-dirs', '--include=*/', '--include=*.csv']
    if args.logs:
        cmd.append('--include=*.log')
    cmd += ['--exclude=*', args.remote + ':' + relative + '/data/simulations/', str(target / 'simulations') + '/']
    subprocess.run(cmd, check=True)
    subprocess.run(['rsync', '-a', args.remote + ':' + relative + '/manifest.json', str(target / 'manifest.json')], check=True)
    assert json.loads((target / 'manifest.json').read_text())['bundle_id'] == identity
    env = dict(os.environ, PARK_RESULTS_ROOT=str(target / 'simulations'))
    subprocess.run(['python3', str(bundle / 'experiment.py'), 'status'], env=env, check=True)
    print('Downloaded results: ' + str(target))

if __name__ == '__main__':
    main()
