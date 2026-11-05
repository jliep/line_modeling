import importlib.util
from pathlib import Path
import unittest
import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy.stats import pearsonr

spec=importlib.util.spec_from_file_location('repro',Path(__file__).resolve().parents[1]/'bootstrap_reproduction.py')
r=importlib.util.module_from_spec(spec);spec.loader.exec_module(r)

class ReproductionTests(unittest.TestCase):
    def test_projection_matches_statsmodels(self):
        gen=np.random.RandomState(8)
        base=gen.normal(size=(39,3));score=gen.normal(size=39)
        y=gen.normal(size=(10,39))+.4*score
        results=r.metrics_many(y,score,base)
        for i,row in enumerate(y):
            b=sm.OLS(row,sm.add_constant(base)).fit()
            f=sm.OLS(row,sm.add_constant(np.column_stack([base,score]))).fit()
            self.assertAlmostEqual(results['r'][i],pearsonr(row,score).statistic,places=12)
            self.assertAlmostEqual(results['R2_baseline'][i],b.rsquared,places=12)
            self.assertAlmostEqual(results['R2_full'][i],f.rsquared,places=12)
            self.assertAlmostEqual(results['delta_R2'][i],f.rsquared-b.rsquared,places=12)
            self.assertAlmostEqual(results['beta_U_AW'][i],f.params[-1],places=12)

    def test_missing_bootstrap_cells_match_finite_ols(self):
        gen=np.random.RandomState(22);base=gen.normal(size=(12,3))
        score=gen.normal(size=12);y=gen.normal(size=(3,12));y[1,2]=np.nan
        got=r.metrics_many(y,score,base)
        mask=np.isfinite(y[1])
        f=sm.OLS(y[1,mask],sm.add_constant(np.column_stack([base[mask],score[mask]]))).fit()
        b=sm.OLS(y[1,mask],sm.add_constant(base[mask])).fit()
        self.assertAlmostEqual(got['delta_R2'][1],f.rsquared-b.rsquared,places=12)

    def test_participant_bootstrap_matches_legacy_with_repeated_trials(self):
        data=pd.DataFrame({'p':['b','a','a','a','c','c','b'],
                           's':['x','x','x','y','x','y','y'],
                           'j':[1,3,5,7,2,9,4]})
        means,n=r.participant_means(data,['x','y'],'p','j','s',10,42)
        rng=np.random.RandomState(42)
        for i in range(10):
            chosen=rng.choice(data.p.unique(),size=n,replace=True)
            exact=pd.concat([data.loc[data.p.eq(p)] for p in chosen]).groupby('s').j.mean()
            np.testing.assert_allclose(means[i],exact.reindex(['x','y']))

    def test_identical_models_paired_contrast_exact_zero(self):
        gen=np.random.RandomState(42)
        ys=gen.normal(size=(20,10));x=gen.normal(size=10);base=gen.normal(size=(10,3))
        a=r.metrics_many(ys,x,base);b=r.metrics_many(ys,x,base)
        for metric in a:
            np.testing.assert_array_equal(a[metric]-b[metric],np.zeros(20))

    def test_incomplete_map_excluded_from_common_panel(self):
        rows=[]
        for m in r.NEW_MODELS:
            rows.extend([dict(model=m,policy='complete_case',map='done',score=1.,coverage_complete=True),
                         dict(model=m,policy='complete_case',map='partial',score=2.,coverage_complete=m!='new_L7h')])
        ready={'tables':{'model_scores_complete_case.csv':{'ready_models':['new_L0','new_L1h']}}}
        panels=r.make_panels(pd.DataFrame(rows),ready,'complete_case')
        self.assertEqual(panels[1][2],{'done'})
        self.assertNotIn('new_L7h',panels[0][1])

    def test_poster_smoothed_tail(self):
        a=r.paired_tail(np.ones(2000))
        self.assertAlmostEqual(a['poster_smoothed_two_sided_tail'],2/2001)
        self.assertEqual(a['probability_difference_gt_zero'],1.)
        self.assertEqual(r.paired_tail(np.zeros(10))['poster_smoothed_two_sided_tail'],1.)

    def test_percentile_interval_ignores_nonfinite_draws(self):
        got=r.interval([1,2,3,np.nan,np.inf])
        self.assertEqual(got['n_boot_valid'],3)
        self.assertEqual(got['mean'],2.)
        self.assertAlmostEqual(got['ci_lo'],1.05)

if __name__=='__main__':unittest.main()
