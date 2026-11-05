# All-model meeting analyses

Run from `model-validation` on the Mac:

```sh
python3 analysis/validation_sweep/reproduction/all_models_20261024/run_meeting.py \
  --sync --runs 5 --countries --ordinal
```

The sync uses normal interactive MIT authentication. It downloads the frozen
`2622435` sweep, builds a new immutable score snapshot, reruns 2,000 participant
bootstraps and makes plots. It does not submit simulations, alter simulation
code, change the active ordinal queue, or overwrite historical analysis results.

`--ordinal` first verifies the existing ordinal queue's pinned configuration and
inputs. After the bootstrap analyses, it prepares the ten additional L3–L7
all-stimulus/subset fits in a separate folder and starts one detached watcher.
That watcher waits for the current twenty-fit queue to finish before starting
the companion jobs, avoiding overlapping inference workloads. Keep the Mac
awake. A failed base queue stops the watcher and requires attention. Omitting
`--ordinal` retains the original OLS/bootstrap-only workflow.

The target model list is the existing eight models, L0–L7. The simulation
campaign and analysis use the same eight depths. All historical L0/L1/L2
references (50 runs and matched first five), the full-information Joe model,
and the distinct published Joe score remain separate.

The following analyses use all 39 stimuli, the pre-existing selected 20 and
the complementary 19:

- Pearson r to Joe universalizability judgments.
- Joe-style OLS on Joe's moral judgments.
- The same OLS on reconstructed cross-cultural sessions, pooled and separately
  by country when `--countries` is supplied.
- Incremental R² beyond welfare, harm and inequality, with an intercept.
- Every paired model contrast within each panel, using shared human resamples.
- Separate complete-case and horizon-capped failure policies; model coverage,
  missing inputs and unfinished runs remain explicit.

Whole people/sessions are resampled. These intervals are conditional on the
observed scenarios and estimated simulation scores; they exclude simulation
Monte Carlo uncertainty and do not establish prediction on unseen scenarios.
Cross-cultural inputs retain the previously audited provisional anonymous
session reconstruction and do not independently establish exclusion criteria.

Models with all required runs on all 28 maps enter the full 39-stimulus panel.
Other available depths enter a separate common-complete-map comparison with
identical stimuli across every model and failure policy, labelled provisional.
Unavailable models are explicitly listed in `model_availability.json`; they do
not silently remove the common panel for available models. A plot refuses
to overlay failure policies if their models or stimulus/map panels differ.

Outputs are saved under `analysis/results/meeting_2622435_n5/<timestamp>/`:
`score_snapshot/`, `bootstrap/`, `figures/`, and `run_receipt.json`. The source
receipt and input hashes accompany each stage. `score_snapshot/` also includes
model-to-model correlations, run outcomes, coverage and unfinished-run reports.

After the ten-run target finishes, rerun with `--runs 10`. This uses a separate
download and results namespace. It requires ten valid CSVs per map before a
model is called full-ready. Five-run snapshots remain unchanged.
The current ordinal companion requires `--runs 5`: it refuses a ten-run/five-run
mixture before sync or computation. Ten-run ordinal comparisons need their own
consistent queue.

Logan's hierarchical ordinal model is a separate, slower analysis. The active
queue uses its frozen driver and score snapshot; this runner does not interrupt
or mutate it. Its results require divergence/R-hat/ESS/LOO checks before model
ranking. OLS results must never be labelled as completed ordinal fits.

Tests:

```sh
.venv/bin/python -m unittest discover \
  -s analysis/validation_sweep/reproduction/all_models_20261024/tests -v
```
