#!/usr/bin/env python3
"""Aggregate paired contrasts from existing completed fits; never export person rows."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np


WARM = ['L0_T02', 'H1_b1_nearest_T02', 'H1_b7_T02', 'H2_b7_T02', 'H7_b7_T02']


def read(path):
    return json.loads(path.read_text())


def write_csv(path, rows):
    with path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def load_model(queue, model, receipts):
    by_person = {}
    summaries = []
    for fold in range(5):
        folder = queue / 'fits' / f'{model}__all__fold{fold}'
        paths = [folder / name for name in (
            'status.json', 'fit_provenance.json', 'fold_summary.json',
            'private/heldout_participant_scores.json')]
        for path in paths:
            receipts[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
        assert read(paths[0])['phase'] == 'COMPLETE', folder
        provenance, summary = read(paths[1]), read(paths[2])
        assert provenance['job']['fold'] == fold
        assert provenance['n_chains'] == 2 and provenance['num_samples'] == 500
        assert provenance['predictors'][0] == 'univ_agg_welfare'
        summaries.append(summary)
        scores = read(paths[3])
        for row in scores:
            uid = row['participant_hash']
            assert uid not in by_person, 'Participant repeated across held-out folds'
            assert np.isfinite(row['log_predictive_density'])
            assert len(row['integration_block_lpd']) == 2
            by_person[uid] = dict(row, fold=fold)
    assert len(by_person) == 1932
    assert sum(row['n_trials'] for row in by_person.values()) == 25116
    return by_person, summaries


def compare(model, reference, loaded, bootstrap=2000):
    left, ls = loaded[model]
    right, rs = loaded[reference]
    assert set(left) == set(right), 'Unequal participants'
    ids = sorted(left)
    for uid in ids:
        a, b = left[uid], right[uid]
        assert (a['country'], a['n_trials'], a['fold']) == (b['country'], b['n_trials'], b['fold'])
    delta = np.array([left[uid]['log_predictive_density'] - right[uid]['log_predictive_density'] for uid in ids])
    blocks = np.array([np.subtract(left[uid]['integration_block_lpd'], right[uid]['integration_block_lpd']) for uid in ids])
    country = np.array([left[uid]['country'] for uid in ids])
    fold = np.array([left[uid]['fold'] for uid in ids])
    se = float(np.sqrt(len(delta) * delta.var(ddof=1)))
    rng = np.random.default_rng(42)
    boot = np.zeros(bootstrap)
    country_rows = []
    strata_variance = 0.0
    for c in sorted(set(country)):
        values = delta[country == c]
        strata_variance += len(values) * values.var(ddof=1)
        for start in range(0, bootstrap, 200):
            stop = min(start + 200, bootstrap)
            boot[start:stop] += rng.choice(values, (stop - start, len(values))).sum(1)
        country_rows.append(dict(model=model, reference=reference, country=c,
                                 n_participants=len(values), delta=float(values.sum())))
    fold_rows = [dict(model=model, reference=reference, fold=f,
                      n_participants=int((fold == f).sum()), delta=float(delta[fold == f].sum())) for f in range(5)]
    flags = sorted({flag for s in ls + rs for flag in s['sampler']['quality_flags']})
    block_totals = blocks.sum(0)
    gap = float(np.ptp(block_totals))
    integration_ok = gap <= max(1.0, .2 * se)
    return dict(model=model, reference=reference, n_participants=len(delta), n_trials=25116,
                delta=float(delta.sum()), paired_participant_se=se,
                country_stratified_se=float(np.sqrt(strata_variance)),
                bootstrap_q025=float(np.quantile(boot, .025)), bootstrap_q975=float(np.quantile(boot, .975)),
                delta_per_trial=float(delta.sum()/25116),
                integration_block0_delta=float(block_totals[0]), integration_block1_delta=float(block_totals[1]),
                integration_block_gap=gap, integration_passed=integration_ok,
                sampler_quality_flags=';'.join(flags), diagnostics_passed=not flags and integration_ok,
                warning='Exploratory short fits. Participant intervals exclude posterior MCMC and simulation-run uncertainty.'), fold_rows, country_rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--output', type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument('--plot', action='store_true')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    warm_queue = args.work/'full_update_20261105/ordinal_warm_cap1000_all'
    cold_queue = args.work/'logan_comparison_20261103/primary_horizon1000_all_v2'
    receipts, loaded = {}, {}
    for model in WARM:
        loaded[model] = load_model(warm_queue, model, receipts)
        cold = model.removesuffix('_T02')
        loaded[cold] = load_model(cold_queue, cold, receipts)
    pairs = [(m, 'H1_b7_T02') for m in WARM if m != 'H1_b7_T02']
    pairs += [('H7_b7_T02', 'H2_b7_T02')]
    pairs += [(m, m.removesuffix('_T02')) for m in WARM]
    rows, folds, countries = [], [], []
    for model, reference in pairs:
        row, fold_rows, country_rows = compare(model, reference, loaded)
        rows.append(row); folds.extend(fold_rows); countries.extend(country_rows)
    write_csv(args.output/'paired_contrasts.csv', rows)
    write_csv(args.output/'fold_contrasts.csv', folds)
    write_csv(args.output/'country_contrasts.csv', countries)
    manifest = dict(target='Joint five-fold new-participant prediction within observed countries and stimuli',
                    reference='H1_b7_T02 = warm full-budget L1 at T=.2',
                    bootstrap='2000 country-stratified paired participant draws; seed 42',
                    completeness='1932 unique participants and 25116 trials; matching country, trial count and fold required',
                    uncertainty='Participant resampling only; excludes MCMC, new-person integration, simulation-run and map uncertainty',
                    diagnostic_interpretation='Integration block gap is conditional on the same posterior draws; it does not establish sampler convergence',
                    source_sha256=receipts)
    (args.output/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
    if args.plot:
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        selected = rows[:4]
        names = ['Warm L0', 'Warm L1 nearest-1', 'Warm L2', 'Warm L7']
        values = np.array([r['delta'] for r in selected])
        fig, ax = plt.subplots(figsize=(9, 4.8))
        ax.errorbar(values, range(4), xerr=[values-[r['bootstrap_q025'] for r in selected],
                    [r['bootstrap_q975'] for r in selected]-values], fmt='o', color='#225f92', capsize=4)
        ax.axvline(0, color='0.5', lw=1)
        ax.set_yticks(range(4), names); ax.invert_yaxis()
        ax.set_xlabel('Joint held-out log predictive density relative to warm L1')
        ax.set_title('Exploratory warm Logan comparison (T = .2)\nFive frozen participant folds; fixed horizon 1000')
        ax.spines[['top', 'right']].set_visible(False)
        fig.text(.5, .025, 'Provisional: convergence warnings in all models. 95% participant bootstrap intervals exclude MCMC and run uncertainty.',
                 ha='center', fontsize=9, color='#a32727', wrap=True)
        fig.tight_layout(rect=(0, .06, 1, 1))
        for extension in ['png', 'pdf', 'svg']:
            fig.savefig(args.output/f'warm_logan_provisional.{extension}', dpi=180)
        plt.close(fig)
    for r in rows:
        print(f"{r['model']} - {r['reference']}: {r['delta']:+.3f}, paired SE {r['paired_participant_se']:.3f}, "
              f"bootstrap [{r['bootstrap_q025']:.3f}, {r['bootstrap_q975']:.3f}], integration gap {r['integration_block_gap']:.3f}")


if __name__ == '__main__':
    main()
