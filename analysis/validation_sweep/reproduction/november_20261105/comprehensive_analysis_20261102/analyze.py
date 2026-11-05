#!/usr/bin/env python3
"""Matched, failure-explicit campaign analysis. Never alters simulations.

Uses the immutable campaign export, canonical scenario mapping, and audited
human data. Human and run resamples are independent; canonical seed blocks
are paired within map across current conditions. Historical datasets are
resampled independently, with aliases of the same runs sharing resamples.
"""
from __future__ import annotations
import argparse
import hashlib
import importlib.util
import itertools
import json
from datetime import datetime, timezone
from pathlib import Path
import sys
import numpy as np
import pandas as pd

BASE = ['aggregate_welfare', 'ordinal_harm_blind', 'inequality']
AGENTS = [f'agent_{i}' for i in range(1, 9)]
POLICIES = ['horizon1000', 'horizon500', 'map_scaled4', 'median_horizon1000', 'complete_case']
REFS = ['old_L0_n50', 'old_L1h_n50', 'old_L2h_n50',
        'legacy_fullinfo_original', 'joe', 'ghost_new_L0', 'ghost_new_L1h', 'ghost_new_L2h']
FOCAL = ['L0','H1_b7','H1_b1_nearest','H1_b1_queue','H2_b7','H7_b7','R1_b7','R2_b7']

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def flag(s):
    return s.astype(str).str.lower().isin(['true', '1', 'yes'])

def save(p, rows, columns=None):
    pd.DataFrame(rows, columns=columns).to_csv(p, index=False)

def stable_seed(*keys):
    return int(hashlib.sha256('|'.join(map(str, keys)).encode()).hexdigest()[:8], 16)

def metrics(y, x, base):
    """OLS with intercept; accepts varying predictors in each bootstrap draw."""
    y, x = np.atleast_2d(y).astype(float), np.atleast_2d(x).astype(float)
    y, x = np.broadcast_arrays(y, x)
    b = np.column_stack([np.ones(y.shape[1]), np.asarray(base, float)])
    projection = b @ np.linalg.pinv(b)
    yr, xr = y-y@projection, x-x@projection
    yc, xc = y-y.mean(1, keepdims=True), x-x.mean(1, keepdims=True)
    sst, sxx = np.sum(yc**2, 1), np.sum(xr**2, 1)
    cross = np.sum(xr*yr, 1)
    with np.errstate(invalid='ignore', divide='ignore'):
        r = np.sum(yc*xc, 1)/np.sqrt(sst*np.sum(xc**2, 1))
        rb = 1-np.sum(yr**2, 1)/sst
        dr = cross**2/(sxx*sst)
        beta = cross/sxx
    degenerate = sxx <= 1e-20 * np.maximum(1., np.sum(x**2, 1))
    dr[degenerate & np.isfinite(sst) & (sst > 0)] = 0.
    beta[degenerate] = np.nan
    return dict(r=r, R2_baseline=rb, R2_full=rb+dr, delta_R2=dr, beta_U_AW=beta)

def interval(v):
    v = np.asarray(v); v = v[np.isfinite(v)]
    return dict(ci_lo=float(np.quantile(v, .025)) if len(v) else None,
                ci_hi=float(np.quantile(v, .975)) if len(v) else None,
                n_boot_valid=int(len(v)))

def welfare(times, line, horizon):
    """Cap successes as well as unfinished agents consistently."""
    t = np.where(times == -1, horizon, np.minimum(times, horizon))
    return (np.sum(line)-np.sum(t, axis=-1))/np.max(line)

def run_values(times, line, policy):
    horizon = {'horizon1000':1000, 'horizon500':500,
               'map_scaled4':min(1000, 4*max(line)),
               'median_horizon1000':1000, 'complete_case':1000}[policy]
    scores = welfare(times, line, horizon)
    if policy == 'complete_case':
        scores = np.where(np.all(times > 0, axis=1), scores, np.nan)
    return scores

def aggregate(v, policy, axis=None):
    if policy == 'median_horizon1000':
        return np.median(v, axis=axis)
    if policy == 'complete_case':
        count = np.isfinite(v).sum(axis=axis)
        total = np.nansum(v, axis=axis)
        with np.errstate(invalid='ignore', divide='ignore'):
            return np.where(count > 0, total/count, np.nan)
    return np.mean(v, axis=axis)

class Scores:
    def __init__(self, outcomes, lines, n_boot, seed):
        self.raw = {(m, mp):g.sort_values('run') for (m, mp), g in outcomes.groupby(['model', 'map'])}
        self.lines, self.n_boot, self.seed = lines, n_boot, seed
        self.cache = {}
    def estimate(self, model, maps, policy, bootstrap=True):
        result = []
        for mp in maps:
            key = model, mp, policy
            if key not in self.cache:
                g = self.raw[model, mp]
                values = run_values(g[AGENTS].to_numpy(int), self.lines[mp], policy)
                point = aggregate(values, policy)
                # Same observed seed/run sequence => same paired run blocks.
                seed_keys = list(zip(g.run.astype(int), g.seed.fillna(-1).astype(int)))
                namespace = 'campaign' if not model.startswith(('old_', 'ghost_', 'legacy_')) else model
                identity = namespace, mp, tuple(seed_keys)
                rng = np.random.default_rng(stable_seed(self.seed, *identity))
                indices = rng.integers(len(values), size=(self.n_boot, len(values)))
                draws = aggregate(values[indices], policy, axis=1)
                self.cache[key] = point, draws
            point, draws = self.cache[key]
            result.append(draws if bootstrap else point)
        return np.column_stack(result) if bootstrap else np.array(result)

def experiments(repo, lookup, session_path, countries):
    result = []; used = [session_path]
    mapping = dict(zip(lookup['cogsci 23'], lookup.preferred_label))
    for kind in ['univ', 'moral']:
        p = repo/f'data/experimental/joe_{kind}_long.csv'
        agg_path = repo/f'data/experimental/joe_{kind}_agg.csv'
        df = pd.read_csv(p); agg = pd.read_csv(agg_path)
        df['stimulus'] = df.context.map(mapping)
        agg['stimulus'] = agg.context.map(mapping)
        if df.stimulus.isna().any() or agg.stimulus.isna().any():
            raise ValueError('Unmapped Joe contexts')
        means = df.groupby('stimulus').answer.mean().reindex(agg.stimulus)
        if not np.allclose(means, agg['mean'], atol=1e-10):
            raise ValueError('Joe long/aggregate outcomes disagree')
        result.append(dict(name='joe_'+kind, country='', data=df,
                           participant='subject.code'))
        used += [p, agg_path]
    trials = pd.read_csv(session_path)
    if (set(trials.trial_type) != {'main'} or flag(trials.is_repeat_trial).any()
            or flag(trials.excluded).any()
            or trials.duplicated(['participant_uid', 'stimulus']).any()
            or not trials.groupby('participant_uid').size().eq(13).all()):
        raise ValueError('Audited main nonrepeat session input requirements failed')
    result.append(dict(name='logan_moral', country='pooled', data=trials, participant='participant_uid'))
    if countries:
        for country, g in trials.groupby('country'):
            result.append(dict(name='logan_moral', country=country, data=g, participant='participant_uid'))
    return result, used

def human_draws(exp, stimuli, n_boot, seed):
    d = exp['data'].loc[exp['data'].stimulus.isin(stimuli)].dropna(subset=['answer', exp['participant']])
    ids = d[exp['participant']].unique()
    g = d.groupby([exp['participant'], 'stimulus']).answer.agg(['sum', 'count'])
    sums = g['sum'].unstack().reindex(index=ids, columns=stimuli).fillna(0).to_numpy(float)
    counts = g['count'].unstack().reindex(index=ids, columns=stimuli).fillna(0).to_numpy(float)
    if len(ids)<2 or np.any(counts.sum(0)==0):
        raise ValueError('Human panel lacks observations')
    rng = np.random.default_rng(stable_seed(seed, 'humans', exp['name'], exp['country'], *stimuli))
    boot = np.full((n_boot, len(stimuli)), np.nan)
    for b in range(n_boot):
        sample = rng.integers(len(ids), size=len(ids))
        den = counts[sample].sum(0)
        np.divide(sums[sample].sum(0), den, out=boot[b], where=den>0)
    return sums.sum(0)/counts.sum(0), boot, len(ids)

def panels(coverage, catalogue):
    complete = {m:set(g.loc[flag(g.complete_map), 'map']) for m,g in coverage.groupby('condition')}
    ready = [m for m,s in complete.items() if len(s)==28]
    specs = []
    if ready: specs.append(('full_28maps', ready, set.intersection(*(complete[m] for m in ready))))
    core = ['L0']+[f'H{n}_b7' for n in range(1, 8)]+['R_b0','R1_b7','R2_b7']
    families = [('reasoning_levels', core)]
    for level in range(1,8):
        families.append((f'H{level}_budget_curve', ['L0', f'H{level}_b7']+
                         [f'H{level}_b{b}_{s}' for b in range(1,7) for s in ['nearest','queue']]))
    for name, requested in families:
        members = [m for m in requested if complete.get(m)]
        if len(members)<2: continue
        maps = set.intersection(*(complete[m] for m in members))
        if len(maps)>=4: specs.append((name, members, maps))
    # Pairwise panels let slow/incomplete conditions be assessed without silently
    # changing the sample in a plot claiming one common budget curve.
    for m in catalogue.id:
        for ref in ['L0', 'H1_b7']:
            if m==ref or not complete.get(m) or not complete.get(ref): continue
            maps=complete[m]&complete[ref]
            if len(maps)>=4 and not (len(complete[m])==28 and len(complete[ref])==28):
                specs.append((f'pair_{m}_vs_{ref}', [m,ref], maps))
    return specs

def main(args):
    if args.out.exists() and any(args.out.iterdir()): raise ValueError('Output must be empty/new')
    args.out.mkdir(parents=True, exist_ok=True)
    snapshot = args.snapshot
    receipt = json.loads((snapshot/'manifest.json').read_text())
    if receipt['source_bundle_id'] != 'b6c464e189ad87fc5a3245882607358bca397f34e66a8c757ff0bd2f7cb68fe6':
        raise ValueError('Unexpected campaign source')
    for path, digest in receipt['inputs_sha256'].items():
        if sha(path)!=digest: raise ValueError('Frozen snapshot input changed: '+path)
    coverage, current = pd.read_csv(snapshot/'coverage.csv'), pd.read_csv(snapshot/'run_outcomes.csv')
    catalogue = pd.read_csv(snapshot/'condition_catalogue.csv')
    used = [Path(__file__), snapshot/'manifest.json', snapshot/'coverage.csv', snapshot/'run_outcomes.csv',
            snapshot/'condition_catalogue.csv', args.repo/'data/scenarios/completion_times.csv',
            args.repo/'data/scenarios/scenario_lookup.csv', args.repo/'data/scenarios/outcome_metrics.csv']
    current = current.rename(columns={'condition_id':'model'})
    if 'model' not in current: raise ValueError('Campaign condition_id missing')
    current['dataset_origin']='campaign_park'
    if current.duplicated(['model','map','run']).any(): raise ValueError('Duplicate current run')
    lu = pd.read_csv(args.repo/'data/scenarios/scenario_lookup.csv')
    base = pd.read_csv(args.repo/'data/scenarios/outcome_metrics.csv')
    baseline = pd.read_csv(args.repo/'data/scenarios/completion_times.csv')
    lines = {r['map']:np.array([r[a] for a in AGENTS],int) for r in baseline.to_dict('records') if r['condition']=='line'}
    history = pd.read_csv(args.historical/'run_outcomes.csv')
    historical_readiness=json.loads((args.historical/'fit_readiness.json').read_text())
    for policy in ['complete_case','horizon_capped']:
        p=args.historical/f'model_scores_{policy}.csv'
        if sha(p)!=historical_readiness['tables'][p.name]['sha256']:
            raise ValueError('Historical score provenance failed')
        used.append(p)
    used += [args.historical/'run_outcomes.csv', args.historical/'fit_readiness.json']
    history['model'] = history.model.replace({'new_L0':'ghost_new_L0','new_L1h':'ghost_new_L1h','new_L2h':'ghost_new_L2h'})
    history = history.loc[history.model.isin(REFS)].copy(); history['dataset_origin']='historical_ghost'
    outcomes = pd.concat([current,history],ignore_index=True)
    scorer = Scores(outcomes, lines, args.n_boot, args.seed)
    historical_scores = pd.read_csv(args.historical/'model_scores_horizon_capped.csv').set_index('stimulus')
    exps, human_files = experiments(args.repo, lu, args.sessions, args.countries); used += human_files
    countrows=[]
    for model,g in current.groupby('model'):
        c=coverage.loc[coverage.condition.eq(model)]
        countrows.append(dict(model=model,valid_runs=len(g),complete_maps=int(flag(c.complete_map).sum()),
            unfinished_runs=int((g[AGENTS]==-1).any(axis=1).sum()),
            unfinished_agents=int((g[AGENTS]==-1).sum().sum()),
            runtime_median_seconds=float(g.run_elapsed_seconds.median()),
            runtime_mean_seconds=float(g.run_elapsed_seconds.mean()),
            caution='Available cells only: mixed map coverage; not a matched performance ranking'))
    save(args.out/'coverage_summary.csv',countrows)
    specs=panels(coverage,catalogue); panel_rows=[]; correlations=[]; summaries=[]; contrasts=[]; behavior=[]; leaveout=[]; failure_fits=[]
    human_cache={}
    for name, models, maps in specs:
        for subset in ['all','dopt','complement']:
            frame=lu.loc[lu['map'].isin(maps)].copy()
            if subset!='all': frame=frame.loc[flag(frame.in_d_optimal) == (subset=='dopt')]
            frame=frame.merge(base[['stimulus']+BASE],left_on='preferred_label',right_on='stimulus',validate='one_to_one')
            frame=frame.sort_values('stimulus').reset_index(drop=True)
            if len(frame)<7 or frame['map'].nunique()<4: continue
            # Historical references augment every scientific panel. Published Joe
            # is a fixed score reference; its unavailable simulation noise is explicit.
            selected=models+REFS
            panel_id=name+'__'+subset
            panel_rows.append(dict(panel_id=panel_id,models=selected,subset=subset,
                n_maps=int(frame['map'].nunique()),n_stimuli=len(frame),maps=sorted(frame['map'].unique()),
                stimuli=frame.stimulus.tolist(),full_design=frame['map'].nunique()==28))
            points={}; boots={}
            for policy in POLICIES:
                for model in selected:
                    if model=='joe':
                        point=historical_scores.loc[frame.stimulus,'joe'].to_numpy(float)
                        boot=np.broadcast_to(point,(args.n_boot,len(point)))
                    else:
                        point=scorer.estimate(model,frame['map'],policy,False)
                        boot=scorer.estimate(model,frame['map'],policy,True)
                    points[model]=point; boots[model]=boot
                finite=np.logical_and.reduce([np.isfinite(v) for v in points.values()])
                if not finite.all():
                    # Do not silently remove all-failed maps for complete case.
                    panel_rows.append(dict(panel_id=panel_id,policy=policy,status='undefined_complete_case_panel',
                        reason='At least one model has no successful run on an included map'))
                    continue
                for a,b in itertools.combinations(selected,2):
                    correlations.append(dict(panel_id=panel_id,policy=policy,model_a=a,model_b=b,
                        n_maps=int(frame['map'].nunique()),n_stimuli=len(frame),
                        r_stimulus=float(np.corrcoef(points[a],points[b])[0,1]),
                        r_unique_maps=float(np.corrcoef(
                            pd.Series(points[a],index=frame['map']).groupby(level=0).first(),
                            pd.Series(points[b],index=frame['map']).groupby(level=0).first())[0,1])))
                for model in models:
                    g=current.loc[current.model.eq(model)&current['map'].isin(frame['map'])]
                    behavior.append(dict(panel_id=panel_id,policy=policy,model=model,
                        n_maps=int(frame['map'].nunique()),n_runs=len(g),
                        score_mean=float(np.mean(points[model])),
                        unfinished_run_fraction=float((g[AGENTS]==-1).any(axis=1).mean()),
                        unfinished_agent_fraction=float((g[AGENTS]==-1).to_numpy().mean()),
                        runtime_mean_seconds=float(g.run_elapsed_seconds.mean()),
                        runtime_median_seconds=float(g.run_elapsed_seconds.median())))
                for exp in exps:
                    # Pairwise exploratory panels use pooled data only; country
                    # analyses run on the shared full/curve panels.
                    if name.startswith('pair_') and exp['country'] not in ('','pooled'): continue
                    is_country=exp['country'] not in ('','pooled')
                    if is_country and (policy!='horizon1000' or name not in ('full_28maps','H1_budget_curve')): continue
                    hk=(exp['name'],exp['country'],tuple(frame.stimulus))
                    if hk not in human_cache:
                        human_cache[hk]=human_draws(exp,frame.stimulus.tolist(),args.n_boot,args.seed)
                    y,yboot,nppl=human_cache[hk]
                    common=dict(panel_id=panel_id,policy=policy,subset=subset,
                        experiment=exp['name'],country=exp['country'],n_people=nppl,
                        n_maps=int(frame['map'].nunique()),n_stimuli=len(frame))
                    if policy=='horizon1000' and exp['country'] in ('','pooled'):
                        for model in models:
                            predictors=[]
                            for mp in frame['map']:
                                rr=scorer.raw[model,mp][AGENTS].to_numpy(int)
                                finish=rr[rr>0]
                                predictors.append([finish.mean()/max(lines[mp]) if len(finish) else np.nan,
                                                   np.mean(rr==-1)])
                            pp=np.array(predictors)
                            if not np.isfinite(pp).all():
                                failure_fits.append(dict(**common,model=model,status='undefined_no_finishers'))
                                continue
                            design=np.column_stack([np.ones(len(frame)),frame[BASE],pp])
                            identifiable=np.linalg.matrix_rank(design)==design.shape[1]
                            coeff=np.linalg.lstsq(design,y,rcond=None)[0]
                            r2=1-np.sum((y-design@coeff)**2)/np.sum((y-y.mean())**2)
                            failure_fits.append(dict(**common,model=model,status='exploratory',
                                R2_full=float(r2),coefficients_identifiable=bool(identifiable),
                                beta_time=float(coeff[-2]) if identifiable else None,
                                beta_failure=float(coeff[-1]) if identifiable else None,
                                caveat='In-sample descriptive association; no causal or cognitive-mechanism claim. Rank-deficient coefficients omitted.'))
                    results={}
                    expmodels=selected if not is_country else [m for m in selected if m in FOCAL+REFS]
                    for model in expmodels:
                        point=metrics(y,points[model],frame[BASE]); results[model]={}
                        for uncertainty,yy,xx in [('participant_only',yboot,points[model]),
                                                 ('simulation_only',y,boots[model]),
                                                 ('joint',yboot,boots[model])]:
                            result=metrics(yy,xx,frame[BASE]); results[model][uncertainty]=result
                            for metric in ['r','delta_R2','R2_full','beta_U_AW']:
                                summaries.append(dict(**common,model=model,metric=metric,uncertainty=uncertainty,
                                    estimate=float(point[metric][0]),**interval(result[metric]),
                                    fixed_score_reference=model=='joe'))
                        if policy=='horizon1000' and exp['country'] in ('','pooled'):
                            for mp in frame['map'].unique():
                                mask=frame['map'].ne(mp).to_numpy()
                                if mask.sum()<7: continue
                                v=metrics(y[mask],points[model][mask],frame.loc[mask,BASE])
                                leaveout.append(dict(**common,model=model,omitted_map=mp,
                                    r=float(v['r'][0]),delta_R2=float(v['delta_R2'][0])))
                    pairs=set()
                    for a in models:
                        if a not in results:continue
                        references=['L0','H1_b7']+(REFS if a in FOCAL else [])
                        for b in references:
                            if b in results and a!=b: pairs.add((a,b))
                    for a,b in sorted(pairs):
                        for u in ['participant_only','simulation_only','joint']:
                            for metric in ['r','delta_R2']:
                                draw=results[a][u][metric]-results[b][u][metric]
                                pta=metrics(y,points[a],frame[BASE])[metric][0]
                                ptb=metrics(y,points[b],frame[BASE])[metric][0]
                                good=draw[np.isfinite(draw)]
                                contrasts.append(dict(**common,model_a=a,model_b=b,metric=metric,uncertainty=u,
                                    estimate=float(pta-ptb),**interval(draw),
                                    bootstrap_fraction_le_zero=float(np.mean(good<=0)) if len(good) else None,
                                    caution='Exploratory contrast, no multiplicity adjustment'))
            print(panel_id, len(models),'campaign conditions;',frame['map'].nunique(),'maps;',len(frame),'stimuli',flush=True)
    for filename,rows in [('human_fits.csv',summaries),('paired_contrasts.csv',contrasts),
                          ('model_correlations.csv',correlations),('matched_behavior.csv',behavior),
                          ('leave_one_map_out.csv',leaveout),('failure_fraction_predictor.csv',failure_fits)]: save(args.out/filename,rows)
    (args.out/'panels.json').write_text(json.dumps(panel_rows,indent=2)+'\n')
    manifest=dict(created_utc=datetime.now(timezone.utc).isoformat(),source_bundle_id=receipt['source_bundle_id'],
        n_boot=args.n_boot,seed=args.seed,runs_per_map=receipt['target_runs_per_map'],
        inputs_sha256={str(p.resolve()):sha(p) for p in used},
        methods=dict(scoring='Primary capped1000; capped500, min(1000,4*line_max), median, conditional complete case sensitivities',
            inference='Joint independent human and simulation resamples. Whole human sessions and intact eight-agent runs within map. Current condition contrasts pair canonical run blocks; historical datasets independently resampled.',
            mapping='One simulation draw per map shared across its stimulus variants. No scenario bootstrap. Conditional on observed maps.',
            regression='OLS with intercept plus aggregate_welfare, ordinal_harm_blind, inequality. r and incremental R2; not Logan hierarchical ordinal inference.',
            fixed_reference='Published Joe score has no available run draws, so its simulation uncertainty is held fixed.',
            country_scope='All conditions on pooled human datasets. Country-specific primary capped1000 fits for prespecified focal models on full/shared H1 panels; other country sensitivities deferred.',
            history='Separate frozen n5/n50 ghost references, never relabelled as current parking or independent replications.',
            coverage=f"Only maps complete for the first {receipt['target_runs_per_map']} canonical runs. Common panels for curves; separately named pairwise panels can have different coverage. All human/bootstrap draws retain the fixed stimulus panel; missing draws are invalid, not silently shrunk.",
            multiplicity='All contrasts exploratory, unadjusted; use effect sizes/intervals and shared panels.',
            logan_data='1932 audited anonymous reconstructed sessions, main nonrepeat retained; prior exclusion reconstruction caveat remains.'),
        simulations_changed=False,ordinal_fits_performed=False)
    (args.out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print('Analysis complete:',args.out,flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['repo','snapshot','historical','sessions','out']: p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--n-boot',type=int,default=2000);p.add_argument('--seed',type=int,default=42)
    p.add_argument('--countries',action='store_true')
    a=p.parse_args()
    if a.n_boot<2: p.error('Need at least two bootstrap draws')
    main(a)
