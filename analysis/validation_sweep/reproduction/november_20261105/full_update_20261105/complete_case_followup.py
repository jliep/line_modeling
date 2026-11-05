"""Conditional-success sensitivity, preserving map/seed and participant pairing."""
from pathlib import Path
import importlib.util,json,hashlib
import numpy as np
import pandas as pd
HERE=Path(__file__).resolve().parent;OUT=HERE/'complete_case';OUT.mkdir(exist_ok=True)
WORK=HERE.parent;REPO=Path('/Users/lie-panis/Library/CloudStorage/Dropbox/1. Research projects/2. Ongoing/Cutting the line/1. Code - worktrees/model-validation')
s=importlib.util.spec_from_file_location('analysis',WORK/'comprehensive_analysis_20261102/analyze.py')
A=importlib.util.module_from_spec(s);s.loader.exec_module(A)
N=2000;raw=pd.read_csv(HERE/'fits/outcomes.csv');lu=pd.read_csv(REPO/'data/scenarios/scenario_lookup.csv')
base=pd.read_csv(REPO/'data/scenarios/outcome_metrics.csv');line=pd.read_csv(REPO/'data/scenarios/completion_times.csv')
lines={r['map']:np.array([r[a] for a in A.AGENTS],int) for r in line.to_dict('records') if r['condition']=='line'}
prefix=raw.groupby('model').run.max().astype(int).to_dict()
groups={(m,mp):g.sort_values('run') for (m,mp),g in raw.groupby(['model','map'])}
indices={};cache={}
def score(model,maps,ref=None):
    values=[];draws=[]
    for mp in maps:
        key=model,mp,ref
        if key not in cache:
            g=groups[model,mp];n=prefix[model];assert len(g)==n
            t=g[A.AGENTS].to_numpy(int);ok=(t>0).all(1)
            if ref:
                rg=groups[ref,mp].iloc[:n];assert np.array_equal(g[['run','seed']],rg[['run','seed']])
                ok&=rg[A.AGENTS].gt(0).all(1).to_numpy()
            v=A.welfare(t,lines[mp],1000);seedkeys=tuple(zip(g.run.astype(int),g.seed.astype(int)))
            identity=mp,seedkeys
            if identity not in indices:
                rng=np.random.default_rng(A.stable_seed(42,'complete_case_followup',*identity));indices[identity]=rng.integers(n,size=(N,n))
            ix=indices[identity];num=np.where(ok,v,0)[ix].sum(1);den=ok[ix].sum(1)
            sampled=np.divide(num,den,out=np.full(N,np.nan),where=den>0)
            assert ok.any();cache[key]=(v[ok].mean(),sampled)
        p,b=cache[key];values.append(p);draws.append(b)
    return np.array(values)[None,:],np.column_stack(draws)
def paired_reference(model,ref,maps):
    n=prefix[model];points=[];draws=[]
    for mp in maps:
        g=groups[model,mp];rg=groups[ref,mp].iloc[:n]
        ok=g[A.AGENTS].gt(0).all(1).to_numpy()&rg[A.AGENTS].gt(0).all(1).to_numpy()
        v=A.welfare(rg[A.AGENTS].to_numpy(int),lines[mp],1000)
        identity=mp,tuple(zip(g.run.astype(int),g.seed.astype(int)));ix=indices[identity]
        den=ok[ix].sum(1);num=np.where(ok,v,0)[ix].sum(1)
        points.append(v[ok].mean());draws.append(np.divide(num,den,out=np.full(N,np.nan),where=den>0))
    return np.array(points)[None,:],np.column_stack(draws)
exps,_=A.experiments(REPO,lu,REPO/'analysis/results/reproduction_2622435/20261024T135604018338Z/crosscultural_provenance/actual_main_nonrepeat_trials.csv',False)
metrics=[('joe_univ','r'),('joe_moral','delta_R2'),('logan_moral','delta_R2')]
fits=[];diff=[];coverage=[]
for m,g in raw.groupby('model'):
    for mp,mg in g.groupby('map'):coverage.append(dict(model=m,map=mp,n_runs=len(mg),successful=int(mg.all_finished.sum())))
for subset in ['all','dopt','complement']:
    f=lu.copy()
    if subset!='all':f=f[A.flag(f.in_d_optimal)==(subset=='dopt')]
    f=f.merge(base[['stimulus']+A.BASE],left_on='preferred_label',right_on='stimulus',validate='one_to_one').sort_values('stimulus')
    humans={en:A.human_draws(next(e for e in exps if e['name']==en),f.stimulus.tolist(),N,42) for en,_ in metrics}
    own={}
    for model in prefix:
        p,b=score(model,f['map'].tolist());own[model]={}
        for en,metric in metrics:
            yp,yb,nh=humans[en];point=A.metrics(yp,p,f[A.BASE]);boot=A.metrics(yb,b,f[A.BASE])
            own[model][en]=(point[metric][0],boot[metric])
            fits.append(dict(model=model,subset=subset,experiment=en,metric=metric,estimate=float(point[metric][0]),
                **A.interval(boot[metric]),beta=float(point['beta_U_AW'][0]),n_participants=nh,
                n_success=int(raw[raw.model.eq(model)&raw['map'].isin(f['map'])].all_finished.sum()),
                definition='Each model conditions on its own entirely successful runs; successes are not clipped below1000'))
    for model in ['L0','H1_b1_nearest','H1_b1_queue','H1_b7','H2_b7','H7_b7','R1_b7','R2_b7']:
        for en,metric in metrics:
            p,b=own[model][en];rp,rb=own['H1_b7'][en]
            diff.append(dict(model=model,reference='H1_b7',subset=subset,experiment=en,definition='own_successes',difference=float(p-rp),**A.interval(b-rb)))
        p,b=score(model,f['map'].tolist(),ref='H1_b7');rp,rb=paired_reference(model,'H1_b7',f['map'].tolist())
        for en,metric in metrics:
            yp,yb,nh=humans[en];point=A.metrics(yp,p,f[A.BASE]);refp=A.metrics(yp,rp,f[A.BASE]);boot=A.metrics(yb,b,f[A.BASE]);refb=A.metrics(yb,rb,f[A.BASE])
            diff.append(dict(model=model,reference='H1_b7',subset=subset,experiment=en,definition='same_both_successful_runs',
                estimate_model=float(point[metric][0]),estimate_reference=float(refp[metric][0]),difference=float(point[metric][0]-refp[metric][0]),
                **A.interval(boot[metric]-refb[metric])))
    print('Finished conditional fits',subset,flush=True)
pd.DataFrame(fits).to_csv(OUT/'human_fits.csv',index=False);pd.DataFrame(diff).to_csv(OUT/'paired_contrasts.csv',index=False)
pd.DataFrame(coverage).to_csv(OUT/'success_coverage.csv',index=False)
(OUT/'manifest.json').write_text(json.dumps(dict(n_boot=N,scoring='Observed finite deposits, conditioning on all8agents depositing beforehorizon; noadditionalcap.',
    missing_bootstrap='If a draw selects no successful run for an included map, that entire fitdraw isundefined. Valid intervaldrawcountsreported; no mapsdropped.',
    source_sha256=hashlib.sha256((HERE/'fits/outcomes.csv').read_bytes()).hexdigest(),
    interpretation='Conditional-success sensitivity, not an estimate of overall model performance.'),indent=2)+'\n')
d=pd.DataFrame(diff);print(d[d.model.eq('L0')&d.subset.eq('all')].to_string(index=False))
