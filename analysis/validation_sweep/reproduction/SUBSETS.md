# Full, retained and discarded stimulus analyses

The new analysis repeats the participant bootstrap on the complete 39-stimulus
set, the existing 20-stimulus D-optimal selection, and its 19-stimulus complement.
These represent 28, 16 and 15 maps, respectively. Three maps contribute different
stimulus variants to both the retained and discarded sets.

The full-panel comparison currently includes corrected L0, L1 and L2, historical
L0/L1/L2 references and the two distinct Joe references. Higher corrected levels
only have provisional results on the earlier common complete panel: 23 stimuli,
or 12 stimuli intersecting the D-optimal selection. That is not the full 20.

The three-subset analysis uses 2,000 whole-participant bootstrap draws, seed 42,
paired across model scores within each panel. All 43 universalizability, 39 US
moral and 1,932 cross-cultural session identities remain present in each panel.
The existing all/retained estimates and confidence intervals reproduce to
floating-point precision. Independent statsmodels checks reproduce all 240
new discarded-subset point metrics. Validation receipts accompany the results.

Dots and table values use complete-case simulation scores; the separate
horizon-capped policy retains unfinished agents by assigning their recorded
1,000-round horizon. The corrected L0 data have two unfinished runs out of 140;
corrected L1 and L2 have none. A capped time is a sensitivity assumption, not an
observed completion time.

Moral fits here are stimulus-level OLS with an intercept and the existing
welfare, harm and inequality covariates. Cross-cultural fits use the existing
anonymous session export, including its provisional reconstruction and inherited
exclusion assumptions. These are separate from the ordinal hierarchical fits.

Confidence intervals condition on fixed stimulus sets and fixed estimated
simulation scores. Simulation-only resampling already makes the small L1/L2
differences uncertain. Comparisons between full, retained and discarded sets
are descriptive; the sets are not independent random samples of scenarios.

From model-validation, this reproduces the saved five-run snapshot in a new
output folder:

```sh
snapshot="$PWD/analysis/results/validation_2622435/20261024T135604018338Z"
base="$PWD/analysis/results/reproduction_2622435/20261024T135604018338Z"
.venv/bin/python analysis/validation_sweep/reproduction/bootstrap_three_subsets.py \
  --repo "$PWD" --snapshot "$snapshot" \
  --session-trials "$base/crosscultural_provenance/actual_main_nonrepeat_trials.csv" \
  --bootstrap-engine analysis/validation_sweep/reproduction/bootstrap_reproduction.py \
  --joe-reference "$base/participants" \
  --crossculture-reference "$base/crosscultural_sessions" \
  --out "$base/my_new_subset_run" --n-boot 2000 --seed 42
```

The reference-equivalence checks deliberately bind this command to the named
snapshot. New ten-run score estimates need their own reference outputs and a
new result directory. Existing five-run outputs remain unchanged.
