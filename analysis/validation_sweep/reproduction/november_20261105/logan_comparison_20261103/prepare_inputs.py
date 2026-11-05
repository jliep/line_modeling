"""Freeze validated simulation predictors for comparative Logan ordinal fits."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import shutil
import subprocess
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
OUT = HERE / "inputs"
WORK = HERE.parent
REPO = Path('/Users/lie-panis/Library/CloudStorage/Dropbox/1. Research projects/2. Ongoing/Cutting the line/1. Code - worktrees/model-validation')
LOGAN = REPO.parent / 'logan-line-cutting'
BUNDLE = 'b6c464e189ad87fc5a3245882607358bca397f34e66a8c757ff0bd2f7cb68fe6'
DATA = WORK / 'completed_focus_20261103/data'
PROTOCOL = WORK / 'comprehensive_analysis_20261102/protocol'
HISTORY = REPO / 'analysis/results/meeting_2622435_n5/20261024T190437381011Z/score_snapshot'
TRIALS = REPO / 'analysis/results/reproduction_2622435/20261024T135604018338Z/crosscultural_provenance/actual_main_nonrepeat_trials.csv'
CURRENT = ['L0', 'H1_b7', 'H1_b1_nearest', 'H1_b1_queue', 'H2_b7', 'H7_b7', 'R1_b7', 'R2_b7']
OLD = ['old_L0_n50', 'old_L1h_n50', 'old_realL1_fixed_n50']
MODELS = CURRENT + OLD + ['legacy_fullinfo_original', 'joe_2023']
AGENTS = [f'agent_{i}' for i in range(1, 9)]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def dump(path, obj):
    Path(path).write_text(json.dumps(obj, indent=2) + '\n')


def main():
    OUT.mkdir(parents=True, exist_ok=False)
    dm = json.loads((DATA / 'manifest.json').read_text())
    assert dm['source_bundle_id'] == BUNDLE
    for name, digest in dm['outputs_sha256'].items():
        assert sha(DATA / name) == digest, name
    for path, digest in dm['inputs_sha256'].items():
        assert sha(path) == digest, path
    # Verify the run-level worker receipts, not only the analysis export.
    for path, digest in dm['valid_current_csv_sha256'].items():
        assert sha(path) == digest, path
    data = pd.read_csv(DATA / 'fit_outcomes.csv')
    hist = pd.read_csv(HISTORY / 'run_outcomes.csv')
    legacy = hist.loc[hist.model.eq('legacy_fullinfo_original')].copy()
    data = pd.concat([data, legacy], ignore_index=True)
    assert not data.duplicated(['model', 'map', 'run']).any()
    prefix = dict(dm['balanced_prefix_per_model'], legacy_fullinfo_original=5)
    reference = data[data.model.eq('H1_b7')].sort_values(['map', 'run'])
    reference = reference.set_index(['map', 'run'])
    coverage = []
    for model in MODELS[:-1]:
        g = data[data.model.eq(model)].sort_values(['map', 'run'])
        n = prefix[model]
        assert len(g) == 28*n
        assert g.groupby('map').run.apply(lambda s: list(s) == list(range(1, n+1))).all()
        assert ((g[AGENTS] > 0) | (g[AGENTS] == -1)).all().all()
        assert np.equal(g[AGENTS], np.floor(g[AGENTS])).all().all()
        ref = reference.reindex(pd.MultiIndex.from_frame(g[['map', 'run']]))
        assert np.array_equal(g.seed.to_numpy(int), ref.seed.to_numpy(int)), model
        coverage.append(dict(model=model, runs_per_map=n, maps=28, runs=len(g),
                             unfinished_runs=int(g[AGENTS].eq(-1).any(axis=1).sum()),
                             unfinished_agents=int(g[AGENTS].eq(-1).sum().sum()),
                             mean_compute_seconds=float(g.run_elapsed_seconds.mean()),
                             family='campaign_park' if model in CURRENT else 'historical_ghost'))
    pd.DataFrame(coverage).to_csv(OUT/'coverage.csv', index=False)

    lookup = pd.read_csv(REPO/'data/scenarios/scenario_lookup.csv')
    assert len(lookup) == 39 and lookup.preferred_label.nunique() == 39
    assert lookup['map'].nunique() == 28
    lookup = lookup.rename(columns={'preferred_label': 'stimulus'})
    assert lookup.in_d_optimal.astype(str).str.lower().eq('true').sum() == 20
    line = pd.read_csv(REPO/'data/scenarios/completion_times.csv')
    lines = {r['map']: np.asarray([r[a] for a in AGENTS], dtype=int)
             for r in line.to_dict('records') if r['condition'] == 'line'}

    # Read the unchanged original covariates via Logan's existing loader.
    py = LOGAN / '.venv/bin/python'
    snippet = """from line_cutting.analysis.io import read_map_data
from line_cutting.analysis.stimulus_selection import DEFAULT_DESIGN_FACTORS
from pathlib import Path
read_map_data().select('stimulus', *DEFAULT_DESIGN_FACTORS).collect().sort('stimulus').write_csv(Path(__import__('sys').argv[1]))
"""
    subprocess.run([str(py), '-c', snippet, str(OUT/'original_covariates.csv')], cwd=LOGAN, check=True)
    cov = pd.read_csv(OUT/'original_covariates.csv')
    assert set(cov.stimulus) == set(lookup.stimulus)
    original_joe = cov.set_index('stimulus').univ_agg_welfare
    checks = []
    tables = {}
    map_records = []
    already = pd.read_csv(DATA/'map_scores.csv')
    for policy in ['horizon1000', 'map_scaled4']:
        frame = lookup[['stimulus', 'map', 'condition', 'in_d_optimal']].sort_values('stimulus').copy()
        for model in MODELS[:-1]:
            scores = {}
            for mp, g in data[data.model.eq(model)].groupby('map'):
                baseline = lines[mp]
                h = 1000 if policy == 'horizon1000' else min(1000, 4*int(baseline.max()))
                times = g[AGENTS].to_numpy(int)
                capped = np.where(times == -1, h, np.minimum(times, h))
                value = float(((baseline.sum() - capped.sum(axis=1))/baseline.max()).mean())
                scores[mp] = value
                map_records.append(dict(model=model, policy=policy, map=mp, score=value, runs_per_map=prefix[model]))
                if model != 'legacy_fullinfo_original':
                    old = already.loc[already.model.eq(model) & already.policy.eq(policy) & already['map'].eq(mp)]
                    assert len(old) == 1 and abs(float(old.score.iloc[0]) - value) < 1e-12, (model, mp)
            frame[model] = frame['map'].map(scores)
        frame['joe_2023'] = frame.stimulus.map(original_joe)
        assert np.isfinite(frame[MODELS]).all().all()
        for model in MODELS:
            assert frame[model].nunique() > 1
        name = 'model_scores_' + policy + '.csv'
        frame.to_csv(OUT/name, index=False, float_format='%.17g')
        tables[name] = dict(policy=policy, sha256=sha(OUT/name), ready_models=MODELS)
        # This exact H1 input was used by the completed stable long check.
        if policy == 'horizon1000':
            old_h1 = pd.read_csv(WORK/'logan_explanation_20261103/score_snapshot_n20/model_scores_horizon1000.csv')
            merged = frame[['stimulus','H1_b7']].merge(old_h1[['stimulus','H1_b7']],on='stimulus',suffixes=('_new','_long'))
            assert np.allclose(merged.H1_b7_new, merged.H1_b7_long, rtol=0, atol=1e-12)
            checks.append(dict(check='H1 matches completed long fit score input', max_abs_error=float(np.max(abs(merged.H1_b7_new-merged.H1_b7_long)))))
    pd.DataFrame(map_records).to_csv(OUT/'map_scores.csv', index=False)

    frozen_protocol = json.loads((PROTOCOL/'analysis_protocol.json').read_text())
    assert frozen_protocol['ordinal']['fold_assignment'].startswith('Seed20261102')
    assert sha(PROTOCOL/'participant_folds.csv') == frozen_protocol['inputs_sha256'][str(PROTOCOL/'participant_folds.csv')]
    for path in [TRIALS, PROTOCOL/'participant_folds.csv', PROTOCOL/'analysis_protocol.json']:
        shutil.copy2(path, OUT/path.name)
    trials = pd.read_csv(TRIALS)
    folds = pd.read_csv(PROTOCOL/'participant_folds.csv')
    assert len(trials) == 25116 and trials.participant_uid.nunique() == 1932
    assert trials.groupby('participant_uid').size().eq(13).all()
    assert folds.participant_uid.is_unique and set(folds.fold) == set(range(5))
    joined = trials[['participant_uid','country']].merge(folds, on=['participant_uid','country'], how='left',validate='many_to_one')
    assert len(joined) == len(trials) and joined.fold.notna().all()
    assert set(trials.stimulus) == set(cov.stimulus)
    assert trials.country.nunique() == 20
    # Emit a convenience join without any outcome-based preprocessing.
    full_join = trials.merge(cov, on='stimulus', validate='many_to_one')
    full_join.to_csv(OUT/'trials_with_original_covariates.csv', index=False)
    pd.DataFrame(checks).to_csv(OUT/'validation_checks.csv', index=False)
    sources = [DATA/'manifest.json', DATA/'fit_outcomes.csv', DATA/'map_scores.csv', HISTORY/'run_outcomes.csv',
               REPO/'data/scenarios/scenario_lookup.csv', REPO/'data/scenarios/completion_times.csv', TRIALS,
               PROTOCOL/'analysis_protocol.json', PROTOCOL/'participant_folds.csv', Path(__file__),
               LOGAN/'data/per-stimulus-measures.csv', LOGAN/'data/map-features.csv', LOGAN/'data/starting-positions.csv']
    sources += list((LOGAN/'src/line_cutting/models').glob('*.py'))
    sources += [LOGAN/'src/line_cutting/analysis/io.py', LOGAN/'src/line_cutting/analysis/stimulus_selection.py']
    prov = {}
    old_prov = json.loads((HISTORY/'fit_readiness.json').read_text())['tables']['model_scores_horizon_capped.csv']['model_provenance']
    for model in MODELS:
        if model in CURRENT:
            prov[model] = dict(family='campaign_park', source_bundle_id=BUNDLE, runs_per_map=prefix[model], maps=28,
                               n_runs=28*prefix[model], reference_comparison_prefix=min(prefix[model],20))
        elif model == 'joe_2023':
            prov[model] = dict(family='published_reference', fixed_score=True, runs_per_map=None,
                               source_file=str(LOGAN/'data/per-stimulus-measures.csv'), score_column='univ.agg.welfare',
                               note='Original published predictor, not a full-information simulation estimate. No run uncertainty available.')
        else:
            info = dict(old_prov.get(model, {}))
            info.update(family='historical_ghost', runs_per_map=prefix[model], maps=28,n_runs=28*prefix[model],
                        original_pool_runs_per_map=50 if model.endswith('_n50') else 5,
                        note='Only the first canonical prefix is used; model label preserves the original pool identity.')
            prov[model] = info
    manifest = dict(created_utc=datetime.now(timezone.utc).isoformat(), schema_version='comparison_ordinal_v2',
                    source_bundle_id=BUNDLE, policies=['horizon1000','map_scaled4'], selected_models=MODELS,
                    n_maps=28,n_stimuli=39,n_selected_stimuli=20,n_trials=len(trials),n_participants=1932,n_countries=20,
                    balanced_prefix_per_model={m:prefix.get(m) for m in MODELS}, model_provenance=prov,
                    input_validation='All six current focus conditions have20runs/map; rollouts usefirst4; historicalbenchmarksfirst20; full-informationJoe5. Canonicalseeds matched. PublishedJoe heldfixed.',
                    scoring='U_AW=(sum(line)-sum(capped agent deposit times))/max(line), averaged withinmap. Unfinished agents scored atcap; observed successes also capped.',
                    uncertainty='Simulation score estimates are fixed predictors within each ordinalfit. Crossvalidation quantifies heldout human predictions, not simulation MonteCarlo uncertainty.',
                    covariates='Original Logan3controlcovariates unchanged. No standardization in theseexports; CVmustscale ontrainingtrialsonly.',
                    comparison_protocol='Frozen Nov2 five-fold participant-groupedCV stratifiedbycountry, samefoldseverymodel; heldoutparticipant effectsintegratedfromcountrydistributions.',
                    original_comparison='Logan quickcompare scripts usepointwisePSIS-LOO deltaELPDvsL1h. Thoseare notdecisiverankingswhenPareto-k warningsoccur; frozenCVtargetdiffers(newparticipants).',
                    inputs_sha256={str(p):sha(p) for p in sources}, validated_worker_receipts=len(dm['valid_current_csv_sha256']),
                    tables=tables, outputs_sha256={p.name:sha(p) for p in OUT.glob('*.csv')})
    dump(OUT/'manifest.json', manifest)
    readiness = dict(schema_version='comparison_ordinal_v2',created_utc=manifest['created_utc'],source_bundle_id=BUNDLE,
                     snapshot_manifest_sha256=sha(OUT/'manifest.json'),tables=tables,model_provenance=prov,
                     runs_per_map_by_model=manifest['balanced_prefix_per_model'],
                     n_maps=28,n_stimuli=39,n_trials=25116,n_participants=1932,n_countries=20)
    dump(OUT/'fit_readiness.json', readiness)
    print(json.dumps(dict(output=str(OUT), models=MODELS,prefix=readiness['runs_per_map_by_model'],
                          tables={n:t['sha256'] for n,t in tables.items()},validated_worker_receipts=manifest['validated_worker_receipts']),indent=2))


if __name__ == '__main__':
    main()
