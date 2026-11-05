# Prediction information timing correction

23 October 2026. This change follows the deposit-goal heuristic checkpoint
`d72247a`. It changes the canonical `src/main.jl` prediction functions and
adds `tests/prediction_timing.jl`. It was committed separately as
`2622435`. The paired cluster L1 heuristic results are recorded in
[cluster_validation_2026-10-23.md](cluster_validation_2026-10-23.md).

## Defect and correction

Actual agents choose from the common round-start snapshot, with their
actions resolved in priority order. Previously, imagined agents were
offered the progressively updated execution state. Modeled L0 agents
could therefore react to earlier imagined moves that actual L0 agents
could not observe. Nested models could also advance an already-advanced
prefix again, and later rollout agents could react to the focal agent's
candidate action as if they had observed it.

`predict_step` now receives the round-start snapshot separately from its
`execution_state` keyword. A modeled agent chooses from the snapshot
(with private lower-level predictions when appropriate), then applies
only its own chosen action to the execution state. All first-round
predictions in `build_planning_state_d1` and `evaluate_action` share the
initial snapshot. Each later `simulate_round` uses its own fresh
round-start snapshot. Action resolution remains in priority order.

Private lower-level forecasts start from the same snapshot as the agent
making them. They do not inherit a prefix already advanced by an outer
simulation. This also prevents an imagined predecessor from collecting
multiple water phases within a single round of private prediction.

Higher-level agents still use predictions of others when choosing.
Correcting the information rule does not eliminate the intended
level-k mismatch: actual L1 opponents may act differently from an L0
model of those opponents.

## Model-level interpretation

The model names below follow the actual functions and named model table.
The historical top-of-file `LEVEL` prose is inconsistent with that
mapping and should not be used to infer an extra level of reasoning.

| Focal model | Configuration | Its model of each predecessor |
|---|---|---|
| L0 | `LEVEL=0 DEPTH=0` | No predicted actions; original positions are walls |
| L1 heuristic | `LEVEL=0 DEPTH=1` | L0 |
| L2 heuristic | `LEVEL=1 DEPTH=1` | L1 heuristic, which models its predecessors as L0 |
| L3 heuristic | `LEVEL=2 DEPTH=1` | L2 heuristic, then L1, then L0 |

Every nonzero focal level represents all predecessors, not only the last
one or two people. Level limits nesting of reasoning, not the number of
people represented or a literal distance in the queue.

For focal agent 3 at L1, the modeled agents 1 and 2 both choose as L0
from the common initial snapshot. Their intentions are resolved in
priority order, and focal 3 then uses those predicted positions. Agent
3 still makes predictions; it has not been reduced to L0. Previously,
modeled agent 2 was handed the outer model's already-updated positions.

At focal L2, agent 3 models agent 2 as L1. That modeled agent 2 privately
predicts agent 1 as L0. With unique deterministic choices, this can
reproduce the old L1 forecast for this early focal position. It does not
establish equivalence for later focal agents or under random ties.

At focal agent 4, L2 models agent 3 as L1, so that modeled agent 3 models
agent 2 as L0. The longer chain
`4(L3) -> 3(L2) -> 2(L1) -> 1(L0)` requires focal L3. Agent 4 is therefore
already a possible divergence between corrected L2 and the old L1
sequential forecast. Agent 5 introduces no new exception: an L2 agent 5
still models all four predecessors as L1, each with its own L0 forecasts.

Low temperature suppresses sampling of strictly worse actions. It does
not eliminate differences between L0 and L1 planning views, or random
choice among exactly tied actions. Separate private forecasts sample
their own actions; they are not handed the focal agent's forecast draws
or the later real execution's random choices.

For rollout, nesting and future time remain separate: `LEVEL` controls
the modeled policies, while `DEPTH` controls simulated rounds
(`DEPTH=2` evaluates one full round, `DEPTH=3` two). First-round later
agents do not observe the candidate action being tested. The candidate
still affects physical execution and the next round's snapshot. Later
rounds continue with the configured modeled policy, including the focal
agent's continuation; they do not rerun the full rollout chooser at
every simulated decision. The final rollout argmax is unchanged.

## Scope

The actual `simulation_step`, route heuristic, domain, maps, agent goals,
temperature, RNG interface, rollout final selector, ghost behavior,
removal implementation and stopping rule are unchanged. The standalone
root `main.jl` legacy copy is unchanged; use the canonical entry point
`julia --project=src -t 1 src/main.jl`.

No shared real-world future random draws are supplied to predictions.
Seeded tests couple two diagnostic executions only to check that an
imagined policy obeys the same rule as the actual policy it models.
Production forecasts retain their own sampling calls.

## Validation

**1,077 / 1,077 checks passed** with the optional frozen pre-fix driver
enabled in the pinned Julia 1.10.10 environment.

The focused suite covers:

- A controlled queue where L0 agents 2 and 3 must see their predecessors'
  original occupied cells, even after those predecessors move.
- Priority-based collision resolution after intentions have been formed.
- Private models through level 3, including reversed and nonconsecutive
  agent orders, without advancing an actor's own state twice.
- Both earlier and later rollout agents, with different focal candidates,
  checking that the candidates do not become observations in round 1.
- A fresh snapshot for subsequent imagined rounds.
- Water collection phase progression within private models.
- Native Boltzmann L0 imagined rounds against a separate intention-then-
  execution oracle on all 28 maps, with three seeds per map.
- Native modeled L1 against actual shallow L1 on six maps, and modeled
  L2 against actual shallow L2 on three maps, with forward, reversed and
  nonconsecutive orders and two seeds per case.
- An optional frozen-driver regression on all 28 maps, comparing actual
  L0 states and subsequent RNG draws for two rounds with both empty
  agents and deposited ghosts. The same frozen driver reproduces the
  original information leak and doubly advanced prefix.

The tests compare states and RNG draws, not just completion summaries.
They do not run or overwrite production datasets and do not establish
effects on welfare, human fit, or the frequency of long-run jams.

## Reproduction

From the `model-validation` repository root:

```bash
julia --project=src tests/prediction_timing.jl
```

The normal suite needs no Git access or historical checkout. To include
the optional pre-fix L0 comparison, first save the driver from the
heuristic checkpoint and provide its path:

```bash
git show d72247a:src/main.jl > /tmp/lines_prediction_before.jl
LINES_PREDICTION_BASELINE=/tmp/lines_prediction_before.jl \
  julia --project=src tests/prediction_timing.jl
```

`LINES_TARGET_SRC` can point the tests at an isolated source copy. During
development, the pinned Julia 1.10.10 environment was loaded offline with
startup and compiled modules disabled. Session receipts and the frozen
driver are in the task's `work/prediction_fix/outputs` and `baseline`
directories.

The cluster route-only checkout was kept on `d72247a` while its queued
L0 controls depended on it. The separate before/after prediction
worktrees were pinned to `d72247a` and `2622435`. Four L1 heuristic pairs
produced complete results, all agents deposited, and three completion
vectors changed. This is an initial sanity check, not evidence of better
universalization scores or human fit. The separate installed native
rollout smoke check passed 29 of 29 checks. No production rollout panel
was rerun as part of the L1 heuristic comparison.
