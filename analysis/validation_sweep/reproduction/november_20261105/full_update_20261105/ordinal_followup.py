"""Extract actual ordinal coefficients and direct predictive contrasts without pooling folds."""
from pathlib import Path
import json,hashlib,sys
import numpy as np
import pandas as pd
HERE=Path(__file__).resolve().parent;ROOT=HERE.parent/'logan_comparison_20261103'
OUT=HERE/'ordinal_followup';OUT.mkdir(exist_ok=True)
PRIMARY=ROOT/'primary_horizon1000_all_v2';REFERENCE=ROOT/'reference_horizon1000_all_v2'
MODELS=['L0','H1_b1_nearest','H1_b1_queue','H1_b7','H2_b7','H7_b7','R1_b7','R2_b7','old_L1h_n50']
def folder(m,f):return (REFERENCE if m.startswith('old') else PRIMARY)/'fits'/(m+'__all__fold'+str(f))
def participant_scores(m):
    rows=[]
    for f in range(5):
        p=folder(m,f);assert json.loads((p/'status.json').read_text())['phase']=='COMPLETE'
        rows.extend(json.loads((p/'private/heldout_participant_scores.json').read_text()))
    d=pd.DataFrame(rows).set_index('participant_hash').sort_index();assert len(d)==1932 and d.index.is_unique
    return d
pairs=[('H2_b7','H1_b7'),('H7_b7','H2_b7'),('H1_b7','H1_b1_nearest'),('H1_b1_queue','H1_b7'),
       ('H2_b7','H1_b1_queue'),('old_L1h_n50','H2_b7'),('H1_b7','L0')]
results=[]
for model,ref in pairs:
    a,b=participant_scores(model),participant_scores(ref);assert a.index.equals(b.index)
    assert a.country.equals(b.country)
    delta=a.log_predictive_density-b.log_predictive_density
    se=np.sqrt(len(delta)*delta.var(ddof=1));rng=np.random.default_rng(42);boot=np.zeros(2000)
    for country in sorted(a.country.unique()):
        values=delta[a.country.eq(country)].to_numpy()
        for start in range(0,2000,200):boot[start:start+200]+=rng.choice(values,(200,len(values))).sum(1)
    results.append(dict(model=model,reference=ref,delta=float(delta.sum()),paired_se=float(se),signal_over_se=float(delta.sum()/se),
        lo=float(np.quantile(boot,.025)),hi=float(np.quantile(boot,.975)),per_trial=float(delta.sum()/25116),
        warning='Short-chain convergence warnings remain. Bootstrap excludes fitting MonteCarlo and simulation-seed uncertainty.'))
pd.DataFrame(results).to_csv(OUT/'direct_predictive_contrasts.csv',index=False)
coefs=[];countries=[];foldmeans=[]
for m in MODELS:
    for f in range(5):
        p=folder(m,f);prov=json.loads((p/'fit_provenance.json').read_text());data=np.load(p/'population_checkpoint.npz')
        assert prov['predictors'][0]=='univ_agg_welfare';mu=data['mu_slopes'][:,:,:,0]
        # Each posterior draw averages the20country slopes; countries are not resampled.
        draws=mu.mean(axis=2);flat=draws.reshape(-1)
        foldmeans.append(dict(model=m,fold=f,mean=float(flat.mean()),lo=float(np.quantile(flat,.025)),hi=float(np.quantile(flat,.975))))
        if f!=0:continue
        cmean=draws.mean(axis=1)
        coefs.append(dict(model=m,fold=0,mean=float(flat.mean()),lo=float(np.quantile(flat,.025)),hi=float(np.quantile(flat,.975)),
            mean_raw_score_unit=float(flat.mean()/prov['training_sample_sd'][0]),training_predictor_sd=float(prov['training_sample_sd'][0]),
            n_participants=prov['n_training_participants'],n_trials=prov['n_training_trials'],
            chain_mean_1=float(cmean[0]),chain_mean_2=float(cmean[1]),
            definition='Equal-country average of actual fitted universalization slopes; one common trainingfold, not pooled CVposteriors.'))
        for i,c in enumerate(prov['countries']):
            values=mu[:,:,i].reshape(-1)
            countries.append(dict(model=m,country=c,fold=0,mean=float(values.mean()),lo=float(np.quantile(values,.025)),hi=float(np.quantile(values,.975))))
pd.DataFrame(coefs).to_csv(OUT/'ordinal_coefficients_common_fold.csv',index=False)
pd.DataFrame(countries).to_csv(OUT/'ordinal_coefficients_by_country_common_fold.csv',index=False)
pd.DataFrame(foldmeans).to_csv(OUT/'ordinal_coefficient_means_each_fold.csv',index=False)
def tree(j,k):return 1 if k==0 else 1+sum(tree(i,k-1) for i in range(1,j))
counts=[dict(level=k,agents=8,maximum_policy_calls_per_round=sum(tree(j,k) for j in range(1,9)),
             nested_forecast_calls_per_round=sum(tree(j,k) for j in range(1,9))-8) for k in range(8)]
pd.DataFrame(counts).to_csv(OUT/'heuristic_reasoning_call_counts.csv',index=False)
(OUT/'manifest.json').write_text(json.dumps(dict(models=MODELS,coefficients='Actual latent ordinal country slopes on standardized predictors, controlling for theotherthreecovariates.',
    folds='Coefficient overview uses only fold0trainingpeople; fiveoverlappingfoldposteriors are not pooled. Otherfold means supplied separately.',
    prediction='Direct participant-paired fivefold contrasts on1932heldoutpeople,25116responses.',
    tree_counts='Structural maximum if all8agentsactive, budget7, nodepositionsdistinct; parking/earlyexitcanreducecalls. Includes8actualchoices.',
    diagnostics='All original qualityflags retained; no stable-coefficient claim based solely on positive intervals.'),indent=2)+'\n')
print(pd.DataFrame(results).drop(columns='warning').to_string(index=False))
print(pd.DataFrame(coefs)[['model','mean','lo','hi','chain_mean_1','chain_mean_2']].to_string(index=False))
print(pd.DataFrame(counts).to_string(index=False))
