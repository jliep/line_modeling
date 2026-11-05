# Checkpoint review — 5 November 2026

Repository branch `model-validation`, HEAD `f43013d` at review. No Git staging, commits, pushes, tags, source edits or deletions were performed by this review.

## Suggested checkpoint groups

The three `checkpoint_group_N.txt` files list repository-relative paths for human review. They contain only existing changed/untracked code, configuration, frozen pilot sources, compact receipts and documentation. The only `analysis/results/` entries are the exact 73 historical regression source/dependency/map files identified in `historical_fixture_manifest.json`; simulation downloads, chains and participant files are excluded. These are suggestions, not staged changes.

1. `checkpoint_group_1.txt`: 91 files, 562,481 bytes: root parking/stopping/prediction-budget/rollout-choice implementation, eight tests, launcher, three validation notes, and 73 explicitly enumerated historical source/dependency/canonical-map fixtures under `analysis/results/rollout_budget_validation_20261025/{before/src,rollout_src}`. The fixture files are executable source and frozen map inputs, with pinned dependencies; they are not fitted-chain results. They allow fresh checkouts to execute the optional historical comparison branches instead of silently skipping them. No directory-wide results path is staged. Suggested message: `Checkpoint validated parking, prediction budgets and rollout choice`.
2. `checkpoint_group_2.txt`: 286 files, 2,324,433 bytes: comprehensive campaign sync/focus tools and smaller historical/pilot kit sources, frozen source/map snapshots, manifests and compact launch/preparation/validation receipts. Suggested message: `Preserve focused campaigns and temperature experiment tools`. The source snapshots include old archived code by design; preserve provenance, and do not substitute root files into frozen bundles.
3. `checkpoint_group_3.txt`: 51 files, 414,138 bytes: existing analysis/validation_sweep code/configuration/tests, historical validation updates, STATUS, handoff and checklist. Suggested message: `Checkpoint model comparison pipeline and November handoff`. This list is incomplete for November reproducibility until the latest WORK/full_update_20261105 and WORK/logan_comparison_20261103 drivers/configuration are deliberately promoted. Private participant files, person predictions and chains must remain excluded.

For each reviewed group, the human may stage the explicit list using `git add --pathspec-from-file=/absolute/path/to/checkpoint_group_N.txt`, inspect `git diff --cached --stat` and `git diff --cached`, and then commit with the suggested message. Run these from the repository. Do not combine groups before each separate commit. Do not use broad `git add .` or `git add -A`.

## Frozen source comparison

`root_vs_frozen_source.json` records SHA256 values for every top-level frozen source/dependency file. Frozen production is `cluster/comprehensive_20261026/bundle/src`.

- `parking.jl`, `stopping_rules.jl`, `prediction_budget.jl`, `rollout_choice.jl`, `water_collection_heuristic.jl`, `domain.pddl`, `Project.toml` and `Manifest.toml` are byte-identical.
- All 31 files in the frozen `maps/` directory are byte-identical to corresponding root maps, including the 28 canonical maps.
- Root `main.jl` and `utils.jl` differ. Frozen source includes the extra `decision_diagnostics.jl` module. Its differences replace actual shallow/fallback draws with an instrumentation wrapper, add decision policy statistics/CSV provenance, and include that module in snapshots. It is not valid to claim that committing root reproduces frozen source bytes.
- `cluster/comprehensive_20261026/test_source.jl` tests actual state/action/RNG agreement between root and frozen source, native sampler diagnostics, and rollout zero-budget endpoints. See its fresh log/results before relying on that evidence.

## Validation setup

Julia 1.10.10 was used directly because the shell's default `julia` is 1.8.2. The pinned Manifest states Julia 1.10.10. The generic cluster launcher uses Julia 1.10.4; exact cross-version reproducibility was not tested here.

The test run uses a writable WORK Julia depot overlay (with existing read-only user package depot after it), one Julia/BLAS thread, disabled startup file, and an absolute WORK destination for actual-driver exports. Logs and run status are in this directory. Historical optional regression fixtures are available and included where each script finds them. Production simulations were not launched.

`git diff --check` and shell syntax checking of `cluster/run_array.sbatch` passed.

No source correctness concern was found in review of parking shortest-route replanning, snapshot-based predecessor selection, explicit legacy compatibility, matched rollout sampling, or first-deposit termination bookkeeping. This is bounded verification, not a proof that all modeled behavior is scientifically adequate.

## Fresh validation results

The nine root implementation scripts passed all **21,402 checks** with no test skips in their summaries:

| Script | Passed |
|---|---:|
| stopping_rules.jl | 39 |
| rollout_budget_config.jl | 9 |
| finish_configuration.jl | 39 |
| parking.jl | 19,465 |
| stopping_run_loop.jl | 78 |
| rollout_choice.jl | 226 |
| prediction_budget.jl | 316 |
| prediction_selection.jl | 387 |
| prediction_timing.jl | 843 |

The isolated minimal historical source fixture package passed **58/58** checks: both drivers loaded, and all 28 canonical maps and parking contexts loaded for each driver. The test used only the explicitly enumerated source/dependency/map fixture files, showing no hidden dependency on excluded archive code or fitted outputs.

The final `cluster/comprehensive_20261026/test_source.jl` native source/diagnostics comparison passed all **2,088 checks**: native sampler/action/RNG diagnostics 1,440; unchanged native root-versus-frozen execution and diagnostics 592; rollout zero-budget endpoint equivalence 56. It took 247.7 seconds. Across the ten full scripts, **23,490 checks passed**, plus 58 isolated fixture portability checks. There were no failed scripts. See `test_results.json` and the individual logs for complete fresh execution evidence.
