"""Scientific-contract tests for descriptive score comparisons."""
import csv
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


SPEC = importlib.util.spec_from_file_location("validation_compare", Path(__file__).resolve().parents[1] / "compare.py")
compare = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(compare)


class ComparisonTests(unittest.TestCase):
    def test_pearson_and_spearman(self):
        result = compare.correlations([0, 1, 4, 9], [0, 1, 2, 3])
        self.assertAlmostEqual(result["spearman_rho"], 1)
        self.assertLess(result["pearson_r"], 1)
        self.assertGreater(result["pearson_r"], .95)

    def test_spearman_ties_use_average_ranks(self):
        self.assertEqual(compare.ranks([8, 1, 1, 9]), [2, .5, .5, 3])
        self.assertAlmostEqual(compare.correlations([0, 0, 1], [0, 0, 4])["spearman_rho"], 1)

    def test_constant_and_insufficient_scores_are_not_reported_as_correlated(self):
        self.assertEqual(compare.correlations([1, 1, 1], [2, 3, 4])["status"], "constant_score")
        self.assertEqual(compare.correlations([1, 2], [3, 4])["status"], "insufficient_n")

    def test_map_and_stimulus_weighting_are_explicit(self):
        scores = {"complete_case": {"new_L0": {"a": 0, "b": 1, "c": 3}, "old": {"a": 0, "b": 3, "c": 2}}}
        lookup = [{"preferred_label": "a1", "map": "a"}, {"preferred_label": "a2", "map": "a"},
                  {"preferred_label": "b1", "map": "b"}, {"preferred_label": "c1", "map": "c"}]
        rows = compare.model_correlations(scores, ["new_L0", "old"], ["complete_case"], lookup, False)
        pair = {r["unit"]: r for r in rows if r["panel"] == "pairwise"}
        self.assertEqual(pair["map"]["n_units"], 3)
        self.assertEqual(pair["stimulus_weighted"]["n_units"], 4)
        self.assertEqual(pair["stimulus_weighted"]["n_maps"], 3)
        self.assertNotEqual(pair["map"]["pearson_r"], pair["stimulus_weighted"]["pearson_r"])

    def test_global_common_panel_retains_unstarted_models(self):
        scores = {"complete_case": {"new_L0": {"a": 0, "b": 1, "c": 3}, "old": {"a": 0, "b": 3, "c": 2}}}
        lookup = [{"preferred_label": m, "map": m} for m in "abc"]
        rows = compare.model_correlations(scores, ["new_L0", "new_L1h", "old"], ["complete_case"], lookup, False)
        self.assertTrue(all(r["n_units"] == 0 for r in rows if r["panel"] == "common_all_models"))

    def test_repeated_stimuli_do_not_make_two_maps_sufficient(self):
        scores = {"complete_case": {"new_L0": {"a": 0, "b": 1}, "old": {"a": 1, "b": 0}}}
        lookup = [{"preferred_label": name, "map": map_name} for name, map_name in [("a1", "a"), ("a2", "a"), ("b1", "b")]]
        rows = compare.model_correlations(scores, ["new_L0", "old"], ["complete_case"], lookup, False)
        row = next(r for r in rows if r["panel"] == "pairwise" and r["unit"] == "stimulus_weighted")
        self.assertEqual(row["n_units"], 3)
        self.assertEqual(row["n_maps"], 2)
        self.assertIsNone(row["pearson_r"])
        self.assertEqual(row["status"], "insufficient_maps")

    def test_partial_coverage_excluded_and_zero_is_valid(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "map_scores.csv"
            rows = [dict(model="new_L0", policy="complete_case", map="a", score=0, coverage_complete=True),
                    dict(model="new_L0", policy="complete_case", map="b", score=5, coverage_complete=False)]
            compare.write_csv(path, rows, list(rows[0]))
            scores, _, _, _ = compare.load_scores(path)
            self.assertEqual(scores["complete_case"]["new_L0"], {"a": 0})
            scores, _, _, _ = compare.load_scores(path, allow_partial=True)
            self.assertEqual(scores["complete_case"]["new_L0"], {"a": 0, "b": 5})

    def test_duplicate_map_score_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "map_scores.csv"
            row = dict(model="new_L0", policy="complete_case", map="a", score=0, coverage_complete=True)
            compare.write_csv(path, [row, row], list(row))
            with self.assertRaises(ValueError):
                compare.load_scores(path)

    def test_per_map_differences_keep_sign_and_scale(self):
        scores = {"complete_case": {"new_L0": {"a": 2, "b": -1}, "old_L0_n50": {"a": 0, "b": 3}}}
        raw = {("complete_case", "new_L0", m): {} for m in "ab"}
        rows, summaries = compare.model_differences(scores, raw, ["new_L0", "old_L0_n50"], ["complete_case"])
        self.assertEqual([r["delta"] for r in rows], [2, -4])
        self.assertEqual(summaries[0]["mean_delta"], -1)
        self.assertAlmostEqual(summaries[0]["rmse"], 10 ** .5)

    def test_human_join_is_by_historical_context_not_row_order(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "humans.csv"
            compare.write_csv(path, [dict(context="C", mean=30), dict(context="A", mean=10), dict(context="B", mean=20)], ["context", "mean"])
            scores = {"complete_case": {"new_L0": {"a": 1, "b": 2, "c": 3}}}
            lookup = [{"preferred_label": m + "1", "map": m, "cogsci 23": m.upper()} for m in "abc"]
            rows = compare.human_correlations(scores, ["new_L0"], ["complete_case"], lookup, path, False)
            self.assertTrue(all(r["pearson_r"] == 1 for r in rows))

    def test_missing_human_context_is_not_silently_dropped(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "humans.csv"
            compare.write_csv(path, [dict(context="A", mean=10)], ["context", "mean"])
            with self.assertRaises(ValueError):
                compare.human_correlations({}, [], [], [{"preferred_label": "b1", "map": "b", "cogsci 23": "B"}], path, False)

    def test_run_creates_empty_but_labelled_outputs_without_eligible_scores(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            rows = [dict(model=model, policy="complete_case", map=m, score="", coverage_complete=False)
                    for model in ["new_L0", "new_L1h"] for m in "abc"]
            compare.write_csv(folder / "map_scores.csv", rows, list(rows[0]))
            lookup = folder / "lookup.csv"
            compare.write_csv(lookup, [dict(preferred_label=m+"1", map=m) for m in "abc"], ["preferred_label", "map"])
            report = compare.run(folder, lookup)
            self.assertFalse(report["allow_partial"])
            self.assertEqual(report["plots"]["status"], "not_generated")
            self.assertTrue((folder / "model_correlations.csv").is_file())
            self.assertTrue((folder / "map_score_differences.csv").is_file())
            self.assertEqual(json.loads((folder / "comparison_report.json").read_text())["human_fit_rows"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
