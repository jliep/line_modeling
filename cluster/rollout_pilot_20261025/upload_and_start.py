#!/usr/bin/env python3
"""Run on the Mac: authenticate normally, upload a frozen bundle, submit it."""
import argparse
import json
from pathlib import Path
import shlex
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--remote', default='julien10@orcd-login.mit.edu')
    parser.add_argument('--upload-only', action='store_true')
    parser.add_argument('--partition', default='mit_normal')
    parser.add_argument('--time', default='02:00:00')
    parser.add_argument('--concurrency', type=int, choices=range(1,7), default=6)
    args = parser.parse_args()
    bundle = HERE / 'bundle'
    if not bundle.is_dir():
        bundle = HERE / 'payload'  # development/test location
    subprocess.run(['python3', str(bundle / 'experiment.py'), 'verify'], check=True)
    identity = json.loads((bundle / 'manifest.json').read_text())['bundle_id']
    relative = 'line-cutting-rollout-pilot-20261025/bundle_' + identity[:12]
    with tempfile.TemporaryDirectory(prefix='lines-rollout-', dir='/tmp') as temp:
        socket = str(Path(temp) / 'ssh')
        ssh = ['ssh', '-o', 'ControlMaster=auto', '-o', 'ControlPersist=600', '-S', socket]
        try:
            print('Authenticate to MIT normally when prompted. No Git changes are required.', flush=True)
            setup = 'mkdir -p "$HOME/' + relative + '"'
            subprocess.run(ssh + [args.remote, setup], check=True)
            subprocess.run(['rsync', '-a', '--exclude=__pycache__', '--exclude=data', '--exclude=logs',
                            '-e', shlex.join(ssh), str(bundle) + '/', args.remote + ':' + relative + '/'], check=True)
            command = ('set -e\nmodule load miniforge\ncd "$HOME/' + relative + '"\n'
                       'python3 experiment.py verify\n')
            command += ('python3 experiment.py status\n' if args.upload_only else
                        shlex.join(['python3','experiment.py','submit','--partition',args.partition,
                                    '--time',args.time,'--concurrency',str(args.concurrency)]) + '\n')
            subprocess.run(ssh + ['-t', args.remote, shlex.join(['bash', '-l', '-c', command])], check=True)
        finally:
            subprocess.run(['ssh', '-S', socket, '-O', 'exit', args.remote],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print('\nCluster experiment folder: ~/' + relative)
    print('Reconnect, module load miniforge, cd there, then: python3 experiment.py status')
    print('Submitted Slurm jobs continue after disconnecting.')

if __name__ == '__main__':
    main()
