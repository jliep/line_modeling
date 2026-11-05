# Reproducing analyses for the corrected heuristic models

These analysis scripts use an immutable, verified validation snapshot. They do
not run or change simulations. Historical model results remain distinct columns.

`bootstrap_reproduction.py` reproduces the existing participant-bootstrap Pearson
correlations and incremental OLS R². The baseline includes aggregate welfare,
ordinal harm and inequality, with an intercept. All model comparisons within a
panel share participant resamples and stimulus conditions. The original Joe
datasets reproduce the reference implementation numerically. Legacy pooled
cross-cultural results retain the old loader's merged IDs and are explicitly
labelled as a historical sensitivity, not the Logan hierarchical analysis.

`seed_bootstrap.py` separately resamples intact eight-agent simulation runs within
each model and map. It holds human aggregates and scenarios fixed. It propagates
each map score to every stimulus condition using that map. Independent model
resamples avoid treating matching initial seeds as coupled decision sequences.

The two bootstrap interval types describe different uncertainty sources; they
are not combined. Neither estimates performance on unseen scenarios. Five seeds
cannot reveal unobserved rare failures. Full comparisons currently include new
L0–L2 over 39 stimulus conditions/28 maps. Higher levels are compared only on the
common maps with all five runs completed for every level, labelled provisional.

Two failure policies are retained. `complete_case` scores only runs in which all
agents deposited. `horizon_capped` replaces recorded -1 times with the recorded
simulation horizon, as a sensitivity analysis. Missing result files remain
missing. The 922-cell snapshot contains two unfinished L0 runs (14 agents);
all 140 L1 and 140 L2 runs finished. Participant-bootstrap intervals alone can
make L1–L2 contrasts look more precise than the simulation results justify.

From the model-validation repository, using its existing analysis environment:

```sh
snapshot="$PWD/analysis/results/validation_2622435/20261024T135604018338Z"
output="$PWD/analysis/results/reproduction_2622435/my_new_snapshot"
mkdir -p "$output"

.venv/bin/python analysis/validation_sweep/reproduction/bootstrap_reproduction.py \
  --repo "$PWD" --snapshot "$snapshot" --out "$output/participants" \
  --n-boot 2000 --seed 42

.venv/bin/python analysis/validation_sweep/reproduction/seed_bootstrap.py \
  --repo "$PWD" --snapshot "$snapshot" --out "$output/simulation_seeds" \
  --n-boot 2000 --seed 412

MPLCONFIGDIR=/tmp/lines-analysis-plot-cache \
  .venv/bin/python analysis/validation_sweep/reproduction/plot_reproduction.py \
  --participant-results "$output/participants" \
  --simulation-results "$output/simulation_seeds" --out "$output/figures"
```

Use a new output directory for each run. Input hashes, source receipts and panel
coverage are saved alongside results. The ordinal Logan fit uses the separate
`analysis/validation_sweep/fit_judgments.py` driver and the Logan repository's
environment; it is a separate statistical analysis from the OLS bootstrap.
