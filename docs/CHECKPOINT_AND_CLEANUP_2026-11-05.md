# Checkpoint and cleanup plan — 5 November 2026

## Later review update — 5 November 2026

The reviewed checkpoint is now in `docs/CHECKPOINT_REVIEW_2026-11-05.md`, with exact staging lists in `docs/checkpoint_20261105/` and the promoted November analysis source at `analysis/validation_sweep/reproduction/november_20261105/`. The lists preserve the small historical source fixtures needed by regression tests while excluding chains, raw participant records and simulation downloads. All 148 selected Python tests, 23,490 Julia checks and 58 isolated fixture checks passed. Julien still handles every staging/commit/push step; none was performed by the agent.

The direct warm-L1 comparisons and convergence review are complete as exploratory short-fit results. No final ranking or longer reruns were claimed. Live cluster authentication is still required; the new read-only helper publishes `/tmp/lines-cluster-audit-20261105/inventory.txt` only after SSH succeeds. No deletion allowlist or independent archive verification exists. The original plan below remains historical context; use the newer report and exact lists for checkpointing.

## What is and is not done

No staging, commits, pushes, tags, cluster cancellation or deletion was performed while preparing this plan. Julien performs Git mutations. Current branch is `model-validation`, HEAD `f43013d`. Frozen campaign and experimental-knob commits already exist; preserve them.

The root simulation additions, cluster tooling, analysis pipeline and recent documentation remain uncommitted. They should be checkpointed by purpose, not all in one commit. Suggested groups below require reviewing the staged diff before each commit. They are not a claim that the current root source matches a frozen campaign byte for byte.

## Commit sequence

1. **Root simulation and tests:** `src/main.jl`, `src/utils.jl`, new `src/parking.jl`, `src/prediction_budget.jl`, `src/rollout_choice.jl`, `src/stopping_rules.jl`; related explicit parking/budget/choice/stopping tests; matching validation docs and `cluster/run_array.sbatch`. Suggested message: `Checkpoint validated parking, prediction budgets and rollout choice`. Before committing, compare with the frozen production bundle and run the relevant tests; retain diagnostic differences explicitly. Do not modify the frozen source to make this comparison pass.
2. **Campaign orchestration:** read-only sync, focus feeder/refocus helpers, experiment kits and controller tests. Suggested message: `Preserve focused campaigns and temperature experiment tools`. Stage source/README/test files deliberately. Small launch/source receipts may be useful provenance, but review paths and contents; do not indiscriminately add generated directories.
3. **Analysis and handoff:** `analysis/validation_sweep` source/config/tests, current context and this checklist. Suggested message: `Checkpoint model comparison pipeline and November handoff`. First preserve the latest analysis drivers from WORK with documented paths/manifests; these are not all yet in the repository. Avoid presenting old October scripts as sufficient to regenerate November results. Curated aggregate figures/tables can be a separate small report commit if desired.

For each group, Julien should use explicit filenames, then inspect `git diff --cached --stat` and `git diff --cached` before committing. Do not use `git add .` or `git add -A` here. Do not add AI author/coauthor trailers.

## Files that belong outside ordinary Git

Approximately44 GB is under `analysis/results/meeting_2622435_n5/20261024T190437381011Z`, primarily `samples.nc` and `sampling_checkpoint.npz` for earlier ordinal fits. This is not new source code. Other generated results and downloaded simulation folders are untracked as well. Existing `.gitignore` excludes `data/simulations` but does not cover these new namespaces.

Keep raw simulation CSVs, trajectories needed for audits, frozen bundles, manifests, source receipts and fitted chains/checkpoints in a verified data archive. Preserve participant data according to the existing access arrangement. Keep code, compact aggregate tables, diagnostics and provenance in the repository. Agree the generated-directory ignore rules when checkpointing; do not delete chains just because figures already exist. Check archive readability and hashes before removing any duplicate.

WORK is `/Users/lie-panis/.codex/.chatgpt-projects/g-p-6ab62868d15c81918e565a534858937c/work`. In particular, retain `full_update_20261105`, `logan_comparison_20261103`, `sydney_deck_update_20261105`, and `sydney_deck_cache_note_20261105`. Starting a new chat does not require deleting these folders.

## Cluster audit before cleanup

The latest saved snapshot (5Nov09:29UTC) reports cold focus complete3360/3360, warm complete2800/2800, T=.1 jam diagnostic complete9/9 and no queued jobs. This is not a fresh remote audit. The old broad catalogue is intentionally paused; remaining catalogue cells are not a reason to restart it.

From the repository on the Mac, a read-only inventory can be collected with:

```bash
mkdir -p /tmp/lines-cluster-audit-20261105
ssh julien10@orcd-login.mit.edu 'bash -s' \
  < cluster/housekeeping_20261105/audit_cluster.sh \
  | tee /tmp/lines-cluster-audit-20261105/inventory.txt
```

MIT password/Duo will be requested. The script prints account queue entries, project folder sizes, source/launch receipt locations, and controller status files. It does not cancel jobs, kill feeders, copy results or delete files. Queue output may include unrelated projects: do not treat them as line-cutting cleanup targets.

Then, in order:

1. Compare inventory with local downloads and source receipts; refresh with `python3 cluster/comprehensive_20261026/sync_all_active.py` if needed.
2. Confirm no jobs/controller is writing to a candidate folder. Do not infer this only from an old heartbeat or use a remote-host PID on a different login node.
3. Archive selected completed campaign folders outside Git, including source/maps/configuration, raw CSVs, useful logs, submission receipts and controller history. Verify copied file counts and hashes. Store archive and verification manifest in a known location.
4. Only then remove specifically identified redundant generated copies or obsolete temporary files. Preserve original ghost benchmarks and the paused broad campaign's already collected results. No deletion allowlist has been approved/prepared yet.

Space is not known to be urgent: the previously pasted account quota was around9GB/200GB. The local44GB fit directory and the cluster data are different stores; cleaning one does not clean the other. Never remove `~/line-cutting-*` wholesale or touch unrelated research folders.

## Fresh-chat prompt

“Continue Lines in model-validation. Read docs/CONTEXT_2026-11-05.md and AGENTS.md first. The focused cold and T=.2 campaigns are complete. Start by reviewing the completed warm Logan ordinal fits and their convergence warnings; compute direct participant-paired comparisons against warm L1 before updating the ordinal figures. Then help checkpoint the uncommitted work and audit cluster cleanup. I make all commits/pushes. Preserve frozen bundles, raw results, private data and WORK analysis drivers.”
