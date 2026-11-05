import csv
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock


spec = importlib.util.spec_from_file_location("companion", Path(__file__).with_name("prepare_companion_queue.py"))
companion = importlib.util.module_from_spec(spec)
spec.loader.exec_module(companion)


class CompanionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.base = self.root / "base"
        self.old = self.root / "old"
        self.new = self.root / "new"
        self.output = self.root / "extension"
        for p in (self.base, self.old, self.new):
            p.mkdir()
        self.table = "model_scores_horizon_capped.csv"
        self.columns = ["stimulus", "map", "condition", "in_d_optimal", "new_L0", "new_L3h"]
        for folder in (self.old, self.new):
            with (folder / self.table).open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=self.columns)
                writer.writeheader()
                for i in range(39):
                    writer.writerow(dict(stimulus="s{}".format(i), map="m{}".format(i), condition="c", in_d_optimal=str(i < 20), new_L0="1", new_L3h="2"))
            self.readiness(folder)
        self.runner = self.root / "analysis_queue.py"
        self.runner.write_text("# pinned original runner\n")
        self.config = dict(source_commit="2622435", snapshot=str(self.old), jobs=[dict(id="horizon_capped__new_L0__all", model="new_L0", policy="horizon_capped", subset="all")], input_sha256={str(self.old / self.table): companion.sha(self.old / self.table), str(self.runner): companion.sha(self.runner)})
        (self.base / "queue_config.json").write_text(json.dumps(self.config))

    def readiness(self, folder, ready=True, runs=5):
        (folder / "fit_readiness.json").write_text(json.dumps(dict(source_commit="2622435", source_verified=True, tables={self.table:dict(sha256=companion.sha(folder / self.table), ready_models=["new_L0", "new_L3h"] if ready else ["new_L0"], model_provenance={"new_L3h":dict(runs_per_map=runs)})})))

    def prepare(self):
        return companion.prepare(self.base, self.new, self.output, ["new_L3h"])

    def test_two_subsets_pinned_without_launching(self):
        before = (self.base / "queue_config.json").read_bytes()
        result = self.prepare()
        self.assertEqual(result["jobs"], 2)
        self.assertFalse(result["started"])
        self.assertEqual(before, (self.base / "queue_config.json").read_bytes())
        config = companion.read_json(self.output / "queue_config.json")
        self.assertEqual({j["subset"] for j in config["jobs"]}, {"all", "dopt"})
        self.assertIn(str(self.new / self.table), config["input_sha256"])
        self.assertNotIn(str(self.old / self.table), config["input_sha256"])

    def test_incomplete_model_refused(self):
        self.readiness(self.new, ready=False)
        with self.assertRaisesRegex(ValueError, "full-panel"):
            self.prepare()

    def test_ten_run_mixing_refused(self):
        self.readiness(self.new, runs=10)
        with self.assertRaisesRegex(ValueError, "five runs"):
            self.prepare()

    def test_shared_scores_refused_when_changed(self):
        path = self.new / self.table
        path.write_text(path.read_text().replace(",1,2", ",3,2"))
        self.readiness(self.new)
        with self.assertRaisesRegex(ValueError, "Shared score"):
            self.prepare()

    def test_start_refuses_pending_predecessor(self):
        self.prepare()
        (self.base / "queue_state.json").write_text(json.dumps(dict(phase="RUNNING", jobs=[dict(status="RUNNING")])))
        with mock.patch.object(companion.subprocess, "call") as launch:
            with self.assertRaisesRegex(ValueError, "pending fits"):
                companion.start(self.output)
            launch.assert_not_called()

    def test_does_not_overwrite_prepared_queue(self):
        self.prepare()
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.prepare()

    def test_start_checks_frozen_inputs_before_launch(self):
        self.prepare()
        self.runner.write_text("# changed\n")
        with mock.patch.object(companion.subprocess, "call") as launch:
            with self.assertRaisesRegex(ValueError, "Pinned input changed"):
                companion.start(self.output)
            launch.assert_not_called()

    def predecessor_state(self, phase="RUNNING", status="RUNNING"):
        (self.base / "queue_state.json").write_text(json.dumps(dict(phase=phase, current_job="base_fit", jobs=[dict(status=status)])))

    def test_watcher_waits_without_starting_second_grid(self):
        self.prepare()
        self.predecessor_state()
        with mock.patch.object(companion, "start") as launch:
            self.assertFalse(companion.watch_cycle(self.output))
            launch.assert_not_called()
        self.assertEqual(companion.read_json(self.output / "watcher_state.json")["phase"], "WAITING")

    def test_watcher_launches_after_predecessor_complete(self):
        self.prepare()
        self.predecessor_state("COMPLETE", "COMPLETE_REVIEW")
        with mock.patch.object(companion, "start", return_value=0) as launch:
            self.assertTrue(companion.watch_cycle(self.output))
            launch.assert_called_once_with(self.output)
        self.assertEqual(companion.read_json(self.output / "watcher_state.json")["phase"], "LAUNCHED")

    def test_watcher_stops_on_runtime_failure_without_retry(self):
        self.prepare()
        self.predecessor_state("PAUSED_RUNTIME_ERROR", "FAILED")
        with mock.patch.object(companion, "start") as launch:
            self.assertTrue(companion.watch_cycle(self.output))
            launch.assert_not_called()
        self.assertEqual(companion.read_json(self.output / "watcher_state.json")["phase"], "BASE_NEEDS_ATTENTION")

    def test_watcher_stop_file_prevents_launch(self):
        self.prepare()
        (self.output / "WATCHER_STOP").touch()
        with mock.patch.object(companion, "start") as launch:
            self.assertTrue(companion.watch_cycle(self.output))
            launch.assert_not_called()
        self.assertEqual(companion.read_json(self.output / "watcher_state.json")["phase"], "STOPPED")

    def test_watcher_error_exits_without_sleep_retry(self):
        self.prepare()
        with mock.patch.object(companion, "watch_cycle", side_effect=ValueError("changed input")), mock.patch.object(companion.time, "sleep") as sleep:
            self.assertEqual(companion.watch(self.output), 2)
            sleep.assert_not_called()
        self.assertEqual(companion.read_json(self.output / "watcher_state.json")["phase"], "FAILED")

    def test_existing_watcher_lock_prevents_duplicate_spawn(self):
        self.prepare()
        with mock.patch.object(companion, "locked", return_value=True), mock.patch.object(companion.subprocess, "Popen") as launch:
            result = companion.start_when_ready(self.output)
            launch.assert_not_called()
            self.assertTrue(result["watcher_active"])

    def test_start_forces_background_safe_plotting_backend(self):
        self.prepare()
        self.predecessor_state("COMPLETE", "COMPLETE_REVIEW")
        with mock.patch.object(companion.subprocess, "call", return_value=0) as launch:
            companion.start(self.output)
            self.assertEqual(launch.call_args.kwargs["env"]["MPLBACKEND"], "Agg")

    def test_ordinal_preflight_rejects_ten_runs_before_reading_pointer(self):
        with self.assertRaisesRegex(ValueError, "five-run"):
            companion.preflight(self.root / "missing_pointer.json", runs=10)


if __name__ == "__main__":
    unittest.main()
