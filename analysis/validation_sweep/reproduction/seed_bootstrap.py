#!/usr/bin/env python3
"""Monte Carlo score sensitivity from whole-run simulation resampling.

Human aggregate judgments and the set of scenarios stay fixed. Resampling is
independent by model and map, paired only across policies for each model/map.
No simulations or historical analyses are modified.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

MODELS = ['new_L0', 'new_L1h', 'new_L2h']
POLICIES = ['complete_case', 'horizon_capped']
BASELINE = ['aggregate_welfare', 'ordinal_harm_blind', 'inequality']


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run_scores(agent_times, line_times, horizons):
    """Score each intact 8-agent trajectory, never resample agents separately."""
    times = np.asarray(agent_times, float)
    line = np.asarray(line_times, float)
    horizons = np.asarray(horizons, float)
    unfinished = (times == -1).any(axis=1)
    cap = np.where(times == -1, horizons[:, None], times)
    score_cap = (line.sum() - cap.sum(axis=1)) / line.max()
    score_cc = np.where(unfinished, np.nan, score_cap)
    return {'complete_case': score_cc, 'horizon_capped': score_cap}


def resampled_mean(values, indices):
    """All-failed complete-case draws remain missing; never impute success."""
    selected = np.asarray(values, float)[indices]
    den = np.isfinite(selected).sum(axis=1)
    out = np.full(len(indices), np.nan)
    np.divide(np.nansum(selected, axis=1), den, out=out, where=den > 0)
    return out


def fixed_y_metrics(scores, outcome, baseline):
    """Pearson and incremental OLS R2, for rows of varying model scores.

    Every draw requires the identical finite stimulus panel. A missing map in
    any all-failed resample makes that draw unavailable, not a smaller panel.
    Frisch-Waugh-Lovell residualization equals OLS with intercept + baseline.
    """
    xs = np.atleast_2d(np.asarray(scores, float))
    y = np.asarray(outcome, float)
    b = np.column_stack([np.ones(len(y)), np.asarray(baseline, float)])
    result = {k: np.full(len(xs), np.nan) for k in ['r', 'delta_R2']}
    valid = np.all(np.isfinite(xs), axis=1)
    x = xs[valid]
    centered_y = y - y.mean()
    centered_x = x - x.mean(axis=1, keepdims=True)
    sst = centered_y @ centered_y
    residual_y = y - b @ (np.linalg.pinv(b) @ y)
    residual_x = x - (x @ np.linalg.pinv(b).T) @ b.T
    with np.errstate(invalid='ignore', divide='ignore'):
        result['r'][valid] = (centered_x @ centered_y) / np.sqrt((centered_x**2).sum(axis=1) * sst)
        result['delta_R2'][valid] = (residual_x @ residual_y)**2 / ((residual_x**2).sum(axis=1) * sst)
    return result


def summarize(values):
    v = np.asarray(values, float)
    v = v[np.isfinite(v)]
    return dict(n_valid=int(len(v)), mean=float(v.mean()) if len(v) else None,
                ci_lo=float(np.percentile(v, 2.5)) if len(v) else None,
                ci_hi=float(np.percentile(v, 97.5)) if len(v) else None)


def run(args):
    repo, snapshot, out = map(Path, [args.repo, args.snapshot, args.out])
    if out.exists() and any(out.iterdir()):
        raise ValueError('Use a new or empty output directory')
    out.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(repo / 'analysis'))
    from new_comparison_utils import load_joe
    readiness = json.loads((snapshot / 'fit_readiness.json').read_text())
    assert readiness['source_verified']
    runpath = snapshot / 'run_outcomes.csv'
    records = pd.read_csv(runpath)
    lookup = pd.read_csv(snapshot / 'stimulus_lookup.csv')
    maps = sorted(lookup['map'].unique())
    assert len(maps) == 28 and len(lookup) == 39
    linepath = repo / 'data/scenarios/completion_times.csv'
    line = pd.read_csv(linepath, encoding='utf-8-sig')
    line = line.loc[line.condition.eq('line')].set_index('map')
    outcomes = pd.read_csv(repo / 'data/scenarios/outcome_metrics.csv')
    agg = {}
    input_paths = [runpath, snapshot / 'fit_readiness.json', snapshot / 'map_scores.csv',
                   snapshot / 'stimulus_lookup.csv', linepath,
                   repo / 'data/scenarios/outcome_metrics.csv', Path(__file__).resolve()]
    for name in ['univ', 'moral']:
        xp = repo / 'data/experimental'
        exp = load_joe(f'joe_{name}_agg.csv', f'joe_{name}_long.csv', name,
                       experimental_dir=xp, lookup_csv=repo / 'data/scenarios/scenario_lookup.csv')
        agg[name] = (exp.agg_df, exp.dv_col)
        input_paths += [xp / f'joe_{name}_agg.csv', xp / f'joe_{name}_long.csv']
    seed_children = np.random.SeedSequence(args.seed).spawn(len(MODELS))
    score_draws, score_points, map_status = {}, {}, []
    for model, child in zip(MODELS, seed_children):
        rng = np.random.default_rng(child)
        score_draws[model] = {p: np.full((args.n_boot, len(maps)), np.nan) for p in POLICIES}
        score_points[model] = {p: np.full(len(maps), np.nan) for p in POLICIES}
        for j, map_name in enumerate(maps):
            rs = records.loc[records.model.eq(model) & records['map'].eq(map_name)].sort_values('run')
            assert len(rs) == 5 and rs.run.tolist() == [1, 2, 3, 4, 5]
            assert rs.seed.nunique() == 5
            agent_cols = [f'agent_{i}' for i in range(1, 9)]
            scored = run_scores(rs[agent_cols], line.loc[map_name, agent_cols], rs.time_max)
            indices = rng.integers(0, len(rs), size=(args.n_boot, len(rs)))
            for policy in POLICIES:
                # Independently reconstruct pipeline scores from all agent times.
                assert np.allclose(scored[policy], rs[f'score_{policy}'], equal_nan=True)
                score_draws[model][policy][:, j] = resampled_mean(scored[policy], indices)
                score_points[model][policy][j] = np.nanmean(scored[policy])
                map_status.append(dict(model=model, map=map_name, policy=policy,
                    n_runs=len(rs), n_unfinished_runs=int((rs.n_agents_unfinished > 0).sum()),
                    n_draws_all_unfinished=int(np.isnan(score_draws[model][policy][:, j]).sum()),
                    estimate=float(score_points[model][policy][j]),
                    **summarize(score_draws[model][policy][:, j])))
    mi = {m: i for i, m in enumerate(maps)}
    summary, contrasts, saved = [], [], {}
    for policy in POLICIES:
        scorepath = snapshot / f'model_scores_{policy}.csv'
        assert sha256(scorepath) == readiness['tables'][scorepath.name]['sha256']
        input_paths.append(scorepath)
        exported = pd.read_csv(scorepath)
        for subset in ['all', 'dopt']:
            frame = exported.merge(outcomes[['stimulus'] + BASELINE], on='stimulus', validate='one_to_one')
            if subset == 'dopt':
                frame = frame.loc[frame.in_d_optimal.astype(str).str.lower().isin(['true', '1', 'yes'])]
            for experiment, (aggframe, dvcol) in agg.items():
                ep = frame.merge(aggframe[['stimulus', dvcol]], on='stimulus', validate='one_to_one').dropna(subset=[dvcol])
                mapindices = [mi[m] for m in ep['map']]
                y, base = ep[dvcol].to_numpy(float), ep[BASELINE].to_numpy(float)
                metrics, points = {}, {}
                for model in MODELS:
                    xpoint = score_points[model][policy][mapindices]
                    assert np.allclose(xpoint, ep[model])
                    points[model] = fixed_y_metrics(xpoint, y, base)
                    metrics[model] = fixed_y_metrics(score_draws[model][policy][:, mapindices], y, base)
                    for metric in ['r', 'delta_R2']:
                        summary.append(dict(policy=policy, subset=subset, experiment=f'joe_{experiment}',
                            model=model, metric=metric, estimate=float(points[model][metric][0]),
                            n_stimuli=len(ep), n_maps=ep['map'].nunique(), n_boot=args.n_boot,
                            **summarize(metrics[model][metric])))
                        saved[f'{policy}__{subset}__joe_{experiment}__{model}__{metric}'] = metrics[model][metric]
                for a, b in [('new_L1h', 'new_L0'), ('new_L2h', 'new_L1h')]:
                    for metric in ['r', 'delta_R2']:
                        diff = metrics[a][metric] - metrics[b][metric]
                        valid = diff[np.isfinite(diff)]
                        contrasts.append(dict(policy=policy, subset=subset, experiment=f'joe_{experiment}',
                            model_a=a, model_b=b, metric=metric,
                            estimate=float(points[a][metric][0] - points[b][metric][0]),
                            n_stimuli=len(ep), n_maps=ep['map'].nunique(), n_boot=args.n_boot,
                            fraction_gt_zero=float((valid > 0).mean()), **summarize(diff)))
    pd.DataFrame(summary).to_csv(out / 'seed_bootstrap_summary.csv', index=False)
    pd.DataFrame(contrasts).to_csv(out / 'seed_contrasts.csv', index=False)
    pd.DataFrame(map_status).to_csv(out / 'map_seed_sensitivity.csv', index=False)
    np.savez_compressed(out / 'seed_bootstrap_draws.npz', **saved)
    manifest = dict(created_utc=datetime.now(timezone.utc).isoformat(), snapshot=str(snapshot),
        source_commit=readiness['source_commit'], source_verified=True, n_boot=args.n_boot, seed=args.seed,
        scope='Corrected L0, L1h, L2h: complete 28 maps x 5 runs, all39 / D-optimal20 stimuli',
        methods=dict(resampling='5 whole simulation runs with replacement independently within every model/map; intact 8-agent outcome vectors; same sampled indices across policies',
            model_pairing='Independent child RNG streams per model. Matching seed numbers do not imply shared future RNG draw sequences or common random-number coupling.',
            complete_case='Exclude unfinished sampled runs from map mean; all-failed map resamples remain missing and make entire fit draw unavailable on the fixed panel.',
            horizon_capped='Replace each unfinished -1 agent deposit with its recorded1000-round horizon, then score all sampled runs. Sensitivity, not actual completion time.',
            score='(sum(line agent times)-sum(model agent times))/max(line agent times), then average run welfare within map',
            judgments='Fixed human aggregate, equally weighted stimulus variants; no participant or scenario sampling',
            intervals='Percentile95% simulation-resampling sensitivity conditional on observed5runs/map; not guarantees about unseen tails and not Bayesian or generalization intervals',
            fitting='Pearson and incremental in-sample OLS R2; baseline intercept + aggregate_welfare + ordinal_harm_blind + inequality'),
        input_files=[dict(path=str(p), sha256=sha256(p)) for p in input_paths], simulation_changes=False)
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2))
    print(f'Wrote {len(summary)} summaries and {len(contrasts)} contrasts to {out}')


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repo', required=True)
    p.add_argument('--snapshot', required=True)
    p.add_argument('--out', required=True)
    p.add_argument('--n-boot', type=int, default=2000)
    p.add_argument('--seed', type=int, default=412)
    run(p.parse_args())
