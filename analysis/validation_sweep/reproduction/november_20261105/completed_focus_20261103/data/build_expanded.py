"""Available-prefix model display, with full-L1 comparisons using shared seeds."""
from pathlib import Path
from datetime import datetime,timezone
import csv,hashlib,importlib.util,json,sys
import numpy as np
import pandas as pd

OUT=Path(__file__).resolve().parent
WORK=OUT.parents[1]
REPO=Path('/Users/lie-panis/Library/CloudStorage/Dropbox/1. Research projects/2. Ongoing/Cutting the line/1. Code - worktrees/model-validation')
ANALYSIS=WORK/'comprehensive_analysis_20261102/analyze.py'
spec=importlib.util.spec_from_file_location('expanded_analysis_helpers',ANALYSIS)
A=importlib.util.module_from_spec(spec);spec.loader.exec_module(A)
BUNDLE=REPO/'cluster/comprehensive_20261026/bundle'
sys.path.insert(0,str(BUNDLE))
import campaign as C,experiment as E
SOURCE='b6c464e189ad87fc5a3245882607358bca397f34e66a8c757ff0bd2f7cb68fe6'
SOURCE_MANIFEST=E.verify();assert SOURCE_MANIFEST['bundle_id']==SOURCE
E.manifest=lambda:SOURCE_MANIFEST
CURRENT=['L0','H1_b1_nearest','H1_b1_queue','H1_b7','H2_b7','H7_b7','R1_b7','R2_b7']
OLD=['old_L0_n50','old_L1h_n50','old_realL1_fixed_n50']
LABELS={'L0':'L0','H1_b1_nearest':'L1 nearest 1','H1_b1_queue':'L1 queue 1',
        'H1_b7':'L1 full','H2_b7':'L2 full','H7_b7':'L7 full',
        'R1_b7':'Rollout L1','R2_b7':'Rollout L2',
        'old_L0_n50':'Old L0','old_L1h_n50':'Old L1 heuristic',
        'old_realL1_fixed_n50':'Old rollout L1'}
DATA=REPO/'data/comprehensive_20261026/b6c464e189ad/simulations'
HIST=REPO/'analysis/results/meeting_2622435_n5/20261024T190437381011Z/score_snapshot/run_outcomes.csv'
ROLL=WORK/'rollout_reference_20261025/historical_rollout_run_outcomes.csv'
SESSION=REPO/'analysis/results/reproduction_2622435/20261024T135604018338Z/crosscultural_provenance/actual_main_nonrepeat_trials.csv'
LU=REPO/'data/scenarios/scenario_lookup.csv';BASE=REPO/'data/scenarios/outcome_metrics.csv'
LINE=REPO/'data/scenarios/completion_times.csv'
NBOOT=2000;SEED=42
POLICIES=['horizon1000','map_scaled2','map_scaled3','map_scaled4','map_scaled8']
METRICS=[('joe_univ','r'),('joe_moral','delta_R2'),('logan_moral','delta_R2')]

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def horizon(policy,line):return 1000 if policy=='horizon1000' else min(1000,int(policy.removeprefix('map_scaled'))*max(line))

def meta(model):
    if model in OLD:return dict(group='historical',level=np.nan,budget=np.nan,selector=None)
    if model=='L0':return dict(group='L0',level=0,budget=0,selector=None)
    p=model.split('_')
    return dict(group='rollout' if p[0][0]=='R' else 'heuristic',level=int(p[0][1:]),
                budget=int(p[1][1:]),selector=p[2] if len(p)>2 else 'full')

class Scores:
    def __init__(self,data,lines,prefix):
        self.raw={(m,mp):g.sort_values('run') for (m,mp),g in data.groupby(['model','map'])}
        self.lines=lines;self.prefix=prefix;self.cache={};self.indices={}
    def estimate(self,model,maps,policy,bootstrap=False,n=None):
        n=self.prefix[model] if n is None else n
        values=[]
        for mp in maps:
            key=model,mp,policy,n
            if key not in self.cache:
                g=self.raw[model,mp];g=g[g.run.le(n)]
                assert len(g)==n and g.run.tolist()==list(range(1,n+1))
                line=self.lines[mp];scores=A.welfare(g[A.AGENTS].to_numpy(int),line,horizon(policy,line))
                seedkeys=tuple(zip(g.run.astype(int),g.seed.astype(int)))
                identity=mp,seedkeys
                if identity not in self.indices:
                    rng=np.random.default_rng(A.stable_seed(SEED,'expanded',*identity))
                    self.indices[identity]=rng.integers(n,size=(NBOOT,n))
                self.cache[key]=float(scores.mean()),scores[self.indices[identity]].mean(1)
            point,draws=self.cache[key];values.append(draws if bootstrap else point)
        return np.column_stack(values) if bootstrap else np.asarray(values)

def main():
    rows=[];invalid=[];paths=[];coverage=[];prefix={}
    for model in CURRENT:
        ci=next(i for i,c in enumerate(C.CONDITIONS) if c['id']==model)
        found={}
        for ri in range(20):
            for mi,mp in enumerate(C.MAPS):
                identifier=C.cell(ci,mi,ri)
                try:r=E.validate(identifier,DATA)
                except (ValueError,KeyError,OSError,csv.Error) as exc:
                    invalid.append(dict(model=model,map=mp,run=ri+1,error=str(exc)));continue
                if r is None:continue
                r=dict(r,model=model)
                for k in A.AGENTS+['run','seed','rounds_executed']:r[k]=int(r[k])
                r['run_elapsed_seconds']=float(r['run_elapsed_seconds'])
                found[mp,ri+1]=r
                paths.append(C.output_path(identifier,DATA))
        k=0
        for n in range(1,21):
            if all((mp,n) in found for mp in C.MAPS):k=n
            else:break
        assert k>0
        prefix[model]=k
        coverage.append(dict(model=model,label=LABELS[model],target_runs_per_map=20,
            available_valid_csvs=len(found),runs_per_map=k,n_maps=28,n_runs_used=28*k,
            valid_extra_csvs_not_in_balanced_prefix=len(found)-28*k,asterisk=k<20,
            display_label=LABELS[model]+('*' if k<20 else '')+f' (n={k})'))
        rows.extend(r for (mp,n),r in found.items() if n<=k)
    assert not invalid,invalid
    current=pd.DataFrame(rows)
    hist=pd.read_csv(HIST);roll=pd.read_csv(ROLL)
    old=pd.concat([hist[hist.model.isin(OLD)],roll[roll.model.isin(OLD)]],ignore_index=True)
    old=old[old.run.between(1,20)].copy()
    for model in OLD:
        prefix[model]=20
        g=old[old.model.eq(model)]
        assert len(g)==560 and g.groupby('map').size().eq(20).all()
        coverage.append(dict(model=model,label=LABELS[model],target_runs_per_map=20,
            available_valid_csvs=560,runs_per_map=20,n_maps=28,n_runs_used=560,
            valid_extra_csvs_not_in_balanced_prefix=0,asterisk=False,
            display_label=LABELS[model]+' (n=20)'))
    pd.DataFrame(coverage).to_csv(OUT/'coverage.csv',index=False)
    all_data=pd.concat([current,old],ignore_index=True)
    assert not all_data.duplicated(['model','map','run']).any()
    for model,n in prefix.items():
        g=all_data[all_data.model.eq(model)]
        ref=current[current.model.eq('H1_b7')&current.run.le(n)]
        a=g.set_index(['map','run']).sort_index();b=ref.set_index(['map','run']).sort_index()
        assert a.index.equals(b.index) and np.array_equal(a.seed.astype(int),b.seed.astype(int)),model
    lu,base,line=pd.read_csv(LU),pd.read_csv(BASE),pd.read_csv(LINE)
    lines={r['map']:np.array([r[a] for a in A.AGENTS],int) for r in line.to_dict('records') if r['condition']=='line'}
    summaries=[];scale_context=[]
    for model in CURRENT:
        g=current[current.model.eq(model)];t=g[A.AGENTS].to_numpy(int)
        g=current.loc[current.model.eq(model)].copy()
        h=np.array([min(1000,4*max(lines[m])) for m in g['map']])[:,None]
        cap4=np.where(t==-1,h,np.minimum(t,h));cap1000=np.where(t==-1,1000,t)
        norm=np.array([max(lines[m]) for m in g['map']])[:,None]
        ratios=t/norm
        context=dict(model=model,runs_per_map=prefix[model],max_success_ratio=float(ratios[t>0].max()))
        for k in [2,3,4,8]:context[f'late_success_agents_k{k}']=int(((t>0)&(ratios>k)).sum())
        scale_context.append(context)
        g['n_unfinished']=(t==-1).sum(1);g['all_finished']=(t>0).all(1)
        g['map_line_last_round']=norm[:,0];g['map_cap4']=h[:,0]
        g['mean_capped_rounds1000']=cap1000.mean(1);g['mean_capped_rounds_map4']=cap4.mean(1)
        g['mean_rounds']=np.where(g.all_finished,t.mean(1),np.nan)
        current.loc[g.index,'n_unfinished']=g.n_unfinished
        current.loc[g.index,'all_finished']=g.all_finished
        current.loc[g.index,'map_line_last_round']=g.map_line_last_round
        current.loc[g.index,'map_cap4']=g.map_cap4
        current.loc[g.index,'mean_capped_rounds1000']=g.mean_capped_rounds1000
        current.loc[g.index,'mean_capped_rounds_map4']=g.mean_capped_rounds_map4
        current.loc[g.index,'mean_rounds']=g.mean_rounds
        summaries.append(dict(model=model,label=LABELS[model],runs_per_map=prefix[model],
            n_maps=28,n_runs=len(g),n_agents=t.size,unfinished_runs=int((t==-1).any(1).sum()),
            unfinished_agents=int((t==-1).sum()),failure_rate=float((t==-1).any(1).mean()),
            mean_capped_rounds1000=float(cap1000.mean()),mean_capped_rounds_map4=float(cap4.mean()),
            mean_rounds_complete_runs=float(g.loc[g.all_finished,'mean_rounds'].mean()),
            runtime_mean_seconds=float(g.run_elapsed_seconds.mean()),
            late_success_agents_after4=int(((t>h)&(t>0)).sum())))
    current.to_csv(OUT/'current_outcomes.csv',index=False)
    all_data.to_csv(OUT/'fit_outcomes.csv',index=False)
    pd.DataFrame(summaries).to_csv(OUT/'absolute_summary.csv',index=False)
    pd.DataFrame(scale_context).sort_values('model').to_csv(OUT/'completion_scale_context.csv',index=False)
    print('Coverage:',prefix,flush=True)

    # Every pair uses only the canonical runs present for both the model and full L1.
    absolute=[];paired_rows=[]
    for model in CURRENT:
        n=min(prefix[model],prefix['H1_b7'])
        a=current[current.model.eq('H1_b7')&current.run.le(n)].sort_values(['map','run'])
        b=current[current.model.eq(model)&current.run.le(n)].sort_values(['map','run'])
        assert np.array_equal(a.seed,b.seed)
        ta=a[A.AGENTS].to_numpy(int);tb=b[A.AGENTS].to_numpy(int)
        fa=(ta>0).all(1);fb=(tb>0).all(1);both=fa&fb
        difference=tb.mean(1)-ta.mean(1)
        point=float(difference[both].mean())
        rng=np.random.default_rng(A.stable_seed(SEED,'absolute_full_reference',n))
        ix=rng.integers(n,size=(NBOOT,28,n))
        d=difference.reshape(28,n);w=both.reshape(28,n)
        sampled_d=d[np.arange(28)[None,:,None],ix];sampled_w=w[np.arange(28)[None,:,None],ix]
        draws=np.where(sampled_w,sampled_d,0).sum((1,2))/sampled_w.sum((1,2))
        interval=A.interval(draws)
        row=dict(model=model,reference='H1_b7',runs_per_map=n,n_shared_runs=28*n,
            both_finish=int(both.sum()),only_reference_finishes=int((fa&~fb).sum()),
            only_model_finishes=int((fb&~fa).sum()),neither_finishes=int((~fa&~fb).sum()),
            difference_model_minus_full=point,**interval,
            runtime_mean_seconds=float(b.run_elapsed_seconds.mean()),
            conditional='Mean rounds per agent on only the same map/seed runs where both finish')
        absolute.append(row)
        for j,(_,rr) in enumerate(a.iterrows()):
            paired_rows.append(dict(model=model,map=rr['map'],run=int(rr.run),seed=int(rr.seed),
                reference_finishes=bool(fa[j]),model_finishes=bool(fb[j]),both_finish=bool(both[j]),
                difference_model_minus_full=float(difference[j]) if both[j] else np.nan))
    pd.DataFrame(absolute).to_csv(OUT/'paired_absolute_vs_full.csv',index=False)
    pd.DataFrame(paired_rows).to_csv(OUT/'paired_absolute_runs.csv',index=False)

    scorer=Scores(all_data,lines,prefix)
    exps,human_files=A.experiments(REPO,lu,SESSION,False)
    fits=[];contrasts=[];map_scores=[]
    for subset in ['all','dopt','complement']:
        frame=lu.copy()
        if subset!='all':frame=frame[A.flag(frame.in_d_optimal)==(subset=='dopt')]
        frame=frame.merge(base[['stimulus']+A.BASE],left_on='preferred_label',right_on='stimulus',validate='one_to_one').sort_values('stimulus')
        assert (len(frame),frame['map'].nunique())=={'all':(39,28),'dopt':(20,16),'complement':(19,15)}[subset]
        humans={en:A.human_draws(next(e for e in exps if e['name']==en),frame.stimulus.tolist(),NBOOT,SEED) for en,_ in METRICS}
        for policy in POLICIES:
            for model in CURRENT+OLD:
                n=prefix[model]
                g=all_data[all_data.model.eq(model)&all_data['map'].isin(frame['map'])]
                xp=scorer.estimate(model,frame['map'].tolist(),policy)[None,:]
                xb=scorer.estimate(model,frame['map'].tolist(),policy,True)
                for en,metric in METRICS:
                    yp,yb,nh=humans[en]
                    p=A.metrics(yp,xp,frame[A.BASE]);boot=A.metrics(yb,xb,frame[A.BASE]);bounds=A.interval(boot[metric])
                    fits.append(dict(panel='available_prefix',model=model,label=LABELS[model],
                        subset=subset,policy=policy,experiment=en,metric=metric,
                        estimate=float(p[metric][0]),ci_lo=bounds['ci_lo'],ci_hi=bounds['ci_hi'],
                        beta_U_AW=float(p['beta_U_AW'][0]),**meta(model),
                        runtime_mean_seconds=float(g.run_elapsed_seconds.mean()),n_maps=int(frame['map'].nunique()),
                        n_runs=len(g),runs_per_map=n,target_runs_per_map=20,asterisk=n<20,
                        n_unfinished=int((g[A.AGENTS]==-1).any(axis=1).sum()),n_participants=nh))
                if subset=='all':
                    for mp,s in zip(frame['map'],xp[0]):map_scores.append(dict(model=model,policy=policy,map=mp,score=s,runs_per_map=n))
                if model in CURRENT:
                    # Recompute the full-L1 reference at exactly this model's prefix n.
                    rp=scorer.estimate('H1_b7',frame['map'].tolist(),policy,n=n)[None,:]
                    rb=scorer.estimate('H1_b7',frame['map'].tolist(),policy,True,n=n)
                    for en,metric in METRICS:
                        yp,yb,_=humans[en]
                        pm=A.metrics(yp,xp,frame[A.BASE]);pr=A.metrics(yp,rp,frame[A.BASE])
                        bm=A.metrics(yb,xb,frame[A.BASE]);br=A.metrics(yb,rb,frame[A.BASE])
                        contrasts.append(dict(subset=subset,policy=policy,experiment=en,metric=metric,
                            model=model,reference='H1_b7',runs_per_map=n,n_maps=int(frame['map'].nunique()),
                            difference_model_minus_full=float(pm[metric][0]-pr[metric][0]),
                            **A.interval(bm[metric]-br[metric]),
                            pairing='Same participant draw and exact same canonical map/run/seed prefix for both models'))
            pd.DataFrame(fits).to_csv(OUT/'human_fits.csv',index=False)
            pd.DataFrame(contrasts).to_csv(OUT/'paired_fit_vs_full.csv',index=False)
            print('Finished',subset,policy,flush=True)
    fit=pd.DataFrame(fits)
    assert len(fit)==495 and np.isfinite(fit[['estimate','ci_lo','ci_hi','beta_U_AW']]).all().all()
    pd.DataFrame(map_scores).drop_duplicates().to_csv(OUT/'map_scores.csv',index=False)
    cross=[]
    scores=pd.DataFrame(map_scores).drop_duplicates()
    for policy,g in scores.groupby('policy'):
        wide=g.pivot(index='map',columns='model',values='score')
        repeated=lu[['map']].join(wide,on='map');corr=repeated.drop(columns='map').corr()
        for ma in corr.index:
            for mb in corr.columns:cross.append(dict(policy=policy,model_a=ma,model_b=mb,r=float(corr.loc[ma,mb])))
    pd.DataFrame(cross).to_csv(OUT/'model_score_correlations.csv',index=False)
    used=[ANALYSIS,HIST,ROLL,SESSION,LU,BASE,LINE,Path(__file__)]+human_files
    manifest=dict(created_utc=datetime.now(timezone.utc).isoformat(),source_bundle_id=SOURCE,
        target_runs_per_map=20,balanced_prefix_per_model=prefix,n_boot=NBOOT,seed=SEED,
        current_valid_inputs=sum(r['available_valid_csvs'] for r in coverage if r['model'] in CURRENT),
        current_invalid_inputs=invalid,n_maps=28,
        displayed_estimands='All28 maps, each model uses its own largest complete canonical prefix at or below20; asterisk marksn<20',
        pairwise_estimands='Every model compared ONLY to fullL1 at the same shared canonical prefix; valid unfinished runs retained',
        ci='Joint participant and intact run bootstrap, maps held fixed; all pairedcontrast draws shareindices',
        logan='Joe-style OLS incremental R2, not hierarchical ordinal fits',
        historical='Old source labels n50 but only first20used; historical hardware/finishconventions differ',
        inputs_sha256={str(p):sha(p) for p in used},
        valid_current_csv_sha256={str(p):sha(p) for p in paths},
        outputs_sha256={p.name:sha(p) for p in OUT.glob('*.csv')})
    (OUT/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print('EXPANDED COMPLETE',OUT,flush=True)

if __name__=='__main__':main()
