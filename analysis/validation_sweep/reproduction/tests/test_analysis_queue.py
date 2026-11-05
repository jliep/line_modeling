"""Exercise queue lifecycle with tiny fake fits; no scientific sampling."""
from contextlib import redirect_stdout
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

MODULE = Path(__file__).with_name("analysis_queue.py")
if not MODULE.is_file():
    MODULE = Path(__file__).resolve().parents[1] / "analysis_queue.py"
SPEC = importlib.util.spec_from_file_location("ordinal_analysis_queue", MODULE)
queue = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(queue)
REAL_SLEEP = time.sleep

FAKE_DRIVER = '''from pathlib import Path
import argparse,json,sys
p=argparse.ArgumentParser();p.add_argument('anon');p.add_argument('out',type=Path)
p.add_argument('--model');a,other=p.parse_known_args()
root=Path(__file__).parent
if a.model=='fail_once' and not (root/'failed_once').exists():
 (root/'failed_once').write_text('failed');sys.exit(7)
a.out.mkdir(parents=True,exist_ok=False)
if a.model=='stop':(root/'stop_requested.json').write_text('{}')
(a.out/'summary.json').write_text(json.dumps({'divergences':2 if a.model=='review' else 0,'max_rhat_population':1.0,'pareto_k_gt_0.7':0}))
'''


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="lines-ordinal-queue-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.driver = self.root / "fake_driver.py"
        self.driver.write_text(FAKE_DRIVER)
        self.input = self.root / "scores.csv"
        self.input.write_text("immutable input\n")

    def configure(self, models):
        jobs = [dict(id="horizon_capped__{}__all".format(m), model=m,
                     policy="horizon_capped", subset="all") for m in models]
        config = dict(driver=str(self.driver), python=sys.executable,
                      anon_data=str(self.root), logan_repo=str(self.root),
                      snapshot=str(self.root), jobs=jobs, num_warmup=2000,
                      num_samples=2000, n_chains=4, target_accept=.99, seed=1234,
                      minimum_free_bytes=0, input_sha256={str(self.input):queue.sha(self.input),
                                                        str(self.driver):queue.sha(self.driver)})
        queue.atomic_json(self.root / "queue_config.json", config)
        return config

    def run_queue(self, **kwargs):
        with patch.object(queue.time, "sleep", side_effect=lambda n: REAL_SLEEP(min(.02, n))):
            return queue.run_controller(self.root, **kwargs)

    def state(self):
        return queue.read_json(self.root / "queue_state.json")

    def test_twenty_requested_jobs_and_comparable_sampler_commands(self):
        specs = queue.job_specs()
        self.assertEqual(len(specs), 20)
        self.assertEqual(len({j["id"] for j in specs}), 20)
        self.assertTrue(all(j["subset"] == "all" for j in specs[:8]))
        self.assertEqual({j["model"] for j in specs[16:]}, {"new_L0", "old_L0_n50"})
        config = self.configure(["good"])
        command = queue.fit_command(config, specs[0], self.root / "fit")
        for flag, expected in [("--num-warmup","2000"),("--num-samples","2000"),
                               ("--n-chains","4"),("--target-accept","0.99")]:
            self.assertEqual(command[command.index(flag)+1], expected)

    def test_review_diagnostics_continue_next_model(self):
        self.configure(["review", "good"])
        self.assertTrue(self.run_queue())
        state = self.state()
        self.assertEqual(state["phase"], "COMPLETE")
        self.assertEqual([j["status"] for j in state["jobs"]], ["COMPLETE_REVIEW", "COMPLETE"])
        self.assertIn("2 divergent draws", state["jobs"][0]["diagnostics"])

    def test_runtime_failure_pauses_without_retry_and_preserves_old_attempt(self):
        self.configure(["fail_once", "good"])
        self.assertFalse(self.run_queue())
        first = self.state()
        self.assertEqual(first["phase"], "PAUSED_RUNTIME_ERROR")
        self.assertEqual(first["jobs"][1]["status"], "PENDING")
        old_attempt = Path(first["jobs"][0]["attempts"][0])
        self.assertEqual(queue.read_json(old_attempt / "run_result.json")["exit_code"], 7)
        self.assertFalse(self.run_queue())
        self.assertEqual(self.state()["jobs"][0]["attempts"], [str(old_attempt)])
        self.assertTrue(self.run_queue(retry_failed=True))
        final = self.state()
        self.assertEqual(len(final["jobs"][0]["attempts"]), 2)
        self.assertTrue((old_attempt / "fit.log").is_file())
        self.assertEqual(final["phase"], "COMPLETE")

    def test_stop_request_finishes_current_fit_only(self):
        self.configure(["stop", "good"])
        self.assertTrue(self.run_queue())
        state = self.state()
        self.assertEqual(state["phase"], "STOPPED")
        self.assertEqual(state["jobs"][0]["status"], "COMPLETE")
        self.assertEqual(state["jobs"][1]["status"], "PENDING")
        self.assertEqual(state["jobs"][1]["attempts"], [])

    def test_changed_frozen_input_never_launches_fit(self):
        self.configure(["good"])
        self.input.write_text("changed\n")
        self.assertFalse(self.run_queue())
        state = self.state()
        self.assertEqual(state["phase"], "PAUSED_INPUT_CHANGED")
        self.assertEqual(state["jobs"][0]["attempts"], [])

    def test_disk_guard_pauses_before_launch(self):
        self.configure(["good"])
        with patch.object(queue.shutil, "disk_usage", return_value=type("Usage", (), {"free":-1})()):
            self.assertFalse(self.run_queue())
        self.assertEqual(self.state()["phase"], "PAUSED_DISK")
        self.assertEqual(self.state()["jobs"][0]["attempts"], [])

    def test_single_controller_lock(self):
        self.configure(["good"])
        with queue.exclusive_lock(self.root / "controller.lock"):
            self.assertFalse(self.run_queue())
        self.assertFalse((self.root / "grid").exists())

    def test_recover_controller_by_adopting_same_worker_attempt(self):
        config = self.configure(["good"])
        state = queue.initial_state(config, self.root / "queue_config.json")
        attempt = queue.launch_attempt(self.root, config, state, state["jobs"][0])
        self.assertTrue(self.run_queue())
        job = self.state()["jobs"][0]
        self.assertEqual(job["attempts"], [str(attempt)])
        self.assertEqual(job["status"], "COMPLETE")


if __name__ == "__main__":
    unittest.main()
