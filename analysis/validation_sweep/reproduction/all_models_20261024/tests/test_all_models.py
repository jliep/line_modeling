import importlib.util
from pathlib import Path
import unittest
import numpy as np
import pandas as pd

spec = importlib.util.spec_from_file_location('all_models', Path(__file__).parents[1] / 'bootstrap_all_models.py')
a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)


class PanelTests(unittest.TestCase):
    def fixture(self, full=False):
        models = ['new_L0'] + [f'new_L{i}h' for i in range(1, 8)]
        rows = []
        for m in models:
            for j in range(28):
                rows.append(dict(model=m, policy='complete_case', map=f'm{j}',
                    score=1., coverage_complete=full or j < (19 if m == 'new_L7h' else 28)))
        ready = models if full else models[:3]
        receipt = {'tables': {'model_scores_complete_case.csv': {'ready_models': ready + a.REFERENCES}}}
        return models, pd.DataFrame(rows), receipt

    def test_partial_higher_models_only_use_same_common_maps(self):
        models, data, receipt = self.fixture()
        panels = a.panel_specs(data, receipt, 'complete_case', models)
        self.assertEqual(panels[0][1][:3], models[:3])
        self.assertNotIn('new_L7h', panels[0][1])
        self.assertEqual(len(panels[1][2]), 19)
        self.assertTrue(panels[1][3])
        self.assertEqual(panels[1][1][:8], models)

    def test_absent_l8_does_not_empty_actual_eight_model_panel(self):
        models, data, receipt = self.fixture()
        panel = a.panel_specs(data, receipt, 'complete_case', models + ['new_L8h'])[1]
        self.assertEqual(len(panel[2]), 19)
        self.assertNotIn('new_L8h', panel[1])
        self.assertEqual(panel[0], 'common_complete_8_models')

    def test_completed_sweep_full_panel_contains_all_eight(self):
        models, data, receipt = self.fixture(full=True)
        panels = a.panel_specs(data, receipt, 'complete_case', models)
        self.assertEqual(len(panels), 1)
        self.assertEqual(panels[0][1][:8], models)
        self.assertIsNone(panels[0][2])
        self.assertFalse(panels[0][3])

    def test_a_ninth_ready_model_is_accepted_without_code_change(self):
        models, data, receipt = self.fixture(full=True)
        extra = data.loc[data.model.eq('new_L7h')].copy()
        extra['model'] = 'new_L8h'
        data = pd.concat([data, extra])
        receipt['tables']['model_scores_complete_case.csv']['ready_models'].append('new_L8h')
        panels = a.panel_specs(data, receipt, 'complete_case', models + ['new_L8h'])
        self.assertIn('new_L8h', panels[0][1])
        self.assertEqual(len(panels), 1)

    def test_nonfinite_score_never_counted_complete_common_map(self):
        models, data, receipt = self.fixture()
        data.loc[data.model.eq('new_L5h') & data['map'].eq('m0'), 'score'] = np.nan
        panel = a.panel_specs(data, receipt, 'complete_case', models)[1]
        self.assertNotIn('m0', panel[2])

    def test_failure_policies_use_the_same_common_finite_panel(self):
        models, data, receipt = self.fixture()
        capped = data.copy()
        capped['policy'] = 'horizon_capped'
        data.loc[data.model.eq('new_L5h') & data['map'].eq('m0'), 'score'] = np.nan
        data = pd.concat([data, capped])
        receipt['tables']['model_scores_horizon_capped.csv'] = receipt['tables']['model_scores_complete_case.csv']
        cc = a.panel_specs(data, receipt, 'complete_case', models)[1]
        cap = a.panel_specs(data, receipt, 'horizon_capped', models)[1]
        self.assertEqual(cc[2], cap[2])
        self.assertNotIn('m0', cap[2])

    def test_predefined_subset_and_complement_partition_stimuli(self):
        frame = pd.DataFrame({'stimulus': list('abcdef'), 'map': ['same'] * 6})
        parts = a.split_subsets(frame, {'a', 'c'})
        self.assertEqual(parts['dopt'].stimulus.tolist(), ['a', 'c'])
        self.assertEqual(parts['discarded'].stimulus.tolist(), ['b', 'd', 'e', 'f'])
        self.assertEqual(len(parts['all']), 6)

    def test_repeat_and_duplicate_session_trials_rejected(self):
        trials = pd.DataFrame(dict(trial_type=['main'] * 13, is_repeat_trial=[False] * 13,
            excluded=[False] * 13, participant_uid=['p'] * 13,
            stimulus=[str(i) for i in range(13)], answer=[1] * 13, country=['c'] * 13))
        self.assertEqual(len(a.session_experiments(trials, True)), 2)
        bad = trials.copy()
        bad.loc[0, 'is_repeat_trial'] = True
        with self.assertRaises(ValueError):
            a.session_experiments(bad, False)
        bad = trials.copy()
        bad.loc[0, 'stimulus'] = '1'
        with self.assertRaises(ValueError):
            a.session_experiments(bad, False)


if __name__ == '__main__':
    unittest.main()
