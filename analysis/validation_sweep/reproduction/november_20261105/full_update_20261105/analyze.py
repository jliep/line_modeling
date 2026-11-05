"""Complete warm/cold comparison, joint participant and intact within-map run bootstrap."""
from pathlib import Path
import ast, csv, hashlib, importlib.util, json, sys
from datetime import datetime, timezone
import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent
WORK=HERE.parent
REPO=Path('/Users/lie-panis/Library/CloudStorage/Dropbox/1. Research projects/2. Ongoing/Cutting the line/1. Code - worktrees/model-validation')
spec=importlib.util.spec_from_file_location('old_analysis',WORK/'completed_focus_20261103/data/build_expanded.py')
B=importlib.util.module_from_spec(spec);spec.loader.exec_module(B)
A=B.A; NBOOT=B.NBOOT
OUT=HERE/'fits';OUT.mkdir(exist_ok=True)
COLD=['L0','H1_b1_nearest','H1_b1_queue']+[f'H{i}_b7' for i in range(1,8)]+['R1_b7','R2_b7']
WARM=['L0','H1_b1_nearest','H1_b7','H2_b7','H7_b7']
labels={'L0':'L0','H1_b1_nearest':'L1 nearest 1','H1_b1_queue':'L1 previous 1',
        **{f'H{i}_b7':f'L{i}' for i in range(1,8)},'R1_b7':'Rollout L1','R2_b7':'Rollout L2',
        'old_L0_n50':'Old L0','old_L1h_n50':'Old L1','old_realL1_fixed_n50':'Old rollout L1'}

def write(name,rows):pd.DataFrame(rows).to_csv(OUT/name,index=False)
rows=[];prefix={};sources={};coverage=[]
for model in COLD:
    ci=next(i for i,c in enumerate(B.C.CONDITIONS) if c['id']==model)
    found={}
    for ri in range(20):
        for mi,mp in enumerate(B.C.MAPS):
            identifier=B.C.cell(ci,mi,ri)
            r=B.E.validate(identifier,B.DATA)
            if r is not None:
                path=B.C.output_path(identifier,B.DATA)
                sources[str(path)]=B.sha(path)
                found[mp,ri+1]=dict(r,model=model,base_model=model,arm='cold',label=labels[model])
    n=0
    while n<20 and all((mp,n+1) in found for mp in B.C.MAPS):n+=1
    assert n>0
    prefix[model]=n
    rows.extend(v for (mp,run),v in found.items() if run<=n)
    coverage.append(dict(model=model,base_model=model,arm='cold',runs_per_map=n,used=28*n,available=len(found)))
old=pd.read_csv(WORK/'completed_focus_20261103/data/fit_outcomes.csv')
for model in B.OLD:
    g=old[old.model.eq(model)].copy();assert len(g)==560
    g['base_model']=model;g['arm']='historical';g['label']=labels[model]
    rows.extend(g.to_dict('records'));prefix[model]=20
    coverage.append(dict(model=model,base_model=model,arm='historical',runs_per_map=20,used=560,available=560))
cases=pd.read_csv(HERE/'case_outcomes.csv')
assert len(cases)==2800 and cases.warm_finished.all()
for model in WARM:
    key=model+'_T02';prefix[key]=20
    for rr in cases[cases.condition.eq(model)].to_dict('records'):
        with open(rr['warm_path']) as f:r=next(csv.DictReader(f))
        rows.append(dict(r,model=key,base_model=model,arm='warm',label=labels[model]))
        sources[rr['warm_path']]=B.sha(rr['warm_path'])
    coverage.append(dict(model=key,base_model=model,arm='warm',runs_per_map=20,used=560,available=560))
raw=pd.DataFrame(rows)
for col in A.AGENTS+['run','seed']:raw[col]=pd.to_numeric(raw[col]).astype(int)
raw['run_elapsed_seconds']=pd.to_numeric(raw.run_elapsed_seconds)
assert not raw.duplicated(['model','map','run']).any()
lu=pd.read_csv(B.LU);base=pd.read_csv(B.BASE);line=pd.read_csv(B.LINE)
lines={r['map']:np.array([r[a] for a in A.AGENTS],int) for r in line.to_dict('records') if r['condition']=='line'}
raw['map_line_last_round']=raw['map'].map({m:int(x.max()) for m,x in lines.items()})
raw['all_finished']=raw[A.AGENTS].gt(0).all(axis=1)
raw['n_unfinished']=raw[A.AGENTS].eq(-1).sum(axis=1)
raw['mean_rounds']=raw[A.AGENTS].mean(axis=1).where(raw.all_finished)
write('outcomes.csv',raw);write('coverage.csv',coverage)
scorer=B.Scores(raw,lines,prefix)
exps,_=A.experiments(REPO,lu,B.SESSION,False)
fits=[];contrasts=[];map_scores=[];prefix_points=[]
metadata=raw.groupby('model').first()[['base_model','arm','label']].to_dict('index')
for subset in ['all','dopt','complement']:
    frame=lu.copy()
    if subset!='all':frame=frame[A.flag(frame.in_d_optimal)==(subset=='dopt')]
    frame=frame.merge(base[['stimulus']+A.BASE],left_on='preferred_label',right_on='stimulus',validate='one_to_one').sort_values('stimulus')
    humans={en:A.human_draws(next(e for e in exps if e['name']==en),frame.stimulus.tolist(),NBOOT,42) for en,_ in B.METRICS}
    for policy in B.POLICIES:
        cache={}
        for model in prefix:
            xp=scorer.estimate(model,frame['map'].tolist(),policy)[None,:]
            xb=scorer.estimate(model,frame['map'].tolist(),policy,True)
            cache[model]={}
            g=raw[raw.model.eq(model)&raw['map'].isin(frame['map'])]
            for en,metric in B.METRICS:
                yp,yb,nh=humans[en]
                pm=A.metrics(yp,xp,frame[A.BASE]);bm=A.metrics(yb,xb,frame[A.BASE])
                cache[model][en]=(pm[metric][0],bm[metric])
                fits.append(dict(model=model,**metadata[model],subset=subset,policy=policy,experiment=en,metric=metric,
                    estimate=float(pm[metric][0]),beta_U_AW=float(pm['beta_U_AW'][0]),**A.interval(bm[metric]),
                    runtime_mean_seconds=float(g.run_elapsed_seconds.mean()),n_maps=frame['map'].nunique(),n_stimuli=len(frame),
                    runs_per_map=prefix[model],n_runs=len(g),n_unfinished=int((~g.all_finished).sum()),n_participants=nh))
            if subset=='all':
                for mp in B.C.MAPS:
                    mpv=scorer.estimate(model,[mp],policy)[0]
                    map_scores.append(dict(model=model,base_model=metadata[model]['base_model'],arm=metadata[model]['arm'],policy=policy,map=mp,score=mpv))
        for model in WARM:
            for ref in [model,'H1_b7_T02']:
                key=model+'_T02'
                for en,metric in B.METRICS:
                    p,b=cache[key][en];rp,rb=cache[ref][en]
                    contrasts.append(dict(model=key,reference=ref,subset=subset,policy=policy,experiment=en,metric=metric,
                        difference=float(p-rp),**A.interval(b-rb),paired_runs_per_map=20))
        if subset=='all' and policy in ['map_scaled4','horizon1000']:
            yp=humans['joe_univ'][0]
            for model in WARM:
                for n in range(1,21):
                    for arm,key in [('cold',model),('warm',model+'_T02')]:
                        xp=scorer.estimate(key,frame['map'].tolist(),policy,n=n)[None,:]
                        prefix_points.append(dict(model=model,arm=arm,n=n,policy=policy,r=float(A.metrics(yp,xp,frame[A.BASE])['r'][0])))
        write('human_fits.csv',fits);write('paired_fit_contrasts.csv',contrasts)
        print('Finished',subset,policy,flush=True)
write('map_scores.csv',map_scores);write('seed_prefix_points.csv',prefix_points)
absrows=[];paired=[];by_map=[]
for model,g in raw.groupby('model',sort=False):
    t=g[A.AGENTS].to_numpy(int);h=np.minimum(1000,4*g.map_line_last_round.to_numpy())[:,None]
    cap4=np.where(t==-1,h,np.minimum(t,h));cap1000=np.where(t==-1,1000,t)
    absrows.append(dict(model=model,**metadata[model],runs_per_map=prefix[model],n_runs=len(g),n_maps=28,
        unfinished_runs=int((~g.all_finished).sum()),unfinished_agents=int((t==-1).sum()),failure_rate=float((~g.all_finished).mean()),
        mean_rounds_complete=float(g.mean_rounds.mean()),mean_capped_map4=float(cap4.mean()),mean_capped1000=float(cap1000.mean()),
        runtime_mean_seconds=float(g.run_elapsed_seconds.mean())))
    ref='H1_b7_T02' if metadata[model]['arm']=='warm' else 'H1_b7'
    a=raw[raw.model.eq(ref)&raw.run.le(prefix[model])].sort_values(['map','run'])
    b=g.sort_values(['map','run']);assert np.array_equal(a[['map','run','seed']],b[['map','run','seed']])
    both=a.all_finished.to_numpy()&b.all_finished.to_numpy();dif=b[A.AGENTS].mean(1).to_numpy()-a[A.AGENTS].mean(1).to_numpy()
    n=prefix[model];rng=np.random.default_rng(A.stable_seed(42,'absolute_full_reference',n));ix=rng.integers(n,size=(NBOOT,28,n))
    dd=dif.reshape(28,n)[np.arange(28)[None,:,None],ix];ww=both.reshape(28,n)[np.arange(28)[None,:,None],ix]
    draws=np.where(ww,dd,0).sum((1,2))/ww.sum((1,2))
    paired.append(dict(model=model,reference=ref,both_finish=int(both.sum()),difference=float(dif[both].mean()),**A.interval(draws)))
    for mp,mg in g.groupby('map'):by_map.append(dict(model=model,map=mp,runs=len(mg),unfinished=int((~mg.all_finished).sum())))
write('absolute_summary.csv',absrows);write('paired_absolute.csv',paired);write('failure_by_map.csv',by_map)
cor=[];ms=pd.DataFrame(map_scores)
for policy,g in ms.groupby('policy'):
    wide=g.pivot(index='map',columns='model',values='score');repeat=lu[['map']].join(wide,on='map').drop(columns='map')
    for a in prefix:
        for b in prefix:cor.append(dict(policy=policy,model_a=a,model_b=b,r_maps=float(wide[a].corr(wide[b])),r_stimuli=float(repeat[a].corr(repeat[b]))))
write('model_correlations.csv',cor)
assert len(fits)==len(prefix)*3*len(B.POLICIES)*3
assert np.isfinite(pd.DataFrame(fits)[['estimate','ci_lo','ci_hi']]).all().all()
manifest=dict(created_utc=datetime.now(timezone.utc).isoformat(),n_boot=NBOOT,models=prefix,source_receipts_verified=True,
    bootstrap='Participant and intact within-map run resampling; canonical draw indices shared across temperatures/models; maps held fixed.',
    logan_panel='OLS delta R2; hierarchical ordinal CV is a separate cold-only completed fit.',
    runtime='Descriptive wall-clock runtime; cluster hardware differs.',inputs_sha256=sources,
    outputs_sha256={p.name:B.sha(p) for p in OUT.glob('*.csv')})
(OUT/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
print('COMPLETE',len(fits),'fit estimates',flush=True)
