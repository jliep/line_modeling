import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from continue_comparison import merge_view, numeric_checks


class ContinuationTests(unittest.TestCase):
    def test_short_fit_warnings_remain_flags_and_do_not_block_authorized_analysis(self):
        summary = dict(total_joint_log_predictive_density=-8000,
            sampler=dict(divergences=2, total_posterior_draws=1000,
                population_max_rank_rhat=1.12, population_min_bulk_ess=40,
                population_min_tail_ess=30, quality_flags=["rhat", "ess"]))
        self.assertEqual(numeric_checks(summary), [])

    def test_unusable_sampling_and_nonfinite_predictive_scores_block(self):
        summary = dict(total_joint_log_predictive_density=float("nan"),
                       sampler=dict(divergences=1000, total_posterior_draws=1000))
        self.assertEqual(len(numeric_checks(summary)), 2)

    def test_postprocessing_view_keeps_source_fit_outputs_in_their_original_queues(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            configs = []
            for i, model in enumerate(["H1_b7", "old_L1h_n50"]):
                queue = root / ("queue" + str(i))
                queue.mkdir()
                config = dict(policy="horizon1000", subset="all", inputs="same frozen inputs",
                    num_samples=500, num_warmup=500, n_chains=2, python=sys.executable,
                    models=[model], jobs=[dict(id=model + "__all__fold0", model=model, fold=0)])
                (queue / "queue_config.json").write_text(json.dumps(config))
                configs.append(queue)
            view = root / "merged"
            merge_view(configs, view)
            self.assertTrue((view / "fits/H1_b7__all__fold0").is_symlink())
            self.assertTrue(json.loads((view / "queue_config.json").read_text())["postprocessing_only"])
            self.assertTrue((view / "public/model_comparison.csv").exists())
            self.assertFalse((configs[0] / "fits/H1_b7__all__fold0").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
