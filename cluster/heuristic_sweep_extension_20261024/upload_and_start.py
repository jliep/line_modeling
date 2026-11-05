#!/usr/bin/env python3
"""Run on the Mac: copy this controller kit, then upgrade after normal MFA."""
import argparse
from pathlib import Path
import shlex
import subprocess
import sys

HERE=Path(__file__).resolve().parent
PAYLOAD=['heuristic_sweep_feeder_20261023.py','submit_heuristic_sweep_20261023.sh',
         'check_heuristic_sweep_20261023.py','run_heuristic_sweep_20261024.sbatch',
         'upgrade_to_10_20261024.py','kit_manifest.json','README.md']
REMOTE_SCRIPT='''set -e
module load miniforge
python3 "$HOME/heuristic_sweep_extension_20261024/upgrade_to_10_20261024.py"
python3 "$HOME/heuristic_sweep_feeder_20261023.py" status
python3 "$HOME/check_heuristic_sweep_20261023.py"
'''


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--remote',default='julien10@orcd-login.mit.edu')
    args=p.parse_args()
    print('Copying the controller kit. Authenticate to MIT normally when prompted.',flush=True)
    result=subprocess.run(['rsync','-a','--',*[str(HERE/n) for n in PAYLOAD],
                           args.remote+':heuristic_sweep_extension_20261024/'])
    if result.returncode:
        return result.returncode
    print('Starting the controller upgrade; no existing Slurm jobs will be changed.',flush=True)
    remote_command=shlex.join(['bash','-l','-c',REMOTE_SCRIPT])
    return subprocess.run(['ssh','-t',args.remote,remote_command]).returncode


if __name__=='__main__':
    raise SystemExit(main())
