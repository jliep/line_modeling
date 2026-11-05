import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


HERE = Path(__file__).resolve().parents[1]


class FetchLogsTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('rsync'), 'rsync unavailable')
    def test_downloads_only_selected_model_trajectory_logs(self):
        with tempfile.TemporaryDirectory(prefix='lines-log-fetch-') as temp:
            base = Path(temp)
            remote = base / 'remote'
            repo = base / 'local repo'
            mockbin = base / 'bin'
            mockbin.mkdir()
            tag = 'L1h_ghost_2622435_20261023'
            for relative in [f'{tag}/m_run0/raw/trajectories/trajectory_m_run1.log',
                             f'{tag}/m_run0/raw/m.csv',
                             f'{tag}/m_run0/raw/trajectories/other.log',
                             'L2h_ghost_2622435_20261023/m_run0/raw/trajectories/trajectory_m_run1.log']:
                p = remote / 'data/simulations' / relative
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('test data')
            wrapper = mockbin / 'rsync'
            wrapper.write_text('#!/usr/bin/env python3\nimport os,sys\n'
                               "args=[a[len('fake:'):] if a.startswith('fake:') else a for a in sys.argv[1:]]\n"
                               'os.execv(' + repr(shutil.which('rsync')) + ",['rsync']+args)\n")
            wrapper.chmod(0o755)
            env = dict(os.environ, PATH=str(mockbin) + os.pathsep + os.environ['PATH'],
                       SWEEP_LOCAL_REPO=str(repo), SWEEP_REMOTE='fake', SWEEP_REMOTE_REPO=str(remote))
            result = subprocess.run(['bash', str(HERE / 'fetch_trajectory_logs.sh'), 'L1h'],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            files = [str(p.relative_to(repo)) for p in repo.rglob('*') if p.is_file()]
            self.assertEqual(files, [f'data/validation_sweep_2622435/trajectory_logs/{tag}/m_run0/raw/trajectories/trajectory_m_run1.log'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
