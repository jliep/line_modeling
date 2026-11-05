import unittest
import numpy as np
import pandas as pd
from analyze import metrics, welfare, run_values, aggregate, Scores, panels

class ScientificChecks(unittest.TestCase):
    def test_varying_predictor_matches_direct_ols(self):
        rng=np.random.default_rng(32)
        b=rng.normal(size=(18,3));xs=rng.normal(size=(8,18));ys=rng.normal(size=(8,18))
        result=metrics(ys,xs,b)
        for i,(y,x) in enumerate(zip(ys,xs)):
            bb=np.column_stack([np.ones(18),b]);ff=np.column_stack([bb,x])
            rb=1-np.sum((y-bb@np.linalg.lstsq(bb,y,rcond=None)[0])**2)/np.sum((y-y.mean())**2)
            rf=1-np.sum((y-ff@np.linalg.lstsq(ff,y,rcond=None)[0])**2)/np.sum((y-y.mean())**2)
            self.assertAlmostEqual(result['r'][i],np.corrcoef(y,x)[0,1])
            self.assertAlmostEqual(result['R2_baseline'][i],rb)
            self.assertAlmostEqual(result['delta_R2'][i],rf-rb)
    def test_horizon_caps_successes_and_failures(self):
        line=np.ones(8)*20
        t=np.array([[700,-1,10,10,10,10,10,10]])
        self.assertEqual(welfare(t,line,500)[0],(160-1060)/20)
    def test_failed_runs_not_missing(self):
        t=np.array([[10]*8,[-1]*8]);line=np.array([20]*8)
        self.assertEqual(aggregate(run_values(t,line,'horizon1000'),'horizon1000'),-194.)
        cc=run_values(t,line,'complete_case')
        self.assertEqual(aggregate(cc,'complete_case'),4.)
        self.assertTrue(np.isnan(aggregate(cc[1:],'complete_case')))
    def test_shared_run_blocks_and_stimulus_variants(self):
        rows=[]
        for m in ['L0','H1_b7']:
            for r in range(5):
                rows.append(dict(model=m,map='a',run=r+1,seed=100+r,
                                 **{f'agent_{k}':10+r for k in range(1,9)}))
        s=Scores(pd.DataFrame(rows),{'a':np.array([20]*8)},100,42)
        a=s.estimate('L0',['a','a'],'horizon1000')
        b=s.estimate('H1_b7',['a','a'],'horizon1000')
        np.testing.assert_array_equal(a,b)
        np.testing.assert_array_equal(a[:,0],a[:,1])
        self.assertGreater(a[:,0].std(),0)
    def test_collinear_predictor_adds_no_r2(self):
        b=np.arange(36).reshape(12,3)
        y=np.arange(12)**2
        result=metrics(y,b[:,0],b)
        self.assertEqual(result['delta_R2'][0],0.)
    def test_panels_do_not_call_partial_coverage_full(self):
        rows=[dict(condition=m,map=f'm{i}',complete_map=True) for m in ['L0','H1_b7'] for i in range(6)]
        specs=panels(pd.DataFrame(rows),pd.DataFrame({'id':['L0','H1_b7']}))
        self.assertFalse(any(n=='full_28maps' for n,_,_ in specs))
        self.assertTrue(any(n=='H1_budget_curve' and len(ms)==6 for n,_,ms in specs))

if __name__=='__main__':unittest.main()
