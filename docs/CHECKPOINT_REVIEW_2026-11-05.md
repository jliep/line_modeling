# Model-validation checkpoint and review — 5 November 2026

The local checkpoint review and warm Logan comparison are prepared for human review. Julien performs all staging, commits and pushes. No history has been changed, no cluster jobs were submitted/cancelled, and no scientific results, raw inputs or chains were deleted. The live cluster inventory remains pending MIT password/Duo authentication.

## Checkpoint contents

Use the three explicit path lists in `docs/checkpoint_20261105/`, from the model-validation repository. These lists deliberately exclude generated fit/data directories, except for the explicitly selected small historical source fixtures needed by regression tests. Review each staged diff before committing. Avoid `git add .` and `git add -A`.

1. **Simulation and tests.** Root parking, stopping, prediction-budget and rollout-choice changes, their validation notes, launcher, tests and required historical source fixtures. Suggested message: `Checkpoint validated parking, prediction budgets and rollout choice`.
2. **Cluster tools.** Focus/refocus/sync helpers, temperature and pilot source kits, scheduler tests, compact receipts and their frozen source/map snapshots. Suggested message: `Preserve focused campaigns and temperature experiment tools`.
3. **Analysis and documentation.** Existing validation-sweep source plus the newly promoted `analysis/validation_sweep/reproduction/november_20261105/` source checkpoint, this report and receipts. Suggested message: `Checkpoint model comparison pipeline and November handoff`.

For each group N, Julien can run these commands from the repository, changing N to 1, 2 or 3:

```bash
git add --pathspec-from-file=docs/checkpoint_20261105/checkpoint_group_N.txt
git diff --cached --stat
git diff --cached
```

Commit each reviewed group separately with its suggested message. The `PROPOSED_GENERATED_IGNORES.txt` file is a proposal; no ignore rules were changed. Chains/checkpoints remain in place. Exact staging is required even if the proposal is adopted.

The November source package preserves the actual analysis/CV drivers, their imported helpers, protocols, saved configuration and a partial pinned Logan source/dependency snapshot. It excludes participant records, person predictions and posterior chains. Its README lists the remaining absolute-path, external-checkout and private-input requirements. Keep WORK and both checkouts: this source checkpoint does not replace those inputs or make every driver portable. `review_20261105/paired_review.py` takes `--work` and `--output` arguments when run from its promoted location. The preserved older `summarize_cv.py` has a hard-coded cold-reference plot label; the new warm figure uses the correct warm reference.

## Validation and frozen-source differences

All 148 selected existing Python tests passed: 13 CV/continuation, 6 shared scientific/bootstrap, 78 validation-sweep, 39 focus/comprehensive/sync and 12 temperature-main tests. Tests used synthetic/temporary fixtures and did not submit real jobs or fit MCMC models. Exact commands and counts are in the source package's `TEST_RECEIPT.json`.

All ten Julia scripts passed **23,490 checks**, plus **58 isolated historical-fixture checks**. Fresh Julia results are recorded in `docs/checkpoint_20261105/test_results.json`; raw logs remain in WORK/checkpoint_review_20261105. The direct Julia 1.10.10 binary was used with the pinned environment and writable WORK cache overlay. The shell default is Julia 1.8.2; the generic cluster launcher loads 1.10.4. Cross-version identity has not been established. `git diff --check` and launcher shell syntax checks passed.

All 31 frozen map files match root. Shared parking/stopping/budget/rollout-choice/heuristic/domain/dependency files match. Root `main.jl` and `utils.jl` differ from frozen production, whose extra `decision_diagnostics.jl` instruments policy draws and records diagnostics. Root is not a byte-identical reconstruction of the frozen bundle. The native source comparison exercises state/action/RNG equivalence; consult its test receipt for its bounded scope.

## Warm Logan: direct participant-paired comparisons

The reference below is **warm full-budget L1**, T=.2, fixed horizon1000. Every comparison pairs the same 1,932 held-out participants (25,116 responses), with the same country, trial count and frozen fold. Higher joint log predictive density is better.

| Comparison | Joint predictive difference | Paired participant SE | 95% country-stratified participant bootstrap interval |
|---|---:|---:|---:|
| Warm L0 − warm L1 | −70.36 | 14.76 | [−98.35, −42.55] |
| Warm nearest-1 − warm L1 | +8.63 | 2.23 | [+4.29, +12.96] |
| Warm L2 − warm L1 | +19.07 | 2.57 | [+14.25, +24.19] |
| Warm L7 − warm L1 | +19.40 | 2.52 | [+14.42, +24.19] |
| Warm L7 − warm L2 | +0.33 | 1.54 | [−2.78, +3.22] |

These are **exploratory short-fit results**, not a final ranking. Every warm fit retains sampler warnings. Thirteen of 25 have maximum rank Rhat>1.05, and 24/25 have minimum bulk or tail ESS<100; the remaining fit retains a legacy ESS warning. No divergences or tree-depth-bound hits occurred. Paired latent-integration block gaps are small under the existing screening rule (all main warm contrasts <.9 log units), but they condition on the same posterior draws and do not establish MCMC convergence.

Participant intervals exclude MCMC, simulation-run and map uncertainty. Maps, observed countries and stimuli are conditioned on. Independent checks reproduce all ten contrast totals from their fold and country sums. Main warm-vs-L1 directions persist in each fold and when any one fold is omitted. L7−L2 changes sign when fold3 is omitted; folds have overlapping training sets and are not independent inferential replicates.

Warm-minus-cold comparisons for matching models are L0 +89.26 (SE15.25), nearest-1 +69.90 (9.31), L1 +10.45 (3.07), L2 −4.08 (2.84), L7 −3.95 (1.66). They retain the same convergence and uncertainty caveats. Temperature was not independently calibrated on humans.

Prioritize longer warm H1/H2/H7 fits for folds0 and4 in a new output namespace (suggested 4 chains, 2000 warmup+2000 retained). Fold0 problems are concentrated in Ukraine universalization-slope heterogeneity; fold4 problems include Egypt slope heterogeneity/cutpoints. Then recheck diagnostics, the warm-L1 reference folds and paired predictions. Fixing these six fits would not automatically validate the whole panel. No reruns or large sweeps were launched. The new figure is labelled provisional; the meeting deck has not been promoted to a final-ranking claim.

Full aggregate contrasts, provisional figure and input-hash manifest remain in WORK/checkpoint_review_20261105/warm_logan_review. Diagnostic detail and independent arithmetic checks remain in WORK/warm_diagnostics_review_20261105. Compact aggregate tables are copied into `docs/checkpoint_20261105/` for review; person rows remain private.

## Cluster cleanup audit

Local manifest identities verified for cold `b6c464e189ad`, warm `c4c2573bd603` and jam diagnostic `8eb72fa37087`. The local downloads contain 17,935 cold CSVs, 2,800 warm CSVs and nine diagnostic CSVs. All 47 frozen cold source/configuration files match their manifest hashes. A SHA256 inventory of all 22,225 local download files is in WORK/checkpoint_review_20261105/cluster_local_audit/local_download_sha256.csv. This is a local baseline, not proof of a matching independent archive or remote copy.

The saved cluster status was downloaded at 2026-11-05 09:29 UTC (10:29 Paris): cold FOCUS_DONE3360/3360, warm DONE2800/2800, diagnostic DONE9/9, and an empty saved queue. Nonfocus cold work remains deliberately paused. These are saved facts, not a new live queue check.

An SSH attempt reached the MIT host but unattended authentication was denied (`publickey,keyboard-interactive`). No remote commands ran. For a fresh read-only audit, run the helper below in a terminal; it requests the existing MIT password/Duo flow and only publishes `inventory.txt` after SSH succeeds:

```bash
bash docs/checkpoint_20261105/run_cluster_audit.sh
```

It saves `/tmp/lines-cluster-audit-20261105/inventory.txt`. Review that inventory against local receipts before selecting a data archive. Verify archive file counts/hashes and that no jobs/controllers are writing to a candidate folder, then prepare an exact deletion allowlist. **No deletions are approved or performed by this report.** Preserve original ghost benchmarks, paused broad-campaign results, frozen bundles, useful trajectories and private fits. The local44GB chain directory and remote campaign space are separate stores.
