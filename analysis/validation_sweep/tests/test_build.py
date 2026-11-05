"""Scientific/provenance checks for the isolated sweep score builder."""
import contextlib
import csv
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest


HERE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("sweep_build", HERE / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


class BuildFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="validation-analysis-test-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.repo = self.base / "repo"
        self.root = self.base / "download" / "simulations"
        self.root.mkdir(parents=True)
        self.out = self.base / "output"
        self.maps = ["map_{}".format(i) for i in range(28)]
        (self.repo / "src").mkdir(parents=True)
        (self.repo / "src/main.jl").write_text(
            "const CANONICAL_MAP_FILES = [\n" +
            "".join('    "{}.pddl",\n'.format(m) for m in self.maps) + "]\n")
        self.config = json.loads((HERE / "datasets_20261023.json").read_text())
        self.config_path = self.base / "datasets.json"
        self.config_path.write_text(json.dumps(self.config))
        self.lookup = [dict(preferred_label="s{}".format(i), map=self.maps[i % 28],
                            condition="1cut", **{"cogsci 23": "c{}".format(i),
                            "in_d_optimal": "True" if i < 20 else "False"})
                       for i in range(39)]
        self.write(self.repo / "data/scenarios/scenario_lookup.csv", self.lookup)
        baseline = []
        for m in self.maps:
            row = dict(map=m, condition="line")
            row.update({"agent_{}".format(a): 10 * a for a in range(1, 9)})
            baseline.append(row)
        self.write(self.repo / "data/scenarios/completion_times.csv", baseline, bom=True)
        self.write(self.repo / self.config["joe_reference"]["path"], [
            dict(stimulus=r["preferred_label"], map=r["map"], joe=int(r["map"].split("_")[1]) / 10)
            for r in self.lookup])
        for item in self.config["historical"]:
            for mi, m in enumerate(self.maps):
                rows = [self.row(0, mi, r) for r in range(1, item["expected_runs"] + 1)]
                for row in rows:
                    row["level"] = str(item.get("level", 0))
                    row["depth"] = str(item.get("depth", 0))
                self.write(self.repo / item["path"] / (m + ".csv"), rows)

    def write(self, path, rows, bom=False):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8-sig" if bom else "utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        return path

    def row(self, n, mi, run, unfinished=0):
        row = dict(run=str(run), map=self.maps[mi], seed=str(build.canonical_seed(mi, run)),
                   temperature="0.0001", time_max="1000", n_agents="8",
                   run_elapsed_seconds="12.5", level=str(max(n - 1, 0)),
                   depth="0" if n == 0 else "1", order="[1,2,3,4,5,6,7,8]",
                   zap="false", stuck_patience="3", fallback_penalty="Inf",
                   eval_stepcost="false", tiebreak="first")
        row.update({"agent_{}".format(i): str(-1 if i <= unfinished else 10 + i + run)
                    for i in range(1, 9)})
        return row

    def new_path(self, n, mi, run):
        name = "L0" if n == 0 else "L{}h".format(n)
        m = self.maps[mi]
        return self.root / self.config["new_tag_template"].format(name=name) / (m + "_run{}".format(run - 1)) / "raw" / (m + ".csv")

    def put_new(self, n=0, mi=0, run=1, unfinished=0):
        return self.write(self.new_path(n, mi, run), [self.row(n, mi, run, unfinished)])

    def build(self, receipt=False):
        if receipt:
            (self.root.parent / "source_commit.txt").write_text("2622435" + "0" * 33 + "\n")
        with contextlib.redirect_stdout(io.StringIO()):
            return build.build(self.repo, self.root, self.out, self.config_path, run_comparisons=False)

    def table(self, name):
        return build.csv_rows(self.out / name)

    def fill_new(self):
        for n in range(8):
            for mi in range(28):
                for run in range(1, self.config["new_runs_per_map"] + 1):
                    self.put_new(n, mi, run)

    def use_ten_run_config(self):
        self.config["new_runs_per_map"] = 10
        self.config_path.write_text(json.dumps(self.config))

    def test_missing_csv_and_unfinished_outcomes_are_distinct(self):
        self.put_new(run=1)
        self.put_new(run=2, unfinished=1)
        manifest = self.build()
        self.assertEqual(manifest["new_completed_cells"], 2)
        cells = self.table("cell_status.csv")
        self.assertEqual(sum(r["status"] == "missing_csv" for r in cells), 1118)
        self.assertEqual(sum(r["status"] == "valid_unfinished" for r in cells), 1)
        row = next(r for r in self.table("completion_by_map.csv") if r["model"] == "new_L0" and r["map"] == "map_0")
        self.assertEqual((row["n_runs_observed"], row["n_unfinished_runs"], row["n_runs_missing_or_invalid"]), ("2", "1", "3"))
        self.assertAlmostEqual(float(row["agent_completion_fraction"]), 15 / 16)

    def test_horizon_sensitivity_preserves_finished_agents_actual_times(self):
        self.put_new(unfinished=1)
        self.build()
        row = next(r for r in self.table("run_outcomes.csv") if r["model"] == "new_L0")
        values = [-1] + [12 + i for i in range(1, 8)]
        # Agent1 is replaced by1000; agents2..8 retain13..19.
        expected = (360 - sum([1000] + values[1:])) / 80
        self.assertAlmostEqual(float(row["score_horizon_capped"]), expected)
        self.assertEqual(row["score_complete_case"], "")
        self.assertEqual(row["agent_1"], "-1")
        self.assertEqual(row["agent_2"], "13")

    def test_all_unfinished_map_retains_capped_score_and_completion_fraction(self):
        for run in range(1, 6):
            self.put_new(run=run, unfinished=8)
        self.build(receipt=True)
        rows = {r["policy"]: r for r in self.table("map_scores.csv") if r["model"] == "new_L0" and r["map"] == "map_0"}
        self.assertEqual(rows["complete_case"]["score"], "")
        self.assertEqual(rows["complete_case"]["n_runs_scored"], "0")
        self.assertEqual(rows["horizon_capped"]["score"], str((360 - 8000) / 80))
        self.assertEqual(rows["horizon_capped"]["coverage_complete"], "True")
        self.assertEqual(rows["horizon_capped"]["agent_completion_fraction"], "0.0")

    def test_duplicate_new_result_is_invalid_not_two_completed_cells(self):
        row = self.row(0, 0, 1)
        self.write(self.new_path(0, 0, 1), [row, row])
        self.build()
        self.assertEqual(self.table("cell_status.csv")[0]["status"], "invalid_csv")
        self.assertEqual(self.table("completion_by_model.csv")[0]["n_runs_observed"], "0")

    def test_wrong_frozen_seed_is_invalid(self):
        row = self.row(1, 0, 1)
        row["seed"] = "9999"
        self.write(self.new_path(1, 0, 1), [row])
        self.build()
        self.assertTrue(any("Frozen" in r["error"] for r in self.table("issues.csv")))

    def test_truncated_data_row_is_reported_instead_of_crashing_builder(self):
        path = self.put_new()
        content = path.read_text().splitlines()
        path.write_text(content[0] + "\n1,map_0\n")
        self.build()
        self.assertEqual(self.table("cell_status.csv")[0]["status"], "invalid_csv")

    def test_header_only_is_incomplete_not_unfinished(self):
        path = self.put_new()
        path.write_text(path.read_text().splitlines()[0] + "\n")
        self.build()
        self.assertEqual(self.table("cell_status.csv")[0]["status"], "incomplete_csv")
        self.assertEqual(self.table("completion_by_model.csv")[0]["n_unfinished_runs"], "0")

    def test_partial_sweep_not_fit_ready_even_with_verified_source(self):
        self.put_new()
        self.build(receipt=True)
        readiness = json.loads((self.out / "fit_readiness.json").read_text())
        for table in readiness["tables"].values():
            self.assertFalse(any(m.startswith("new_") for m in table["ready_models"]))
            self.assertIn("old_L0_n50", table["ready_models"])

    def test_complete_sweep_without_source_receipt_is_not_fit_ready(self):
        self.fill_new()
        self.build()
        readiness = json.loads((self.out / "fit_readiness.json").read_text())
        self.assertFalse(readiness["source_verified"])
        self.assertFalse(any(m.startswith("new_") for t in readiness["tables"].values() for m in t["ready_models"]))

    def test_complete_sweep_validates_all_eight_models_in_both_policies(self):
        self.fill_new()
        manifest = self.build(receipt=True)
        self.assertEqual(manifest["new_completed_cells"], 1120)
        readiness = json.loads((self.out / "fit_readiness.json").read_text())
        self.assertTrue(readiness["source_verified"])
        expected = {"new_L0"} | {"new_L{}h".format(n) for n in range(1, 8)}
        for item in readiness["tables"].values():
            self.assertTrue(expected.issubset(set(item["ready_models"])))

    def test_ten_run_sweep_requires_extension_before_fit_readiness(self):
        self.fill_new()
        self.use_ten_run_config()
        manifest = self.build(receipt=True)
        self.assertEqual(manifest["new_completed_cells"], 1120)
        self.assertEqual(manifest["new_expected_cells"], 2240)
        readiness = json.loads((self.out / "fit_readiness.json").read_text())
        for table in readiness["tables"].values():
            self.assertFalse(any(m.startswith("new_") for m in table["ready_models"]))
            self.assertIn("old_L1h_matched5", table["ready_models"])

    def test_complete_ten_run_sweep_keeps_historical_matched_five_separate(self):
        self.use_ten_run_config()
        self.fill_new()
        manifest = self.build(receipt=True)
        self.assertEqual(manifest["new_completed_cells"], 2240)
        self.assertEqual(manifest["new_expected_cells"], 2240)
        coverage = {r["model"]: r for r in self.table("completion_by_model.csv")}
        self.assertEqual(coverage["new_L1h"]["n_runs_expected"], "280")
        self.assertEqual(coverage["old_L1h_matched5"]["n_runs_expected"], "140")
        self.assertEqual(coverage["old_L1h_n50"]["n_runs_expected"], "1400")
        readiness = json.loads((self.out / "fit_readiness.json").read_text())
        for table in readiness["tables"].values():
            self.assertIn("new_L7h", table["ready_models"])
            provenance = table["model_provenance"]
            self.assertEqual(provenance["new_L1h"]["runs_per_map"], 10)
            self.assertEqual(provenance["old_L1h_matched5"]["runs_per_map"], 5)
            self.assertNotIn("old_L1h_matched10", provenance)
        cells = [r for r in self.table("cell_status.csv") if r["model"] == "new_L0"]
        self.assertEqual({int(r["canonical_cell"]) for r in cells}, set(range(280)))
        for row in cells:
            mi = int(row["map"].split("_")[1])
            run = int(row["run"])
            if run <= 5:
                self.assertEqual(int(row["canonical_cell"]), mi * 5 + run - 1)
            else:
                self.assertEqual(int(row["canonical_cell"]), 140 + mi * 5 + run - 6)

    def test_default_download_and_result_namespaces_are_separate(self):
        old = build.default_locations(self.repo, self.config)
        self.use_ten_run_config()
        new = build.default_locations(self.repo, self.config)
        self.assertEqual(old[0], self.repo / "data/validation_sweep_2622435/simulations")
        self.assertEqual(old[1], self.repo / "analysis/results/validation_2622435")
        self.assertEqual(new[0], self.repo / "data/validation_sweep_2622435_n10/simulations")
        self.assertEqual(new[1], self.repo / "analysis/results/validation_2622435_n10")

    def test_only_five_or_ten_integer_run_configs_are_accepted(self):
        for count in [0, 6, 20, 5.0, "10", True]:
            with self.subTest(count=count):
                self.config["new_runs_per_map"] = count
                self.config_path.write_text(json.dumps(self.config))
                with self.assertRaisesRegex(ValueError, "5 or 10"):
                    build.load_config(self.config_path)

    def test_extension_config_preserves_original_reference_definitions(self):
        original = json.loads((HERE / "datasets_20261023.json").read_text())
        extension = json.loads((HERE / "datasets_20261024_n10.json").read_text())
        self.assertEqual(original["new_runs_per_map"], 5)
        self.assertEqual(extension.pop("new_runs_per_map"), 10)
        original.pop("new_runs_per_map")
        self.assertEqual(original, extension)

    def test_historical_duplicate_run_suppresses_affected_map(self):
        item = self.config["historical"][0]
        path = self.repo / item["path"] / "map_0.csv"
        rows = build.csv_rows(path)
        self.write(path, rows + [rows[0]])
        self.build()
        row = next(r for r in self.table("completion_by_map.csv") if r["model"] == item["model"] and r["map"] == "map_0")
        self.assertEqual(row["n_runs_observed"], "0")
        self.assertEqual(row["coverage_complete"], "False")

    def test_first_five_historical_seeds_are_verified_separately(self):
        item = self.config["historical"][0]
        path = self.repo / item["path"] / "map_0.csv"
        rows = build.csv_rows(path)
        rows[0]["seed"] = "77"
        self.write(path, rows)
        self.build()
        cov = self.table("completion_by_map.csv")
        full = next(r for r in cov if r["model"] == item["model"] and r["map"] == "map_0")
        matched = next(r for r in cov if r["model"] == item["matched_model"] and r["map"] == "map_0")
        self.assertEqual(full["n_runs_observed"], "50")
        self.assertEqual(matched["n_runs_observed"], "0")

    def test_reference_identities_remain_distinct(self):
        self.build()
        scores = self.table("map_scores.csv")
        ids = {r["model"] for r in scores}
        self.assertTrue({"joe_2023", "legacy_fullinfo_original", "legacy_fullinfo_reverted", "old_L1h_n50", "new_L1h"}.issubset(ids))
        wide = self.table("model_scores_horizon_capped.csv")
        self.assertIn("joe", wide[0])
        self.assertNotIn("joe_2023", wide[0])
        self.assertNotEqual(wide[0]["joe"], wide[0]["legacy_fullinfo_original"])

    def test_nonempty_output_is_never_overwritten(self):
        self.out.mkdir()
        sentinel = self.out / "sentinel.txt"
        sentinel.write_text("preserve")
        with self.assertRaisesRegex(ValueError, "nonempty"):
            self.build()
        self.assertEqual(sentinel.read_text(), "preserve")

    def test_output_cannot_enter_simulation_or_reference_tree(self):
        for path in [self.root / "new-output", self.repo / "data/new-output", self.repo / "src/new-output", self.repo / "analysis/logan_pipeline/new-output"]:
            with self.subTest(path=path):
                with self.assertRaises(ValueError):
                    build.build(self.repo, self.root, path, self.config_path, run_comparisons=False)
                self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
