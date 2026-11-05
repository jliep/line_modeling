# Cross-cultural session bootstrap

`session_bootstrap.py` repeats the Joe-style Pearson and incremental OLS R²
analysis on main non-repeat cross-cultural judgments. It resamples whole
sessions and reports pooled and country-specific results. It is separate from
Logan's hierarchical ordinal model.

The runner uses the verified sweep snapshot, the existing three outcome
covariates, 2,000 paired participant resamples with seed 42, both unfinished-run
policies, all stimuli and the D-optimal subset. Higher corrected levels enter
only the common complete map panel until all 28 maps are ready. Outputs and old
analyses are never overwritten.

The final input is exported from Logan's actual anonymous data after
`filter_excluded()`, followed by main/non-repeat filtering. The export contains
1,932 sessions and 25,116 main trials across 20 countries and 39 stimuli.
`actual_export_comparison.json` verifies that both existing anonymous tables
exactly equal the provisional reconstruction, including row order and schema.
The parquet byte hashes differ because the writer versions differ.

All participant and trial `excluded` flags in the existing anonymous export are
False, so `filter_excluded()` removes no rows. Those flags were filled during
the earlier reconstruction and do not independently establish raw attention or
comprehension exclusions. This limitation also applies to the original fits.

`reconstruct_sessions.py` is a documented stable-sort sensitivity implementation.
Its 1,934 retained sessions differ slightly from the literal existing exporter
because some trial IDs tie at inferred session boundaries. The literal
`make_anon_export.py` rerun retains 1,932 sessions and exactly matches the actual
anonymous tables. The alternative changes pooled incremental R² by less than
0.00009 for every focal model (`trial_tie_sensitivity.json`). Neither inferred
export replaces a future original session-aware export from the study.

Example, from this staging directory's parent workspace:

```sh
"$SIMREPO/.venv/bin/python" work/logan_recovery_20261024/session_bootstrap.py \
  --repo "$SIMREPO" --snapshot "$SNAPSHOT" \
  --session-trials work/logan_recovery_20261024/actual_main_nonrepeat_trials.csv \
  --bootstrap-engine work/reproduce_analysis_20261024/bootstrap_reproduction.py \
  --input-provenance work/logan_recovery_20261024/actual_export_comparison.json \
  --input-provenance work/logan_recovery_20261024/actual_filter_audit.json \
  --out work/logan_recovery_20261024/bootstrap_sessions_actual_export \
  --n-boot 2000 --seed 42
```

Intervals represent participant uncertainty conditional on these stimuli and
the fixed simulation scores. They omit simulation-seed uncertainty and do not
provide an out-of-sample ranking of models. The paired contrasts preserve the
same human resamples across models within each panel.
