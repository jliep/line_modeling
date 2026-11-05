#!/usr/bin/env python3
"""Separate reproduction of participant bootstrap r and incremental OLS R2.

Uses fixed corrected/historical scores from a verified validation snapshot.
It never changes simulations, legacy analyses or downloaded observations.
All models within a panel share the same participant resamples and stimuli.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import sys
from datetime import datetime, timezone
import numpy as np
import pandas as pd

BASELINE = ['aggregate_welfare', 'ordinal_harm_blind', 'inequality']
NEW_MODELS = ['new_L0'] + [f'new_L{i}h' for i in range(1,8)]
REFERENCES = ['old_L0_n50','old_L1h_n50','old_L2h_n50',
              'old_L0_matched5','old_L1h_matched5','old_L2h_matched5',
              'legacy_fullinfo_original','joe']
POLICIES = ['complete_case','horizon_capped']
CONTRASTS = [('new_L1h','new_L0'),('new_L2h','new_L1h'),
             ('new_L1h','old_L1h_n50'),('new_L2h','old_L1h_n50'),
             ('new_L1h','old_L1h_matched5'),('new_L2h','old_L1h_matched5'),
             ('new_L1h','legacy_fullinfo_original'),('new_L2h','legacy_fullinfo_original'),
             ('new_L1h','joe'),('new_L2h','joe')]


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def participant_means(long, stimuli, pcol, jcol, scol, n_boot=2000, seed=42):
    """Resample whole people; sums/counts preserve unequal repeated-trial counts.

    This is algebraically identical to bootstrap_significance._resample_means,
    including duplicates, using the same RandomState.choice stream. Unlike
    fast_bootstrap's pivot means it does not silently equal-weight repeated
    participant/stimulus observations when counts differ.
    """
    d = long.loc[long[scol].isin(stimuli), [pcol,jcol,scol]].dropna().copy()
    participants = d[pcol].unique()
    if len(participants) < 2:
        raise ValueError('Need at least two observed participants')
    grouped = d.groupby([pcol,scol])[jcol].agg(['sum','count'])
    sums = grouped['sum'].unstack().reindex(index=participants, columns=stimuli).fillna(0).to_numpy(float)
    counts = grouped['count'].unstack().reindex(index=participants, columns=stimuli).fillna(0).to_numpy(float)
    rng = np.random.RandomState(seed)
    out = np.full((n_boot,len(stimuli)), np.nan)
    # Avoid enormous participant x bootstrap x stimulus arrays on pooled Logan.
    for i in range(n_boot):
        draws = rng.choice(len(participants),size=len(participants),replace=True)
        # Sampling matrix rows retains RandomState.choice ordering of legacy API.
        numerator, denominator = sums[draws].sum(0), counts[draws].sum(0)
        np.divide(numerator,denominator,out=out[i],where=denominator>0)
    return out, len(participants)


def metrics_many(y, score, baseline):
    """Pearson and in-sample OLS metrics, row per outcome vector.

    Projection via pseudoinverse equals OLS with intercept. It also permits
    rank-deficient baselines, as statsmodels' existing notebook functions do.
    """
    ys = np.atleast_2d(np.asarray(y,float))
    x = np.asarray(score,float)
    base = np.column_stack([np.ones(len(x)),np.asarray(baseline,float)])
    full = np.column_stack([base,x])
    out = {k:np.full(len(ys),np.nan) for k in ['r','R2_baseline','R2_full','delta_R2','beta_U_AW']}
    # Human designs normally complete; mask separately when a sparse resample
    # contains an unobserved stimulus, matching original finite-case regression.
    for maskkey in set(tuple(np.isfinite(row)) for row in ys):
        mask = np.array(maskkey) & np.isfinite(x) & np.all(np.isfinite(base),axis=1)
        idx = np.array([tuple(np.isfinite(row))==maskkey for row in ys])
        if mask.sum()<len(BASELINE)+3:
            continue
        yy = ys[idx][:,mask]
        bb,ff,xx = base[mask],full[mask],x[mask]
        centered = yy-yy.mean(axis=1,keepdims=True)
        sst = (centered**2).sum(1)
        coeff_b = yy @ np.linalg.pinv(bb).T
        coeff_f = yy @ np.linalg.pinv(ff).T
        sse_b = ((yy-coeff_b@bb.T)**2).sum(1)
        sse_f = ((yy-coeff_f@ff.T)**2).sum(1)
        with np.errstate(invalid='ignore',divide='ignore'):
            rb,rf = 1-sse_b/sst,1-sse_f/sst
            xc = xx-xx.mean()
            rr = (centered@xc)/np.sqrt(sst*(xc@xc))
        for key,value in [('r',rr),('R2_baseline',rb),('R2_full',rf),('delta_R2',rf-rb),('beta_U_AW',coeff_f[:,-1])]:
            out[key][idx] = value
    return out


def interval(values):
    a = np.asarray(values,float)
    a = a[np.isfinite(a)]
    if not len(a):
        return {'mean':None,'ci_lo':None,'ci_hi':None,'n_boot_valid':0}
    return dict(mean=float(a.mean()),ci_lo=float(np.percentile(a,2.5)),
                ci_hi=float(np.percentile(a,97.5)),n_boot_valid=len(a))


def paired_tail(values):
    """Historical poster's add-one smoothed two-sided bootstrap tail."""
    v = np.asarray(values,float)
    v = v[np.isfinite(v)]
    if not len(v):
        return dict(bootstrap_fraction_difference_le_zero=None,
                    poster_smoothed_two_sided_tail=None,probability_difference_gt_zero=None)
    n_le,n_ge = int((v<=0).sum()),int((v>=0).sum())
    return dict(bootstrap_fraction_difference_le_zero=float(n_le/len(v)),
                poster_smoothed_two_sided_tail=min(1.,2*(min(n_le,n_ge)+1)/(len(v)+1)),
                probability_difference_gt_zero=float((v>0).mean()))


def make_panels(map_scores, readiness, policy):
    """Require complete simulation coverage per map, never merely finite scores."""
    ms=map_scores.loc[map_scores.policy.eq(policy)].copy()
    ms['is_complete']=ms.coverage_complete.astype(str).str.lower().eq('true') & np.isfinite(ms.score)
    full_ready=readiness['tables'][f'model_scores_{policy}.csv']['ready_models']
    full_models=[m for m in NEW_MODELS+REFERENCES if m in full_ready]
    complete_sets={m:set(ms.loc[ms.model.eq(m)&ms.is_complete,'map']) for m in NEW_MODELS}
    common=set.intersection(*(complete_sets[m] for m in NEW_MODELS))
    return [('full_ready_39',full_models,None,False),
            ('common_complete_all8_provisional',NEW_MODELS+REFERENCES,common,True)]


def audit_experiment(exp, paths):
    long=exp.long_df
    p,s,j=exp.participant_col,exp.stimulus_col,exp.judgment_col
    gm=long.groupby(s)[j].mean()
    agg=exp.agg_df.set_index('stimulus')[exp.dv_col]
    common=gm.index.intersection(agg.index)
    audit=dict(name=exp.name,rows=len(long),participants=int(long[p].nunique()),
               stimuli=int(long[s].nunique()),participant_column=p,
               repeated_participant_stimulus_rows=int(long.duplicated([p,s]).sum()),
               aggregate_vs_trial_mean_max_abs=float((gm.loc[common]-agg.loc[common]).abs().max()),
               input_files=[{'path':str(pth),'sha256':sha256(pth)} for pth in paths])
    if 'country' in long:
        audit['countries']=int(long.country.nunique())
    return audit


def run(args):
    repo,snapshot,out=map(Path,[args.repo,args.snapshot,args.out])
    if out.exists() and any(out.iterdir()):
        raise ValueError('Output directory must be new or empty')
    out.mkdir(parents=True,exist_ok=True)
    sys.path.insert(0,str(repo/'analysis'))
    from new_comparison_utils import load_joe
    from logan_individual import load_logan_individual
    lookup=repo/'data/scenarios/scenario_lookup.csv'
    xpdir=repo/'data/experimental'
    experiments={}
    audits={}
    for label in ['univ','moral']:
        experiments[f'joe_{label}']=load_joe(f'joe_{label}_agg.csv',f'joe_{label}_long.csv',label,
                                                    experimental_dir=xpdir,lookup_csv=lookup)
        audits[f'joe_{label}']=audit_experiment(experiments[f'joe_{label}'],
                                              [xpdir/f'joe_{label}_agg.csv',xpdir/f'joe_{label}_long.csv'])
    if not args.skip_legacy_logan:
        legacy,_=load_logan_individual(experimental_dir=xpdir,lookup_csv=lookup)
        experiments['logan_moral_legacy_merged_ids']=legacy
        audits['logan_moral_legacy_merged_ids']=audit_experiment(legacy,[xpdir/'cross-cultrual-ind-trials.csv'])
        audits['logan_moral_legacy_merged_ids']['warning']='Historical sensitivity only. Known within-country ID collisions merge independent sessions; repeated trials and controls retained by old loader. Do not treat CIs as corrected Logan inference.'
    readiness=json.loads((snapshot/'fit_readiness.json').read_text())
    if not readiness.get('source_verified'):
        raise ValueError('Corrected source receipt not verified')
    map_scores=pd.read_csv(snapshot/'map_scores.csv')
    outcomes=pd.read_csv(repo/'data/scenarios/outcome_metrics.csv')
    # Actual canonical stimulus flag; avoid independently invented D-optimal list.
    lu=pd.read_csv(lookup)
    dopt=set(lu.loc[lu.in_d_optimal.astype(str).str.lower().isin(['true','1','yes']),'preferred_label'])
    summaries,contrasts,panels,draws=[],[],[],{}
    for policy in POLICIES:
        scorepath=snapshot/f'model_scores_{policy}.csv'
        if sha256(scorepath)!=readiness['tables'][scorepath.name]['sha256']:
            raise ValueError(f'Score table hash mismatch: {scorepath}')
        scores=pd.read_csv(scorepath)
        for panel,models,maps,provisional in make_panels(map_scores,readiness,policy):
            for subset in ['all','dopt']:
                frame=scores.merge(outcomes[['stimulus']+BASELINE],on='stimulus',validate='one_to_one')
                if maps is not None:
                    frame=frame.loc[frame['map'].isin(maps)]
                if subset=='dopt':
                    frame=frame.loc[frame.stimulus.isin(dopt)]
                models=[m for m in models if m in frame]
                # Same finite panel for every model and every contrast.
                frame=frame.dropna(subset=models+BASELINE)
                if len(frame)<6:
                    continue
                panel_id=f'{policy}__{panel}__{subset}'
                panels.append(dict(panel_id=panel_id,policy=policy,panel=panel,subset=subset,
                                   provisional=provisional,models=models,n_stimuli=len(frame),
                                   n_maps=int(frame['map'].nunique()),maps=sorted(frame['map'].unique()),
                                   stimuli=frame.stimulus.tolist()))
                for experiment,exp in experiments.items():
                    ep=frame.merge(exp.agg_df[['stimulus',exp.dv_col]],on='stimulus',validate='one_to_one').dropna(subset=[exp.dv_col])
                    stimuli=ep.stimulus.tolist()
                    if len(ep)<6:
                        continue
                    boot,npart=participant_means(exp.long_df,stimuli,exp.participant_col,
                                                exp.judgment_col,exp.stimulus_col,args.n_boot,args.seed)
                    yy=ep[exp.dv_col].to_numpy(float)
                    base=ep[BASELINE].to_numpy(float)
                    permodel={}
                    for model in models:
                        point=metrics_many(yy,ep[model],base)
                        b=metrics_many(boot,ep[model],base)
                        permodel[model]=(point,b)
                        for metric in ['r','R2_baseline','R2_full','delta_R2','beta_U_AW']:
                            row=dict(panel_id=panel_id,policy=policy,panel=panel,subset=subset,
                                     provisional=provisional,experiment=experiment,model=model,
                                     metric=metric,estimate=float(point[metric][0]),n_stimuli=len(ep),
                                     n_maps=int(ep['map'].nunique()),n_participants=npart,
                                     n_boot=args.n_boot,seed=args.seed,**interval(b[metric]))
                            summaries.append(row)
                            draws[f'{panel_id}__{experiment}__{model}__{metric}']=b[metric]
                    for a,bmodel in CONTRASTS:
                        if a not in permodel or bmodel not in permodel:
                            continue
                        pa,ba=permodel[a];pb,bb=permodel[bmodel]
                        for metric in ['r','delta_R2']:
                            diff=ba[metric]-bb[metric]
                            valid=diff[np.isfinite(diff)]
                            contrasts.append(dict(panel_id=panel_id,policy=policy,panel=panel,subset=subset,
                                provisional=provisional,experiment=experiment,model_a=a,model_b=bmodel,
                                metric=metric,estimate=float(pa[metric][0]-pb[metric][0]),
                                **interval(diff),**paired_tail(diff),
                                n_stimuli=len(ep),n_maps=int(ep['map'].nunique()),n_participants=npart))
                    print(f'{panel_id} {experiment}: {len(ep)} stimuli, {npart} participants, {len(models)} models',flush=True)
    pd.DataFrame(summaries).to_csv(out/'bootstrap_summary.csv',index=False)
    pd.DataFrame(contrasts).to_csv(out/'paired_contrasts.csv',index=False)
    np.savez_compressed(out/'paired_bootstrap_draws.npz',**draws)
    (out/'panels.json').write_text(json.dumps(panels,indent=2))
    manifest=dict(created_utc=datetime.now(timezone.utc).isoformat(),snapshot=str(snapshot),
        source_commit=readiness['source_commit'],source_verified=True,
        n_boot=args.n_boot,seed=args.seed,experiments=audits,
        methods=dict(estimand='Pearson correlation and in-sample incremental OLS R2 for fixed simulated model scores',
                     baseline_predictors=BASELINE,intercept=True,
                     participant_resampling='Whole participants with replacement, RandomState(42), paired draws across models within identical panel',
                     intervals='Percentile 2.5th/97.5th, conditional on fixed scenarios and simulation-score estimates; no simulation-seed uncertainty or out-of-sample model ranking',
                     weighting='Stimuli equally weighted; variants sharing a map remain separate stimulus conditions, reproducing existing analysis',
                     contrast_tail='Directional fraction and add-one smoothed two-sided tail reproduce existing bootstrap/poster conventions; these are bootstrap tail summaries, not conventional null-hypothesis p-values. No multiplicity correction.',
                     optimization='Pseudoinverse projections mathematically equal statsmodels OLS; sum/count participant draws equal original bootstrap_significance._resample_means, preserving repeated trials',
                     legacy_logan='Legacy loader merges within-country IDs; separately labeled sensitivity, not corrected Logan inference.'),
        input_files=[{'path':str(p),'sha256':sha256(p)} for p in [Path(__file__).resolve(),repo/'analysis/new_comparison_utils.py',repo/'analysis/bootstrap_significance.py',repo/'analysis/fast_bootstrap.py',repo/'analysis/logan_individual.py',lookup,repo/'data/scenarios/outcome_metrics.csv',snapshot/'map_scores.csv',snapshot/'fit_readiness.json',snapshot/'model_scores_complete_case.csv',snapshot/'model_scores_horizon_capped.csv']],
        scope='Full ready 28-map/39-stimulus comparison, plus common complete map panel across all8 corrected models; all and D-optimal subsets',
        simulation_changes=False,legacy_analysis_changes=False)
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2))
    print(f'Wrote {len(summaries)} summaries and {len(contrasts)} paired contrasts to {out}',flush=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repo',required=True)
    p.add_argument('--snapshot',required=True)
    p.add_argument('--out',required=True)
    p.add_argument('--n-boot',type=int,default=2000)
    p.add_argument('--seed',type=int,default=42)
    p.add_argument('--skip-legacy-logan',action='store_true')
    args=p.parse_args()
    if args.n_boot<2:
        p.error('--n-boot must be at least 2')
    run(args)

if __name__=='__main__':
    main()
