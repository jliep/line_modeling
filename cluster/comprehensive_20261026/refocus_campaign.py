#!/usr/bin/env python3
"""Upload a scheduling add-on and refocus the existing cluster campaign with one MIT login."""
import argparse
import json
import re
import shlex
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE_ID = 'b6c464e189ad87fc5a3245882607358bca397f34e66a8c757ff0bd2f7cb68fe6'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--remote', default='julien10@orcd-login.mit.edu')
    parser.add_argument('--apply', action='store_true', help='Stop old feeder, cancel only unwanted pending tasks, start focused feeder')
    parser.add_argument('--batch-mode', action='store_true', help='Use existing authentication only')
    parser.add_argument('--target-runs', choices=[5, 10, 20], type=int, default=20)
    args = parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9_.-]+@[A-Za-z0-9.-]+', args.remote):
        raise ValueError('Expected username@hostname')
    manifest = HERE / 'bundle/manifest.json'
    if manifest.is_file() and json.loads(manifest.read_text())['bundle_id'] != SOURCE_ID:
        raise ValueError('Unexpected local source receipt')
    relative = 'line-cutting-comprehensive-20261026/bundle_' + SOURCE_ID[:12]
    remote_control = relative + '/logs/control'
    with tempfile.TemporaryDirectory(prefix='lines-refocus-', dir='/tmp') as temp:
        socket = str(Path(temp) / 'ssh')
        ssh = ['ssh', '-o', 'ConnectTimeout=20', '-o', 'ControlMaster=auto',
               '-o', 'ControlPersist=600', '-S', socket]
        if args.batch_mode:
            ssh += ['-o', 'BatchMode=yes']
        try:
            print('One MIT/Duo login. Simulation source and downloaded results are unchanged.', flush=True)
            subprocess.run(ssh + [args.remote, 'mkdir -p ' + shlex.quote(remote_control)], check=True)
            files = [HERE / n for n in ['focus_feeder.py', 'apply_focus.py']]
            subprocess.run(['rsync', '-a', '-e', shlex.join(ssh)] + [str(p) for p in files]
                           + [args.remote + ':' + remote_control + '/'], check=True)
            run = ['python3', 'logs/control/apply_focus.py', '--root', '.',
                   '--target-runs', str(args.target_runs)]
            if args.apply:
                run.append('--apply')
            command = 'set -e\nmodule load miniforge\ncd "$HOME/' + relative + '"\n' + shlex.join(run) + '\n'
            subprocess.run(ssh + [args.remote, shlex.join(['bash', '-l', '-c', command])], check=True)
        finally:
            subprocess.run(['ssh', '-S', socket, '-O', 'exit', args.remote],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print('Cluster folder: ~/' + relative)
    print('Focused status: python3 logs/control/focus_feeder.py --root . status --brief')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
