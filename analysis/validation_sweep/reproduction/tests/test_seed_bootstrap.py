import importlib.util
from pathlib import Path
import unittest
import numpy as np

spec = importlib.util.spec_from_file_location('seed_bootstrap', Path(__file__).resolve().parents[1] / 'seed_bootstrap.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class TestSeedBootstrap(unittest.TestCase):
    def test_whole_run_scores_keep_agent_covariation(self):
        times = np.array([[10] * 8, [20] * 8, [-1] + [20] * 7])
        scores = m.run_scores(times, [15] * 8, [1000] * 3)
        np.testing.assert_allclose(scores['complete_case'][:2], [40 / 15, -40 / 15])
        self.assertTrue(np.isnan(scores['complete_case'][2]))
        self.assertAlmostEqual(scores['horizon_capped'][2], (120 - 1140) / 15)
        draws = np.array([[0, 0, 0], [1, 1, 1], [0, 1, 0]])
        np.testing.assert_allclose(m.resampled_mean(scores['complete_case'], draws), [40 / 15, -40 / 15, 40 / 45])

    def test_all_failed_draw_stays_missing(self):
        actual = m.resampled_mean([np.nan, 1], np.array([[0, 0], [0, 1], [1, 1]]))
        self.assertTrue(np.isnan(actual[0]))
        np.testing.assert_allclose(actual[1:], [1, 1])

    def test_variable_score_metrics_equal_ols(self):
        rng = np.random.default_rng(18)
        y, xs, base = rng.normal(size=39), rng.normal(size=(7, 39)), rng.normal(size=(39, 3))
        actual = m.fixed_y_metrics(xs, y, base)
        baseline = np.column_stack([np.ones(39), base])
        sst = ((y - y.mean())**2).sum()
        sseb = ((y - baseline @ np.linalg.lstsq(baseline, y, rcond=None)[0])**2).sum()
        for i, x in enumerate(xs):
            full = np.column_stack([baseline, x])
            ssef = ((y - full @ np.linalg.lstsq(full, y, rcond=None)[0])**2).sum()
            self.assertAlmostEqual(actual['r'][i], np.corrcoef(x, y)[0, 1])
            self.assertAlmostEqual(actual['delta_R2'][i], (sseb - ssef) / sst)

    def test_missing_map_does_not_change_panel(self):
        rng = np.random.default_rng(81)
        x = rng.normal(size=(2, 20)); x[0, 3] = np.nan
        result = m.fixed_y_metrics(x, rng.normal(size=20), rng.normal(size=(20, 3)))
        self.assertTrue(np.isnan(result['r'][0]))
        self.assertTrue(np.isfinite(result['r'][1]))


if __name__ == '__main__':
    unittest.main()
