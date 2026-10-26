# Comprehensive model-validation campaign — 26 October 2026

119 unique conditions × 28 maps × 20 runs = **66,640 simulations**.
The detached cluster feeder completes five runs throughout, then ten, then twenty.
Aliases share observations; they never count as additional replicates.

- L0, heuristic L1–L7, rollout L1–L2.
- Budgets0–7; nearest and immediate-priority-predecessor selection.
- Heuristic budget0 shares L0; full-budget selectors share one condition.
- Rollout budget0 shares one condition across its two nesting levels, but is not L0.
- Parking, all-present budget eligibility, T=.0001, fixed priority, no inactivity stop.
- Exact navigation, static hard crowd walls, native uniform choice when all shallow values are −Inf.
- Matched Boltzmann final choice and action-time accounting; infinite unreachable-tail cost.
- New-L1 heuristic full budget (`H1_b7`) is the reference, not a desired human-fit target.

The first no_line_2/run1 and yes_line_8/run1 outputs gate each condition's expansion.
Unfinished agents in a valid horizon CSV pass that gate. These pilots count toward
the twenty-run target. Run ordering visits all maps before the next seed.

## Start from the Mac

```bash
python3 cluster/comprehensive_20261026/upload_and_start.py
```

Authenticate normally to MIT and Duo. No Git commit or pull is required. The
source is copied into this kit and hashed; later development cannot alter it.
The helper starts a detached feeder on the login node, which only submits jobs.
Simulations run as Slurm tasks, one CPU and initially16GB each. The controller
allows at most400 outstanding user tasks, including unrelated jobs, and at most
24 active condition arrays × four concurrent tasks each. Slurm controls starts.
Check the first accepted batch and first task log before leaving unattended.

The bundle is identified by its manifest SHA; the helper prints its exact remote
folder. The name begins `~/line-cutting-comprehensive-20261026/bundle_`.

## Reconnect and monitor

```bash
module load miniforge
cd ~/line-cutting-comprehensive-20261026/bundle_REPLACE_WITH_PRINTED_ID
python3 feeder.py status --brief
python3 feeder.py status
tail -n 40 logs/feeder.log
squeue -u julien10 -o '%.24i %.20j %.12T %.10M %.10l %R'
```

The status includes heartbeat, seed phase, per-condition coverage, unfinished
runs and blocked infrastructure attempts. A missing CSV is never counted as
a behavioural failure. Timeouts, OOM and node failures receive at most three
automatic attempts with documented larger allocations; other failures block
their condition for inspection. Cancelling a task does not silently resubmit it.
Uncertain submission acceptance is reconciled by a unique job name before any
retry, preventing duplicates after a lost connection.

```bash
python3 feeder.py stop                 # existing Slurm jobs continue
python3 feeder.py start                # resume after disconnect or host eviction
python3 feeder.py retry --cell CELL_ID # authorize another attempt AFTER log review
```

A detached login-node process survives SSH disconnects, but not every host reboot
or administrator cleanup. Check the heartbeat; restart if needed. Its shared
lock prevents two feeders from submitting the same experiment concurrently.
No fixed completion date is promised: queue priority and rollout cost dominate.

## Download

```bash
python3 cluster/comprehensive_20261026/sync_results.py
python3 cluster/comprehensive_20261026/sync_results.py --logs
```

CSV-only downloads are the default. Summary trajectories can be large across
66,640 runs. One global frozen source is retained; per-run source snapshots are
disabled to avoid millions of duplicate files. Each CSV is atomically stamped
with condition, cell, canonical seed and bundle identity. A SQLite index supports
incremental progress checks without rereading every completed CSV each poll.

The scoring plan is frozen in `bundle/SCORING_PLAN.json` before campaign fits.
The default phase5 provides16,660 simulations, phase10 gives33,320, and phase20
gives66,640. All twenty seeds are canonical indices0–19 (CSV runs1–20).

## Validation

The source diagnostics use the actual shallow planning view and native sampler.
Native sampling/RNG, unchanged L0/L1/rollout execution and rollout-zero-budget
equivalence passed2088 checks. The source contains no new crowd/navigation knobs.
New knobs are developed separately and must use another experiment namespace.
Offline tests exercise catalogue/seeds, unique paths, phase gates, idempotence,
quota backoff, accounting delays, source tampering and valid horizon outcomes.

No commit, push, tag, Git identity or attribution change is performed by this kit.


## Build analysis inputs

After a download, build a fresh five-run snapshot (or use `--runs-per-map 10` /20
when ready):

```bash
python3 cluster/comprehensive_20261026/build_analysis.py --runs-per-map 5
```

The export validates condition/settings/source metadata, reports missing/invalid
cells separately, and supplies map scores only when that condition/map has all
requested runs. Horizon CSVs count as observed outcomes, including partial failures.
It writes full-stimulus matrices with the existing subset flags for horizon1000,
horizon500, map-scaled4, complete-case and median sensitivity. It also supplies
failure fractions, observed time among finishers and runtime by condition/map.
Comparisons must use common complete maps and disclose their counts. This helper
does not fit humans or run the joint bootstrap/ordinal comparisons. Historical
results remain separate; aliases are not independent observations or timing tests.
