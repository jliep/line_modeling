"""Numerical and leakage tests for the actual participant-grouped CV design."""
import copy
import csv
import json
from pathlib import Path
import tempfile
import unittest
import numpy as np
from scipy.special import expit, logsumexp
from cv_core import (assemble_design, integrate_person, observed_log_probs,
                     participant_seed, score_new_participants)
import summarize_cv


class CoreTests(unittest.TestCase):
    def fixture(self):
        scores, covariates, trials, folds = [], [], [], []
        for i in range(39):
            scores.append(dict(stimulus="s" + str(i), in_d_optimal=str(i < 20), model=str(i)))
            covariates.append(dict(stimulus="s" + str(i), univ_agg_welfare=str(i),
                one_cut_agg_welfare=str(i ** 2), one_cut_inequality=str(i + .5), ordinal_harm=str(i % 3)))
        k = 0
        for c in ["Alpha", "Zulu"]:
            for i in range(5):
                uid = c + str(i)
                folds.append(dict(participant_uid=uid, country=c, fold=str(i)))
                for repeat in range(2):
                    trials.append(dict(trial_id=str(k), participant_uid=uid, country=c,
                        stimulus="s" + str(i), answer=str(1 + (k % 5)), trial_type="main",
                        is_repeat_trial="false", excluded="false"))
                    k += 1
        return trials, scores, covariates, folds

    def design(self, fixture=None):
        return assemble_design(*(fixture or self.fixture()), "model", "all", 0)

    def test_training_only_sample_standardization_and_explicit_indices(self):
        trials, scores, covs, folds = self.fixture()
        design = self.design((trials, scores, covs, folds))
        raw_train = [float(r["stimulus"][1:]) for r in trials
                     if not r["participant_uid"].endswith("0")]
        self.assertAlmostEqual(design["center"][0], np.mean(raw_train))
        self.assertAlmostEqual(design["scale"][0], np.std(raw_train, ddof=1))
        scores[0]["model"] = "10000"
        changed = self.design((trials, scores, covs, folds))
        np.testing.assert_array_equal(design["center"], changed["center"])
        np.testing.assert_array_equal(design["scale"], changed["scale"])
        self.assertGreater(changed["test"][0]["x"][0, 0], 1000)
        self.assertEqual(design["n_training_participants"], 8)
        self.assertEqual(design["n_test_participants"], 2)
        self.assertEqual(design["countries"], ["Alpha", "Zulu"])

    def test_heldout_judgments_do_not_change_training_inputs(self):
        data = self.fixture()
        first = self.design(data)
        for row in data[0]:
            if row["participant_uid"].endswith("0"):
                row["answer"] = "5"
        changed = self.design(data)
        for key in ["x_train", "y_train", "country_train", "individual_train", "individual_country"]:
            np.testing.assert_array_equal(first[key], changed[key])

    def test_country_mismatch_and_duplicate_folds_are_rejected(self):
        trials, scores, covs, folds = self.fixture()
        trials[0]["country"] = "Wrong country"
        with self.assertRaisesRegex(ValueError, "country mismatch"):
            self.design((trials, scores, covs, folds))
        data = self.fixture()
        data[3].append(data[3][0])
        with self.assertRaisesRegex(ValueError, "Duplicate participant"):
            self.design(data)

    def test_log_probabilities_match_original_distribution_at_regular_values(self):
        cuts = np.asarray([-1., 0., 1., 2.])
        eta = np.asarray([-.5, 0., .2, .8, 2.])
        probs = np.diff(np.concatenate([np.zeros((5, 1)), expit(cuts - eta[:, None]), np.ones((5, 1))], axis=-1), axis=-1)
        actual = observed_log_probs(eta, cuts, np.arange(5))
        np.testing.assert_allclose(actual, np.log(probs[np.arange(5), np.arange(5)]), atol=1e-12)

    def test_extreme_predictors_remain_finite(self):
        eta = np.asarray([-1000., 1000., -500., 500., 10000.])
        actual = observed_log_probs(eta, np.asarray([-1., 0., 1., 2.]), np.arange(5))
        self.assertTrue(np.isfinite(actual).all())

    def test_shared_person_effects_integrate_joint_trials_not_separate_marginals(self):
        population = dict(cutpoints=np.tile(np.asarray([-1., 0., 1., 2.]), (100, 1, 1)),
            sigma_delta=np.ones((100, 1)), mu_slopes=np.zeros((100, 1, 4)),
            sigma_slopes=np.zeros((100, 1, 4)))
        person = dict(country_id=0, x=np.zeros((2, 4)), y=np.asarray([0, 4]))
        actual, ess = integrate_person(population, person, particles=4096, seed=2468)
        nodes, weights = np.polynomial.hermite.hermgauss(80)
        delta = nodes * np.sqrt(2)
        exact = np.log(np.sum(weights * expit(-1 + delta) * expit(-2 - delta)) / np.sqrt(np.pi))
        incorrect = (np.log(np.sum(weights * expit(-1 + delta)) / np.sqrt(np.pi)) +
                     np.log(np.sum(weights * expit(-2 - delta)) / np.sqrt(np.pi)))
        self.assertAlmostEqual(actual, exact, delta=.005)
        self.assertGreater(abs(actual - incorrect), .4)
        self.assertGreater(ess, 1000)

    def test_effect_draws_are_common_between_models_and_separate_between_blocks(self):
        first = participant_seed(12, 0, "all", "uid", 0)
        self.assertEqual(first, participant_seed(12, 0, "all", "uid", 0))
        self.assertNotEqual(first, participant_seed(12, 0, "all", "uid", 1))
        self.assertNotEqual(first, participant_seed(12, 1, "all", "uid", 0))

    def test_zero_effect_variance_reduces_to_ordinary_joint_likelihood(self):
        pop = dict(cutpoints=np.tile(np.asarray([-1., 0., 1., 2.]), (10, 1, 1)),
            sigma_delta=np.zeros((10, 1)), mu_slopes=np.ones((10, 1, 4)) * .2,
            sigma_slopes=np.zeros((10, 1, 4)))
        person = dict(uid="one", participant_hash="hashed", country="A", country_id=0,
            x=np.ones((3, 4)), y=np.asarray([0, 2, 4]))
        expected = observed_log_probs(np.ones(3) * .8, np.asarray([-1., 0., 1., 2.]), person["y"]).sum()
        scores = score_new_participants(pop, dict(test=[person]), 0, "all", particles=3, blocks=2)
        self.assertAlmostEqual(scores[0]["log_predictive_density"], expected)
        self.assertAlmostEqual(scores[0]["integration_block_gap"], 0)


class AggregationTests(unittest.TestCase):
    def fixture(self, root):
        jobs = []
        for fold in range(5):
            for model in ["H1_b7", "L0"]:
                job = dict(id=model + str(fold), model=model, fold=fold)
                jobs.append(job)
                out = root / "fits" / job["id"]
                (out / "private").mkdir(parents=True)
                (out / "status.json").write_text(json.dumps(dict(phase="COMPLETE")))
                (out / "fold_summary.json").write_text(json.dumps(dict(sampler=dict(quality_flags=[]))))
                values = []
                for i in range(2):
                    score = -2.0 if model == "H1_b7" else -3.0
                    values.append(dict(participant_hash=str(fold) + str(i), country="A", n_trials=13,
                        log_predictive_density=score, integration_block_lpd=[score, score]))
                (out / "private/heldout_participant_scores.json").write_text(json.dumps(values))
        (root / "queue_config.json").write_text(json.dumps(dict(jobs=jobs,
            models=["H1_b7", "L0", "pending_model"], policy="horizon1000", subset="all")))

    def test_paired_participant_scores_sum_and_incomplete_models_do_not_make_figure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.fixture(root)
            summarize_cv.main(["--queue", str(root), "--bootstrap", "20"])
            with (root / "public/model_comparison.csv").open() as f:
                rows = {r["model"]: r for r in csv.DictReader(f)}
            self.assertEqual(float(rows["L0"]["delta_joint_log_predictive_density"]), -10)
            self.assertEqual(float(rows["L0"]["paired_participant_se"]), 0)
            self.assertEqual(rows["L0"]["n_participants"], "10")
            self.assertEqual(rows["pending_model"]["n_common_folds"], "0")
            self.assertFalse((root / "public/predictive_model_comparison.png").exists())

    def test_duplicate_person_across_folds_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.fixture(root)
            for model in ["L0", "H1_b7"]:
                path = root / "fits" / (model + "1") / "private/heldout_participant_scores.json"
                values = json.loads(path.read_text())
                values[0]["participant_hash"] = "00"
                path.write_text(json.dumps(values))
            with self.assertRaisesRegex(ValueError, "multiple held-out folds"):
                summarize_cv.main(["--queue", str(root), "--bootstrap", "20"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
