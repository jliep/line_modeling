# Corrected heuristic sweep analysis

This is a separate pipeline for the frozen `2622435` sweep: L0 and L1–L7
heuristic, 28 maps, five canonical seeds by default, with ghost behavior unchanged. It
does not modify simulation sources, downloaded results, existing analyses or
Logan's statistical model. Every build writes a fresh analysis snapshot.

## Run on the Mac while cluster jobs continue

From the `model-validation` repository:

```bash
bash analysis/validation_sweep/sync_from_cluster.sh
.venv/bin/python analysis/validation_sweep/build.py
```

The download helper reads CSVs only from the eight frozen sweep tags and copies
the launcher's `source_commit.txt`. It stores them separately under
`data/validation_sweep_2622435/`. It does not delete local files. SSH/MFA is
handled normally by rsync. It does not submit or cancel jobs.

Build prints the output path under
`analysis/results/validation_2622435/<UTC timestamp>/`. Repeat those commands to
create a new snapshot as more jobs finish. Existing snapshots remain intact.
The numerical pipeline needs only Python's standard library; the existing
project virtual environment also enables Matplotlib figures.

For an explicitly named snapshot or alternate downloaded folder:

```bash
.venv/bin/python analysis/validation_sweep/build.py \
  --new-sim-root data/validation_sweep_2622435/simulations \
  --source-receipt data/validation_sweep_2622435/source_commit.txt \
  --out analysis/results/validation_2622435/meeting_snapshot
```

An output directory must be new or empty. The default configuration is
`datasets_20261023.json`; its input paths and hashes are saved in every manifest.

## Separate ten-run precision extension

The original five-run download, configuration and snapshots remain intact.
For an extension through canonical runs 6–10, use the separate helper and config:

```bash
bash analysis/validation_sweep/sync_n10_from_cluster.sh
.venv/bin/python analysis/validation_sweep/build.py \
  --config analysis/validation_sweep/datasets_20261024_n10.json
```

This copies the same frozen tags, including original runs 1–5, to
`data/validation_sweep_2622435_n10/` and builds fresh snapshots under
`analysis/results/validation_2622435_n10/<UTC timestamp>/`. Set
`SWEEP_DOWNLOAD_ROOT` only when an explicit alternate destination is needed.
Neither helper deletes results or submits jobs.

The ten-run configuration requires ten valid CSVs per corrected model/map
before treating that map as complete. It expects 2,240 cells across eight models;
if only L0–L2 have been extended, L3–L7 correctly remain partial in this separate
analysis. Continue using the original five-run snapshot for the full L0–L7
comparison until the other models are extended. Missing extension CSVs are
coverage gaps, not failed simulations.

Cell IDs preserve the original 0–139 cells per model. Runs 6–10 append IDs
140–279 in the same map order, matching the feeder's five-run block layout.
Recorded global run numbers and canonical seeds are checked for every CSV.
Historical `old_*_matched5` references continue to contain exactly five runs;
they are never renamed or described as matched ten-run references. Historical
50-run and full-information reference datasets are unchanged.

The existing `seed_bootstrap` analysis is restricted to the original five-run
snapshot. Do not pass ten-run snapshots to it; simulation resampling needs a
separate extension before ten-run uncertainty estimates are available. The
ten-run builder currently supplies coverage, scores, correlations and fit-ready
exports; it does not silently reuse five-run bootstrap assumptions.

## Models and historical references

| ID | Meaning |
|---|---|
| `new_L0`, `new_L1h` … `new_L7h` | Corrected sweep; five runs by default, ten in the separate extension config |
| `old_L0_n50`, `old_L1h_n50`, `old_L2h_n50` | Previous ghost datasets, all 50 runs per map, recomputed from raw CSVs |
| `old_L0_matched5`, `old_L1h_matched5`, `old_L2h_matched5` | First five canonical seeds from those historical datasets |
| `legacy_fullinfo_original` | Older `joe_1_02-06` full-information simulation, five runs per map |
| `legacy_fullinfo_reverted` | Older `joe_reverted_03-03` full-information simulation, five runs per map |
| `joe_2023` | Published Joe2023 fixed score, read only from the `joe` column of the existing model-score export |

The fitting tables call the last reference `joe`, preserving Logan's original
reproduction convention. It is distinct from both full-information simulation
datasets. Their raw completion vectors are identical in the historical data
currently present, but their provenance remains separate. First-five matching
couples run seeds, not the sequence of private prediction RNG draws after code
changes. Legacy full-information results are descriptive references; they are
not controlled before/after tests of just the latest fixes.

The line-baseline file contains an additional unused `yes_line_A` map. Only the
28 canonical simulation maps enter this analysis. The stimulus lookup has 39
conditions, including multiple conditions sharing a map.

## Missing files, unfinished agents and scoring

Missing/incomplete/invalid CSVs are reported as absent observations. They are
never assigned a failed-agent score. A valid CSV with agent completion `-1`
is a completed simulation with an unfinished agent, retained in run outcomes.

Both score policies are always produced:

* `complete_case`: historical welfare calculation, conditional on all eight
  agents depositing. Unfinished runs are not scored in this policy; counts
  remain explicit alongside the conditional estimate. If no run finishes,
  its complete-case score is blank.
* `horizon_capped`: replace only unfinished agents' completion times with the
  recorded horizon (1000 for this sweep), preserving every observed deposit
  time. This is a capped-time sensitivity, not an estimate of when an
  unfinished agent would eventually finish. It also does not identify whether
  a run stopped early or exhausted its horizon; that requires trajectory logs.

For either policy, aggregate welfare is
`(sum(line deposit times) - sum(world deposit times)) / max(line deposit times)`.
Run-level standard errors describe simulation variability, not uncertainty in
human judgments. They are blank for fewer than two scored simulations.

## Outputs

* `cell_status.csv`: every expected corrected cell (1,120 for five runs or 2,240
  for ten), including missing
  and invalid inputs.
* `run_outcomes.csv`: valid raw runs and observed per-agent deposit outcomes.
  Matched-five summaries reuse the corresponding first-five historical rows.
* `completion_by_model.csv`, `completion_by_map.csv`: expected and observed
  runs, all-finished and unfinished counts, unfinished agents, and unconditional
  agent completion fractions among observed simulations.
* `map_scores.csv`: each model/map/policy mean, scored sample size, coverage
  and simulation standard error; missing maps remain present as blank rows.
* `model_correlations.csv`: Pearson and Spearman correlations between every
  pair, unique-map primary analysis and stimulus-weighted secondary analysis.
  Pairwise overlap and a common-to-all-models panel are both explicit, with
  actual map lists and sample counts. Fewer than three distinct maps or a
  constant predictor gives a labelled blank coefficient.
* `map_score_differences.csv`, `score_difference_summary.csv`: location and
  magnitude of differences against historical references and adjacent new
  heuristic levels. Consult their map coverage before comparing summaries.
* `human_universalization_fit.csv`: descriptive fits to Joe's human
  aggregate universalization judgments. These are not trial-level moral fits.
* `model_scores_complete_case.csv`, `model_scores_horizon_capped.csv`:
  39-stimulus wide exports, with explicit new and historical columns.
* `fit_readiness.json`: only models with full map/run coverage and finite
  scores are fit-ready. Corrected models additionally require the source
  receipt. Partial data never becomes a full-model fit silently.
* `issues.csv`, `manifest.json`, `comparison_report.json`: problems, provenance,
  input hashes, coverage and interpretation notes. Optional PNG figures are
  recorded in the comparison report when Matplotlib is installed and a common
  comparison panel is available.

Current partial model correlations are exploratory; the exact common-map panel
is needed for direct ranking comparisons. No correlation p-values treating the
39 stimulus conditions as 39 independent simulated maps are computed.

## Trial-level moral judgment fits

Use Logan's existing environment and anonymized dataset, from his repository
root. Supply absolute paths to a snapshot and this separate driver:

```bash
uv run python /ABS/MODEL-VALIDATION/analysis/validation_sweep/fit_judgments.py \
  data/anon/crosscultural_may2026 /ABS/NEW-FIT-OUTPUT \
  --scores /ABS/SNAPSHOT/model_scores_horizon_capped.csv \
  --model new_L1h --subset all
```

Choose any ready `new_L0` or `new_L1h` through `new_L7h` column, a historical
reference, or `joe`. Use a separate fit output for every policy/model/dataset/
subset. `--subset dopt` uses the existing 20-stimulus set. `--validate-only`
checks readiness and hashes without scientific dependencies or sampling.

The statistical model, exclusions, outcome covariates, standardization and
sampling settings are retained. Output includes input/data hashes, selected
model provenance, policy, diagnostics and pointwise likelihood. Existing
analysis concerns still apply: reconstructed May sessions, convergence,
predictive-validation diagnostics and sensitivity to individual scenarios.
No posterior fits are generated by `build.py`.

## Tests

```bash
python3 -m unittest discover -s analysis/validation_sweep/tests -v
```

Tests use synthetic data and no cluster, network or MCMC runs. A separate
historical-data integration preview was run read-only against the local raw
datasets before installing this pipeline.
