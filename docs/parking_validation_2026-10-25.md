# Parking and finite-horizon stopping — 25 October 2026

This change follows the frozen `2622435` ghost-behaviour campaign. That campaign
and its downloaded results are retained as a separate reference. Nothing has
been committed or submitted to the cluster by this change.

## Behaviour

The scored outcome remains the first water deposit (`has-filled`). Starting
the following round, deposited actors use a deterministic parking controller
instead of the water-task policy. The controller follows a shortest available
route to the actor's assigned terminal square, respects current occupied cells,
and breaks route ties in up/down/left/right order. It waits and replans when
the target or every route is blocked, then remains still at its target. It
draws no randomness. It is a simple local convention, not a guarantee that
all multi-agent parking configurations are deadlock-free.

The 26 coordinate-goal maps supply actor-specific targets. On `no_line_1` and
`yes_line_7`, actor N is assigned finish N. Source maps and the PDDL domain are
unchanged. All 224 targets are distinct within map, legal and statically
reachable. Parking is separate from the unfinished actor's exact deposit-goal
heuristic; parking distance is never added to its scored objective.

Real movement, private predictions at every nesting level and forward rollouts
use the same controller and the same round-start information. Parking actors
do not see the already executed action prefix. Priority still resolves
competing moves safely. An actor does not fill and park in the same turn.

Runs stop once all actors deposit or after the fixed 1,000-round horizon.
They do not continue solely to finish a parking animation. Earlier deposits
remain successful even when another actor reaches the horizon. Unfinished
actors retain `-1`; this means censored at the recorded termination condition,
not proof of permanent deadlock.

## Configuration and provenance

- `FINISH_BEHAVIOR=park` is the new default when neither mode flag is supplied.
- `FINISH_BEHAVIOR=ghost` reproduces wandering deposited actors.
- `FINISH_BEHAVIOR=zap` removes deposited actors.
- If `FINISH_BEHAVIOR` is absent, explicit legacy `ZAP=false` still selects
  ghost and `ZAP=true` selects removal. Contradictory explicit flags are errors.
- `STUCK_PATIENCE=0` disables the old inactivity stop and is the new default.
  Explicit values at least 2 retain the historical rule for reproduction;
  1, negative and malformed values are rejected.

CSV rows now record `finish_behavior`, `parking_rule`, `termination_reason`
and `rounds_executed`. Trajectories label parking actions and write the final
state plus a termination event, including natural horizon exhaustion. Snapshots
record the actual mode flags and preserve the used source files/maps with
SHA256 hashes, so uncommitted code is distinguishable from its Git parent.

The generic cluster launcher now defaults to patience 0 and the source's
parking mode, accepts `LINES_REPO` to select a checkout, and uses a separate
default result label. Explicit old ZAP flags still request historical modes.
The running heuristic-sweep feeder uses its frozen cluster checkout and is
not updated by these local edits. Always use a new tag for parking results.

For an explicit local check from the repository root:

```bash
FINISH_BEHAVIOR=park ZAP=false STUCK_PATIENCE=0 \
MAPS=no_line_2 RUNS=1 LEVEL=0 DEPTH=1 \
RUN_LABEL=L1h_parking_smoke TRAJECTORY_LEVEL=summary WRITE_SNAPSHOT=true \
julia --project=src -t 1 src/main.jl
```

## Validation

- 19,465 parking checks, including 224 shortest routes and eight independent
  uniform-cost PDDL planning oracles, occupied targets, deterministic ties,
  waiting/replanning, parked absorption and unchanged parent states/RNG.
- Finished actors use the same action in real and imagined execution, including
  nested forecasts and rollout evaluation; newly deposited actors start next
  round, and priority conflicts cannot create overlapping actors.
- 39 stopping-rule checks and 39 configuration compatibility checks.
- 78 actual outer-loop/export checks using isolated test-only transition
  fixtures: horizon censoring, legacy stopping, preserved partial successes,
  all-deposit completion, terminal state dumps and CSV metadata.
- Existing prediction-timing regression: 843 checks pass in explicit ghost
  mode. The receipt distinguishes its source revision from the later terminal
  parking guards and bookkeeping-only integration.

Run the installable tests with the project's Julia 1.10 environment:

```bash
julia --project=src tests/parking.jl
julia --project=src tests/stopping_rules.jl
julia --project=src tests/finish_configuration.jl
julia --project=src tests/stopping_run_loop.jl
FINISH_BEHAVIOR=ghost STUCK_PATIENCE=3 julia --project=src tests/prediction_timing.jl
```

These checks establish controller and bookkeeping correctness. They do not
establish improved human fit, deadlock-free joint parking, or universal
completion. A small production pilot should precede another full sweep.

## Remaining sequence

1. Exact deposit-goal heuristic and prediction-timing correction: complete.
2. Frozen ten-seed/log confirmation: complete; 2,240 valid results. The broad
   L1–L7 plateau replicates; selected five-seed map contrasts weaken on new seeds.
3. Parking and finite-horizon stopping: this implementation, uncommitted.
4. Align rollout final action choice with the heuristic's Boltzmann convention,
   and diagnose remaining rollout failures separately. They are not fixed here.
5. Run isolated parking/rollout controls, then reproduce model correlations and
   human-fit analyses on the corrected version under a new data namespace.
6. Add a representation-budget dimension, as requested: 0–7 directly predicted
   predecessors, separately from nesting depth. Give real and imagined actors
   the same restriction. For heuristic models, budget 0 must be verified to
   reproduce L0; that equivalence need not hold for forward rollout models.
   Decide and document which predecessors are selected and whether the budget
   counts direct forecasts or all distinct actors in a nested reasoning tree.
7. Only then consider bounded temperature/information-noise/order comparisons
   or new stimuli. Do not choose changes merely to worsen L1's fit.
