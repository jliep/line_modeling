"""Stdlib input and provenance tests; no scientific packages or MCMC required."""
import csv
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace


DRIVER = Path(__file__).resolve().parents[1] / "fit_judgments.py"
SPEC = importlib.util.spec_from_file_location("sweep_fit_driver", DRIVER)
fit_driver = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fit_driver)


class FitDriverTests(unittest.TestCase):
    def test_sampler_tuning_keeps_model_and_overrides_only_target(self):
        called = []
        def nuts(model, **kwargs):
            called.append((model, kwargs))
            return 'sampler'
        pipeline = SimpleNamespace(NUTS=nuts)
        fit_driver.configure_sampler_target(pipeline, .99)
        self.assertEqual(pipeline.NUTS('original model', target_accept_prob=.95,
                                       init_strategy='original init'), 'sampler')
        self.assertEqual(called, [('original model', {
            'target_accept_prob': .99, 'init_strategy': 'original init'})])

    def test_default_sampler_tuning_keeps_original_callable(self):
        nuts = object()
        pipeline = SimpleNamespace(NUTS=nuts)
        fit_driver.configure_sampler_target(pipeline, .95)
        self.assertIs(pipeline.NUTS, nuts)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="lines-fit-test-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.scores = self.root / "model_scores_horizon_capped.csv"
        self.manifest_path = self.root / "fit_readiness.json"
        self.rows = [dict(stimulus="stim_{}".format(i), map="map_{}".format(i % 28),
                          condition="1cut", in_d_optimal=i < 20,
                          joe=float(i), new_L0=float(i), new_L7h=float(i * 2))
                     for i in range(39)]
        self.save_scores()

    def save_scores(self):
        with self.scores.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(self.rows[0]))
            writer.writeheader()
            writer.writerows(self.rows)
        self.manifest = {
            "schema_version": 1, "source_commit": "2622435",
            "tables": {self.scores.name: {
                "ready_models": ["joe", "new_L0", "new_L7h"],
                "policy": "horizon_capped",
                "sha256": fit_driver.sha256_file(self.scores),
                "model_provenance": {
                    "joe": {"family": "reference", "source_commit": None,
                            "description": "Joe2023 published score"},
                    "new_L0": {"family": "new", "source_commit": "2622435"},
                    "new_L7h": {"family": "new", "source_commit": "2622435"},
                },
            }},
        }
        self.save_manifest()

    def save_manifest(self):
        self.manifest_path.write_text(json.dumps(self.manifest))

    def test_all_corrected_levels_are_supported_without_hardcoded_model_list(self):
        rows, receipt = fit_driver.validate_scores(self.scores, "new_L7h")
        self.assertEqual(len(rows), 39)
        self.assertEqual(receipt["selected_model"], "new_L7h")
        self.assertEqual(receipt["failure_policy"], "horizon_capped")
        self.assertEqual(receipt["source_commit"], "2622435")
        self.assertEqual(receipt["analysis_checkpoint"], "2622435")
        self.assertEqual(receipt["selected_model_provenance"]["family"], "new")
        self.assertEqual(receipt["scores_sha256"], fit_driver.sha256_file(self.scores))

    def test_zero_predictor_is_valid(self):
        self.rows[0]["new_L0"] = 0
        self.save_scores()
        fit_driver.validate_scores(self.scores, "new_L0")

    def test_constant_predictor_rejected_before_standardization(self):
        for row in self.rows[:20]:
            row["new_L0"] = 0
        self.save_scores()
        fit_driver.validate_scores(self.scores, "new_L0", "all")
        with self.assertRaisesRegex(ValueError, "constant"):
            fit_driver.validate_scores(self.scores, "new_L0", "dopt")

    def test_reference_does_not_inherit_corrected_simulator_source(self):
        _, receipt = fit_driver.validate_scores(self.scores, "joe")
        self.assertEqual(receipt["analysis_checkpoint"], "2622435")
        self.assertIsNone(receipt["source_commit"])
        self.assertIsNone(receipt["selected_model_source_commit"])
        self.assertEqual(receipt["selected_model_provenance"]["family"], "reference")

    def test_historical_model_preserves_its_own_provenance(self):
        for row in self.rows:
            row["old_L1h_n50"] = row["new_L0"]
        self.save_scores()
        table = self.manifest["tables"][self.scores.name]
        table["ready_models"].append("old_L1h_n50")
        provenance = {"family": "historical", "source_commit": None,
                      "dataset": "L1h_ghost_flat", "expected_runs_per_map": 50}
        table["model_provenance"]["old_L1h_n50"] = provenance
        self.save_manifest()
        _, receipt = fit_driver.validate_scores(self.scores, "old_L1h_n50")
        self.assertEqual(receipt["selected_model_provenance"], provenance)
        self.assertIsNone(receipt["source_commit"])

    def test_missing_or_incorrect_model_provenance_rejected(self):
        table = self.manifest["tables"][self.scores.name]
        table.pop("model_provenance")
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, "explicit"):
            fit_driver.validate_scores(self.scores, "new_L0")
        self.save_scores()
        table = self.manifest["tables"][self.scores.name]
        table["model_provenance"]["new_L0"]["source_commit"] = "old_checkpoint"
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, "corrected model"):
            fit_driver.validate_scores(self.scores, "new_L0")

    def test_dopt_is_validated_after_full_table(self):
        rows, receipt = fit_driver.validate_scores(self.scores, "new_L0", "dopt")
        self.assertEqual(len(rows), 39)
        self.assertEqual(len(receipt["selected_stimuli"]), 20)
        self.rows = self.rows[:20]
        self.save_scores()
        with self.assertRaisesRegex(ValueError, "full 39"):
            fit_driver.validate_scores(self.scores, "new_L0", "dopt")

    def test_duplicate_stimuli_rejected(self):
        self.rows[1]["stimulus"] = self.rows[0]["stimulus"]
        self.save_scores()
        with self.assertRaisesRegex(ValueError, "unique"):
            fit_driver.validate_scores(self.scores, "new_L0")

    def test_missing_and_nonfinite_scores_rejected(self):
        for bad in ("", "not_a_number", "NaN", "inf", "-inf"):
            with self.subTest(bad=bad):
                self.rows[0]["new_L0"] = bad
                self.save_scores()
                with self.assertRaises(ValueError):
                    fit_driver.validate_scores(self.scores, "new_L0")

    def test_model_not_marked_ready_rejected(self):
        self.manifest["tables"][self.scores.name]["ready_models"] = ["joe"]
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, "not fit-ready"):
            fit_driver.validate_scores(self.scores, "new_L0")

    def test_changed_score_file_rejected(self):
        with self.scores.open("a") as stream:
            stream.write("\n")
        with self.assertRaisesRegex(ValueError, "changed"):
            fit_driver.validate_scores(self.scores, "new_L0")

    def test_missing_manifest_rejected(self):
        self.manifest_path.unlink()
        with self.assertRaisesRegex(ValueError, "must both exist"):
            fit_driver.validate_scores(self.scores, "new_L0")

    def test_draft_table_not_declared_ready_rejected(self):
        self.manifest["tables"] = {}
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, "not declared fit-ready"):
            fit_driver.validate_scores(self.scores, "new_L0")

    def test_wrong_source_policy_and_schema_rejected(self):
        modifications = [("source_commit", "old_version"), ("schema_version", 2)]
        for key, value in modifications:
            with self.subTest(key=key):
                self.save_scores()
                self.manifest[key] = value
                self.save_manifest()
                with self.assertRaisesRegex(ValueError, "manifest schema"):
                    fit_driver.validate_scores(self.scores, "new_L0")
        self.save_scores()
        self.manifest["tables"][self.scores.name]["policy"] = "silently_drop_failures"
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, "scoring policy"):
            fit_driver.validate_scores(self.scores, "new_L0")

    def test_invalid_dopt_flags_rejected(self):
        self.rows[0]["in_d_optimal"] = "perhaps"
        self.save_scores()
        with self.assertRaisesRegex(ValueError, "flag"):
            fit_driver.validate_scores(self.scores, "new_L0")

    def test_output_folder_is_never_overwritten(self):
        output = fit_driver.reserve_output(self.root / "fit")
        fit_driver.reserve_output(output)
        (output / "samples.nc").write_text("previous scientific result")
        with self.assertRaisesRegex(ValueError, "empty directory"):
            fit_driver.reserve_output(output)

    def test_dataset_provenance_hashes_only_parquet_files(self):
        data = self.root / "data"
        data.mkdir()
        (data / "participants.parquet").write_bytes(b"sample parquet fixture")
        (data / "README.txt").write_text("does not affect observation data")
        found = fit_driver.dataset_files(data)
        self.assertEqual(set(found), {"participants.parquet"})
        self.assertEqual(found["participants.parquet"],
                         fit_driver.sha256_file(data / "participants.parquet"))

    def test_cli_validation_needs_no_scientific_dependencies_and_creates_no_fit(self):
        output = self.root / "not_created"
        result = subprocess.run(
            [sys.executable, str(DRIVER), str(self.root / "anon"), str(output),
             "--scores", str(self.scores), "--model", "new_L7h", "--validate-only"],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["selected_model"], "new_L7h")
        self.assertFalse(output.exists())

    def test_missing_diagram_renderer_does_not_modify_sampler(self):
        sampler = object()
        pipeline = SimpleNamespace(render_model=object(), run_judgment_mcmc=sampler)
        with patch.object(fit_driver.shutil, "which", return_value=None):
            self.assertFalse(fit_driver.configure_optional_diagram(pipeline))
        self.assertIs(pipeline.run_judgment_mcmc, sampler)
        self.assertIsNone(pipeline.render_model().render("unused"))

    def test_available_graphviz_keeps_existing_renderer(self):
        renderer = object()
        pipeline = SimpleNamespace(render_model=renderer)
        self.assertTrue(fit_driver.configure_optional_diagram(pipeline, "/usr/bin/dot"))
        self.assertIs(pipeline.render_model, renderer)

    def test_fit_status_can_be_read_between_phases(self):
        fit_driver.write_status(self.root, "SAMPLING", n_chains=4)
        self.assertEqual(json.loads((self.root / "fit_status.json").read_text())["phase"],
                         "SAMPLING")
        fit_driver.write_status(self.root, "COMPLETE", divergences=0)
        result = json.loads((self.root / "fit_status.json").read_text())
        self.assertEqual(result["divergences"], 0)
        self.assertFalse((self.root / "fit_status.tmp").exists())

    def test_cli_rejects_nonpositive_sampler_counts(self):
        result = subprocess.run(
            [sys.executable, str(DRIVER), str(self.root), str(self.root / "out"),
             "--scores", str(self.scores), "--model", "new_L0", "--num-warmup", "0",
             "--validate-only"], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("must be positive", result.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
