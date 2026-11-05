"""Check the actual rsync filter locally; no SSH or network is used."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


HERE = Path(__file__).resolve().parents[1]


class SyncTests(unittest.TestCase):
    def test_ten_run_wrapper_uses_separate_default_and_keeps_explicit_override(self):
        with tempfile.TemporaryDirectory(prefix="lines-sync-ten-test-") as temp:
            repo = Path(temp) / "repo"
            scripts = repo / "analysis/validation_sweep"
            scripts.mkdir(parents=True)
            shutil.copyfile(HERE / "sync_n10_from_cluster.sh", scripts / "sync_n10_from_cluster.sh")
            (scripts / "sync_from_cluster.sh").write_text(
                '#!/usr/bin/env bash\nprintf "%s\\n%s\\n" "$SWEEP_DOWNLOAD_ROOT" "$1"\n')
            env = dict(os.environ)
            env.pop("SWEEP_DOWNLOAD_ROOT", None)
            command = ["bash", str(scripts / "sync_n10_from_cluster.sh"), "fake"]
            result = subprocess.run(command, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines(),
                             [str(repo / "data/validation_sweep_2622435_n10"), "fake"])
            env["SWEEP_DOWNLOAD_ROOT"] = str(Path(temp) / "explicit-ten-run-download")
            result = subprocess.run(command, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.splitlines()[0], env["SWEEP_DOWNLOAD_ROOT"])

    @unittest.skipUnless(shutil.which("rsync"), "rsync unavailable")
    def test_only_frozen_sweep_csvs_and_receipt_are_copied(self):
        with tempfile.TemporaryDirectory(prefix="lines-sync-test-") as temp:
            base = Path(temp)
            remote, download, mockbin = base / "remote", base / "download", base / "bin"
            mockbin.mkdir()
            files = {
                "data/simulations/L0_ghost_2622435_20261023/map_run0/raw/map.csv": "data\n1\n",
                "data/simulations/L7h_ghost_2622435_20261023/map_run0/raw/map.csv": "data\n7\n",
                "data/simulations/L7h_ghost_2622435_20261023/map_run0/raw/trajectories/trajectory.log": "huge log",
                "data/simulations/old_unrelated/raw/map.csv": "keep separate",
                "data/simulations/L0_ghost_otherdate/raw/map.csv": "wrong experiment",
                "logs/source_commit.txt": "2622435" + "0" * 33,
            }
            for name, data in files.items():
                path = remote / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(data)
            wrapper = mockbin / "rsync"
            wrapper.write_text("#!/usr/bin/env python3\nimport os,sys\n"
                               "args=[a[len('fake:'):] if a.startswith('fake:') else a for a in sys.argv[1:]]\n"
                               "os.execv(" + repr(shutil.which("rsync")) + ",['rsync']+args)\n")
            wrapper.chmod(0o755)
            env = dict(os.environ, PATH=str(mockbin) + os.pathsep + os.environ["PATH"],
                       SWEEP_REMOTE_REPO=str(remote), SWEEP_DOWNLOAD_ROOT=str(download))
            result = subprocess.run(["bash", str(HERE / "sync_from_cluster.sh"), "fake"],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            copied = {str(p.relative_to(download)) for p in download.rglob("*") if p.is_file()}
            self.assertEqual(copied, {
                "simulations/L0_ghost_2622435_20261023/map_run0/raw/map.csv",
                "simulations/L7h_ghost_2622435_20261023/map_run0/raw/map.csv",
                "source_commit.txt"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
