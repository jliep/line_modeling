#!/usr/bin/env python3
"""Meeting analyses on identical, explicitly covered stimulus panels.

Participant bootstrap Pearson r and Joe-style incremental OLS R2 for every
available corrected model, historical references, and reconstructed sessions.
This is separate from Logan's hierarchical ordinal model and its running queue.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import itertools
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

REFERENCES = ['old_L0_n50', 'old_L1h_n50', 'old_L2h_n50',
              'old_L0_matched5', 'old_L1h_matched5', 'old_L2h_matched5',
              'legacy_fullinfo_original', 'joe']


def load_engine(path):
    spec = importlib.util.spec_from_file_location('all_model_bootstrap_engine', path)
    engine = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(engine)
    return engine


def flag(series):
    return series.astype(str).str.lower().isin(['true', '1', 'yes'])


def panel_specs(map_scores, readiness, policy, requested):
    """Never call a partial model full-ready or silently shrink its full panel."""
    table = readiness['tables'][f'model_scores_{policy}.csv']
    ready = set(table['ready_models'])
    available = set(map_scores.model.unique())
    full = [m for m in requested + REFERENCES if m in ready]
    specs = []
    if any(m in full for m in requested):
        specs.append(('full_ready_39', full, None, False))
    # An unavailable requested model cannot silently remove every map. Its
    # absence is recorded separately, and this panel names its actual members.
    present = [m for m in requested if m in available]
    if present:
        # A complete-case score can be undefined when every run failed. Use
        # the same finite maps under both policies so cap-vs-CC plots never
        # compare different stimulus panels.
        sets = []
        for comparison_policy in map_scores.policy.unique():
            ms = map_scores.loc[map_scores.policy.eq(comparison_policy)]
            sets += [set(ms.loc[ms.model.eq(m) & flag(ms.coverage_complete) &
                                np.isfinite(ms.score), 'map']) for m in present]
        common = set.intersection(*sets)
        if common and not (len(common) == 28 and all(m in ready for m in present)):
            refs = [m for m in REFERENCES if m in ready]
            specs.append(('common_complete_' + str(len(present)) + '_models',
                          present + refs, common, True))
    return specs


def split_subsets(frame, dopt):
    mask = frame.stimulus.isin(dopt)
    return {'all': frame.copy(), 'dopt': frame.loc[mask].copy(),
            'discarded': frame.loc[~mask].copy()}


def session_experiments(trials, countries):
    required = {'trial_type', 'is_repeat_trial', 'excluded', 'participant_uid',
                'stimulus', 'answer', 'country'}
    if not required.issubset(trials):
        raise ValueError('Session trial input lacks required columns')
    if set(trials.trial_type) != {'main'} or flag(trials.is_repeat_trial).any() or flag(trials.excluded).any():
        raise ValueError('Session input must contain retained main non-repeat trials only')
    if trials.duplicated(['participant_uid', 'stimulus']).any():
        raise ValueError('Duplicate session/stimulus rows')
    if not trials.groupby('participant_uid').size().eq(13).all():
        raise ValueError('Expected 13 main trials per reconstructed session')
    groups = [('pooled', trials)]
    if countries:
        groups += [(str(c), g.copy()) for c, g in trials.groupby('country')]
    result = []
    for country, data in groups:
        result.append(dict(name='crosscultural_reconstructed_sessions', country=country,
            long=data, agg=data.groupby('stimulus', as_index=False).answer.mean(),
            pcol='participant_uid', jcol='answer', scol='stimulus', dv='answer'))
    return result


def run(args):
    engine = load_engine(args.bootstrap_engine)
    if args.out.exists() and any(args.out.iterdir()):
        raise ValueError('Output must be new or empty')
    readiness_path = args.snapshot / 'fit_readiness.json'
    readiness = json.loads(readiness_path.read_text())
    if not readiness.get('source_verified'):
        raise ValueError('Source receipt is unverified')
    requested = args.models
    if len(requested) != len(set(requested)):
        raise ValueError('Duplicate requested model names')
    sys.path.insert(0, str(args.repo / 'analysis'))
    from new_comparison_utils import load_joe
    lookup_path = args.repo / 'data/scenarios/scenario_lookup.csv'
    outcome_path = args.repo / 'data/scenarios/outcome_metrics.csv'
    lookup, outcomes = pd.read_csv(lookup_path), pd.read_csv(outcome_path)
    dopt = set(lookup.loc[flag(lookup.in_d_optimal), 'preferred_label'])
    if len(lookup) != 39 or len(dopt) != 20:
        raise ValueError('Unexpected canonical stimulus design')
    experiments, files = [], [Path(__file__), args.bootstrap_engine,
        readiness_path, lookup_path, outcome_path, args.session_trials,
        args.snapshot / 'map_scores.csv', args.snapshot / 'completion_by_model.csv']
    xpdir = args.repo / 'data/experimental'
    for kind in ['univ', 'moral']:
        exp = load_joe(f'joe_{kind}_agg.csv', f'joe_{kind}_long.csv', kind,
                       experimental_dir=xpdir, lookup_csv=lookup_path)
        experiments.append(dict(name=f'joe_{kind}', country='', long=exp.long_df,
            agg=exp.agg_df, pcol=exp.participant_col, jcol=exp.judgment_col,
            scol=exp.stimulus_col, dv=exp.dv_col))
        files += [xpdir / f'joe_{kind}_agg.csv', xpdir / f'joe_{kind}_long.csv']
    trials = pd.read_csv(args.session_trials)
    experiments += session_experiments(trials, args.countries)
    map_scores = pd.read_csv(args.snapshot / 'map_scores.csv')
    coverage = pd.read_csv(args.snapshot / 'completion_by_model.csv')
    available = set(map_scores.model.unique())
    availability = []
    for model in requested:
        rows = coverage.loc[coverage.model.eq(model)]
        row = rows.iloc[0].to_dict() if len(rows) else {}
        availability.append(dict(model=model, present=model in available,
            full_ready_policies=[p for p in engine.POLICIES if model in readiness['tables'][f'model_scores_{p}.csv']['ready_models']],
            coverage=row, status='absent_no_simulation_data' if model not in available else
            ('full_ready' if row.get('coverage_complete') is True or str(row.get('coverage_complete')).lower() == 'true' else 'partial')))
    args.out.mkdir(parents=True, exist_ok=True)
    summaries, contrasts, panels, audits, draws = [], [], [], [], {}
    for policy in engine.POLICIES:
        scorepath = args.snapshot / f'model_scores_{policy}.csv'
        if engine.sha256(scorepath) != readiness['tables'][scorepath.name]['sha256']:
            raise ValueError('Score-table hash mismatch')
        files.append(scorepath)
        scores = pd.read_csv(scorepath)
        for panel_name, models, maps, provisional in panel_specs(map_scores, readiness, policy, requested):
            frame = scores.merge(outcomes[['stimulus'] + engine.BASELINE], on='stimulus', validate='one_to_one')
            if maps is not None:
                frame = frame.loc[frame['map'].isin(maps)]
            if frame[models + engine.BASELINE].isna().any().any():
                raise ValueError('Missing score within an explicitly complete panel')
            if not provisional and len(frame) != 39:
                raise ValueError('Full-ready panel must contain all 39 stimuli')
            for subset, panel in split_subsets(frame, dopt).items():
                if len(panel) < len(engine.BASELINE) + 3:
                    continue
                panel_id = f'{policy}__{panel_name}__{subset}'
                panels.append(dict(panel_id=panel_id, policy=policy, panel=panel_name,
                    subset=subset, models=models, provisional=provisional,
                    n_stimuli=len(panel), n_maps=int(panel['map'].nunique()),
                    maps=sorted(panel['map'].unique()), stimuli=panel.stimulus.tolist()))
                for exp in experiments:
                    ep = panel.merge(exp['agg'][['stimulus', exp['dv']]], on='stimulus', validate='one_to_one')
                    if len(ep) != len(panel) or ep[exp['dv']].isna().any():
                        raise ValueError('Experiment does not cover entire fixed stimulus panel')
                    stimuli = ep.stimulus.tolist()
                    boot, n_people = engine.participant_means(exp['long'], stimuli,
                        exp['pcol'], exp['jcol'], exp['scol'], args.n_boot, args.seed)
                    all_ids = set(exp['long'][exp['pcol']].dropna())
                    eligible = exp['long'].loc[exp['long'][exp['scol']].isin(stimuli),
                        [exp['pcol'], exp['jcol'], exp['scol']]].dropna()
                    audits.append(dict(panel_id=panel_id, experiment=exp['name'], country=exp['country'],
                        all_participants=len(all_ids), participants_in_panel=n_people,
                        rows=len(eligible), missing_bootstrap_stimulus_draws=int((~np.isfinite(boot).all(axis=1)).sum())))
                    common = dict(panel_id=panel_id, policy=policy, panel=panel_name, subset=subset,
                        provisional=provisional, experiment=exp['name'], country=exp['country'],
                        n_stimuli=len(ep), n_maps=int(ep['map'].nunique()), n_participants=n_people)
                    per_model = {}
                    for model in models:
                        point = engine.metrics_many(ep[exp['dv']], ep[model], ep[engine.BASELINE])
                        resampled = engine.metrics_many(boot, ep[model], ep[engine.BASELINE])
                        per_model[model] = point, resampled
                        for metric in ['r', 'R2_baseline', 'R2_full', 'delta_R2', 'beta_U_AW']:
                            summaries.append(dict(**common, model=model, metric=metric,
                                estimate=float(point[metric][0]), n_boot=args.n_boot, seed=args.seed,
                                **engine.interval(resampled[metric])))
                            if args.save_draws:
                                key = f'{panel_id}__{exp["name"]}__{exp["country"]}__{model}__{metric}'
                                draws[key] = resampled[metric]
                    # Every pair shares human resamples and exactly the same stimuli.
                    for a, b in itertools.combinations(models, 2):
                        pa, ba = per_model[a]
                        pb, bb = per_model[b]
                        for metric in ['r', 'delta_R2']:
                            diff = ba[metric] - bb[metric]
                            contrasts.append(dict(**common, model_a=a, model_b=b, metric=metric,
                                estimate=float(pa[metric][0] - pb[metric][0]),
                                **engine.interval(diff), **engine.paired_tail(diff)))
                    print(f'{panel_id}: {exp["name"]} {exp["country"]}; {len(models)} models', flush=True)
    pd.DataFrame(summaries).to_csv(args.out / 'bootstrap_summary.csv', index=False)
    pd.DataFrame(contrasts).to_csv(args.out / 'paired_contrasts.csv', index=False)
    pd.DataFrame(audits).to_csv(args.out / 'participant_coverage.csv', index=False)
    if draws:
        np.savez_compressed(args.out / 'paired_bootstrap_draws.npz', **draws)
    (args.out / 'panels.json').write_text(json.dumps(panels, indent=2) + '\n')
    (args.out / 'model_availability.json').write_text(json.dumps(availability, indent=2) + '\n')
    manifest = dict(created_utc=datetime.now(timezone.utc).isoformat(), snapshot=str(args.snapshot),
        source_commit=readiness['source_commit'], source_verified=True, n_boot=args.n_boot, seed=args.seed,
        requested_models=requested, analysis_checkpoint='all_models_20261024',
        methods=dict(bootstrap='Whole participants/sessions with replacement; paired across all models within one panel',
            intervals='Percentile95%, participant uncertainty conditional on fixed scenarios and model-score estimates',
            regression='In-sample OLS with intercept and aggregate_welfare, ordinal_harm_blind, inequality; incremental R2 for model universalization score',
            panels='All39, pre-existing D-optimal20, complementary19 for full-ready models. Incomplete models only enter identical common-complete-map panels, explicitly provisional.',
            failures='Complete-case excludes unfinished runs, horizon-capped substitutes recorded simulation horizon for each -1. Missing CSVs never become failure outcomes.',
            crosses='Plots, when used, mark horizon-capped point estimates, not missingness and not a second correlation definition.',
            limitations='Participant intervals exclude simulation-seed uncertainty and new-scenario uncertainty. Session data inherit provisional anonymous-export reconstruction and all-false exclusion flags. OLS is separate from Logan ordinal fits. All model-pair contrasts are exploratory without multiplicity correction.'),
        input_files=[dict(path=str(p.resolve()), sha256=engine.sha256(p)) for p in dict.fromkeys(files)],
        simulation_changes=False, running_ordinal_queue_changed=False)
    (args.out / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(f'Wrote {len(summaries)} summaries and {len(contrasts)} contrasts to {args.out}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ['repo', 'snapshot', 'bootstrap-engine', 'session-trials', 'out']:
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--models', nargs='+', default=['new_L0'] + [f'new_L{i}h' for i in range(1, 8)])
    parser.add_argument('--countries', action='store_true', help='Also reproduce Joe-style OLS separately in each country')
    parser.add_argument('--save-draws', action='store_true')
    parser.add_argument('--n-boot', type=int, default=2000)
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args()
    if args.n_boot < 2:
        parser.error('At least two draws required')
    run(args)


if __name__ == '__main__':
    main()
