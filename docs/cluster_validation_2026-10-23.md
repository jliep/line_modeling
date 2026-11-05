# Cluster validation of the first two model corrections

23 October 2026. These observations come from the cluster output supplied
by Julien in this chat. The assistant did not log into the cluster or
independently download its raw datasets. Times below are the CSV field
`run_elapsed_seconds`, not queue time or whole Slurm-job elapsed time.

## Checkpoints and shared settings

| Checkpoint | Change |
|---|---|
| `504d9c0` / `pre-corrections-2026-10-22` | Analysis checkpoint with the old model code |
| `d72247a` | Correct deposit-goal route heuristic; prediction timing unchanged |
| `2622435` | Correct information timing in predictions; same corrected route heuristic |

All comparisons used fixed agent order 1 through 8, temperature 0.0001,
`ZAP=false`, `STUCK_PATIENCE=3`, `FALLBACK_PENALTY=inf`,
`EVAL_STEPCOST=false`, `TIEBREAK=first`, canonical map/run seeds, and
summary trajectory logging. Cluster tasks used Julia 1.10.4 and one Julia
thread. Paired CSV comparisons checked that seeds and all recorded
settings matched, excluding outcomes and runtime.

These are diagnostic settings. They should not be confused with every
historical production configuration described in the July `STATUS.md`.

## 1. Route-heuristic correction: L0 controls

Before: `504d9c0`, `LEVEL=0 DEPTH=0`, array `26580577`, checkout
`~/line-cutting-model-baseline`, tag `L0_heur_before_20261022`.
After: `d72247a`, same model settings, array `26580578`, checkout
`~/line-cutting-model-validation`, tag `L0_heur_after_20261022`.

The original panel was six maps times five seeds per version. All 30
baseline cells completed. Seven paired cells were explicitly reviewed in
the conversation; this is not a claim that only seven corrected cells
eventually ran. Additional controls were not required to proceed.

| Map | Run (CSV, 1-based) | Before seconds | After seconds | Same deposit-round vector | Same decision/deposit events |
|---|---:|---:|---:|---|---|
| `no_line_1` | 1 | 394.2 | 37.8 | No | No |
| `no_line_1` | 2 | 380.8 | 28.5 | No | No |
| `no_line_1` | 3 | 279.9 | 21.2 | Yes | Yes |
| `no_line_1` | 4 | 274.6 | 33.8 | Yes | No |
| `no_line_2` | 1 | 83.2 | 12.3 | Yes | Yes |
| `yes_line_7` | 1 | 365.9 | 127.5 | No | No |
| `maybe_6` | 1 | 388.3 | 37.1 | Yes | Yes |

Every agent deposited in both versions of these seven reviewed pairs.
Four pairs had identical completion vectors; three had identical
decision/deposit events. Event comparisons retained `[decision]`,
`[filled]`, and `[zap]` lines; they do not assert byte-identical whole logs.

The final two controls were array tasks `26580578_15` and
`26580578_60`; both reported Slurm `COMPLETED 0:0`. Their whole-job elapsed
times were 146 and 52 seconds respectively, distinct from the CSV times.

| Map, run 1 | Before deposit rounds, agents 1–8 | After deposit rounds, agents 1–8 |
|---|---|---|
| `yes_line_7` | 19, 28, 45, 70, 70, 40, 54, 57 | 19, 26, 39, 54, 57, 36, 46, 66 |
| `maybe_6` | 25, 28, 31, 37, 64, 69, 35, 45 | 25, 28, 31, 37, 64, 69, 35, 45 |

On `yes_line_7`, mean deposit round changed from 47.875 to 42.875.
The first event difference was round 18, agent 2: `up` before versus
`left` after. Runtime was 2.87 times shorter, but behavior also changed.
This map has named finish squares, where the old heuristic included
irrelevant finish travel.

On `maybe_6`, the mean remained 41.75 and all compared events were
identical, with runtime 10.47 times shorter. This is the cleaner full-run
control for improved computation without a changed trajectory. Cluster
hardware variation still prevents treating any one ratio as universal.

The fixed-query local benchmark and independent shortest-path tests are
documented in [heuristic_validation_2026-10-22.md](heuristic_validation_2026-10-22.md).
The speed improvement concerns computer execution, not a general
improvement in simulated completion times or universalization scores.

## 2. Prediction information timing: L1 heuristic controls

Before: `d72247a`, detached checkout `~/line-cutting-L1h-before`, tag
`L1h_prediction_before_20261023`, array `26664254`.
After: `2622435`, detached checkout `~/line-cutting-L1h-after`, tag
`L1h_prediction_after_20261023`, array `26664255`.
Both arms used `LEVEL=0 DEPTH=1`: focal L1 heuristic agents modeling L0
predecessors. Both already contained the corrected route heuristic.

The panel was two maps times two seeds per version: eight simulations,
with array task IDs 0, 1, 60, and 61 in each arm. All eight produced
complete CSVs. All 32 agent instances deposited in each arm. Matching
settings and seeds were verified in all four pairs.

| Map | Run | Before deposit rounds, agents 1–8 | After deposit rounds, agents 1–8 | Before seconds | After seconds |
|---|---:|---|---|---:|---:|
| `no_line_1` | 1 | 21, 19, 23, 20, 22, 26, 30, 27 | 19, 21, 20, 27, 22, 27, 27, 40 | 31.8 | 37.8 |
| `no_line_1` | 2 | 16, 21, 27, 31, 22, 28, 25, 30 | 18, 21, 20, 23, 22, 33, 27, 31 | 27.1 | 26.8 |
| `maybe_6` | 1 | 27, 27, 35, 31, 31, 37, 44, 36 | 25, 27, 36, 31, 31, 32, 40, 39 | 45.2 | 41.0 |
| `maybe_6` | 2 | 24, 28, 34, 32, 29, 30, 33, 39 | 24, 28, 34, 32, 29, 30, 33, 39 | 35.7 | 38.9 |

Completion vectors changed in three of four pairs. Identity of the fourth
vector does not establish identity of its trajectory; its logs were not
compared in this output.

Across the 32 agent observations per arm, the descriptive mean deposit
round was 28.28125 before and 28.375 after. The four paired simulations,
not 32 independent agents, are the experimental units. Total recorded
runtime was 139.8 versus 144.5 seconds. These small, mixed runtime changes
do not establish a computational advantage or regression.

This was a successful initial behavioral sanity check, not a welfare,
universalization-score, human-fit, or rare-failure study. The fix is
justified by the information contract and focused tests, not by requiring
better aggregate completion. See
[prediction_timing_validation_2026-10-23.md](prediction_timing_validation_2026-10-23.md)
for the 1,077 focused checks and rollout scope. A separate installed
native-rollout smoke check passed 29 of 29 checks; no new production
rollout or L2 heuristic panel was part of this cluster comparison.

## Next change: parking, discussed but not implemented

Update, 25 October: parking and finite-horizon stopping are now implemented locally, uncommitted. See [parking_validation_2026-10-25.md](parking_validation_2026-10-25.md). The original proposal below records the decision before implementation.

The accepted direction is to keep first deposit as the scored task
completion, then use a separate simple controller to move deposited
agents to designated parking squares, where they remain present and
still. Parking should replace wandering deposited ghosts; agents should
not disappear. Real execution and imagined predictions/rollouts must use
the same parking convention.

The heuristic correction did not add this controller. It only removed
finish travel from the deposit-goal estimate. The prediction correction
also left ghost behavior and stopping unchanged.

Before implementation, make these details explicit:

- Reuse the agent-specific terminal coordinates already present in 26
  maps. For the two named-finish maps (`no_line_1`, `yes_line_7`), assigning
  agent N to finish N is a proposed convention; the existing domain lets
  any agent complete at any finish.
- Proposed controller: deterministic shortest legal routing, a fixed
  tie order, respect occupied cells, and wait/replan when blocked. Its
  available information must be explicit and common to all model levels.
- Deposit time remains the outcome. Whether to continue solely to show
  all agents parking is a separate simulation/visualization decision;
  parking failure must not overwrite a successful deposit.
- Rollout action-selection comparability and remaining rollout failures
  remain separate deferred work.

A read-only geometry audit of these proposed assignments found eight
distinct targets on each of the 28 maps. All 224 targets are in bounds,
clear of static walls/wells/tanks, and reachable from the corresponding
agent's initial cell when other agents are ignored. These are separate
finish zones, not each agent's starting cell. Two targets initially hold
another agent: agent 3's target at (12,14) on `no_line_C` holds agent 8,
and agent 8's target at (13,12) on `yes_line_D` holds agent 4. The audit
checks static geometry, not deadlock-free multi-agent parking; temporary
occupancy must still be handled by the controller.
