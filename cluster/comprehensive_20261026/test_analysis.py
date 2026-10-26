import argparse,csv,sys,unittest
from pathlib import Path
import test_campaign as T
import build_analysis as B
C=T.C

class AnalysisTests(T.CampaignTests):
    # Retain the shared temporary-bundle fixture, without repeating its test methods.
    def test_consistent_capping(self):
        self.assertEqual(B.score([600,-1],[20,30],500),(50-1000)/30)
        self.assertEqual(B.score([10,20],[20,30],1000),(50-30)/30)

    def test_complete_map_retains_a_horizon_run(self):
        for ri in range(5):
            cell=C.cell(0,0,ri);self.save_row(cell,self.row(cell,failed=ri==0))
        repo=self.root/'fake_repo';(repo/'data/scenarios').mkdir(parents=True)
        B.save(repo/'data/scenarios/completion_times.csv',[
            dict(map=m,condition='line',**{'agent_%d'%k:20 for k in range(1,9)}) for m in C.MAPS])
        B.save(repo/'data/scenarios/scenario_lookup.csv',[
            dict(preferred_label=m+'_stim',map=m,condition='1cut',in_d_optimal=False) for m in C.MAPS])
        args=argparse.Namespace(repo=repo,
            out=self.root/'analysis_test',results_root=self.root/'data/simulations',runs_per_map=5)
        B.run(args)
        rows=B.read(args.out/'map_scores.csv')
        primary=[r for r in rows if r['policy']=='horizon1000']
        self.assertEqual(len(primary),1)
        self.assertEqual(primary[0]['n_runs'],'5')
        self.assertEqual(primary[0]['n_scored_runs'],'5')
        self.assertEqual(float(primary[0]['unfinished_run_fraction']),.2)
        cc=next(r for r in rows if r['policy']=='complete_case')
        self.assertEqual(cc['n_scored_runs'],'4')
        coverage=B.read(args.out/'coverage.csv')
        self.assertEqual(sum(r['complete_map']=='True' for r in coverage),1)

# The inherited fixture methods are useful checks but need not run twice here.
for name in list(vars(T.CampaignTests)):
    if name.startswith('test_'):setattr(AnalysisTests,name,None)

if __name__=='__main__':unittest.main()
