# Prediction budget — 25 October 2026

`PREDICTION_BUDGET=0..7` controls how many earlier movers an agent directly
forecasts before choosing an action. The default, 7, keeps the existing full
predecessor prediction behavior. This parameter is separate from reasoning level
and forward simulation depth.

At each decision, select at most the budget's number of earlier active movers.
`PREDICTION_SELECTION=nearest` (default) selects by Manhattan distance from the
common round-start observation. Distance ties favor earlier turn priority.
`PREDICTION_SELECTION=queue` selects the immediately preceding entries of `ORDER`,
regardless of physical distance. For example, actor8 with budget2 selects actors6
and7 in the default priority order. This means priority neighbours, not a moving
physical queue inferred from current coordinates. Resolve predictions in turn order,
not distance order. Unselected actors stay at their observed positions in that
agent's planning view. Selection neither samples an RNG nor uses the already
executed prefix of the real round. Deposited actors count if selected; predicted
parking remains governed by the shared parking rule.

Each nested imagined agent uses the same budget and selection rule, from the same common
observation, with its own location and predecessors. This is a **per-node limit
on direct forecasts**, not a global limit on all actors represented anywhere in
the reasoning tree. A root's unselected actor can appear inside another actor's
private forecast; that private forecast is not copied into the root's view.
For example, with budget 1 and actor 4 modeling actor 3 as L1, actor 3 can privately
predict actor 2. Actor 4 still directly updates only actor 3's position.

For heuristic models (`DEPTH=1`), budget 0 is exactly L0, at any nesting level:
others are walls at observed positions, and the native Boltzmann sampler/RNG is
unchanged. `DEPTH=0` remains the original L0 setting. Budget 7 preserves the
pre-budget shallow states, policy inputs and random draws. Lower budgets can
create more mistaken predictions; equal completion vectors are not guaranteed.

For `DEPTH>=2`, the same limit applies to predecessor predictions inside each
actor's decision, but forward simulation still includes all physical agents.
Budget 0 therefore does **not** turn forward rollout into L0 or cap its total
representation at zero actors. That would require a separate model design.

CSV rows and trajectory headers save `prediction_budget` and the canonical rule:
`nearest_predecessors_manhattan_v1` or `immediate_predecessors_order_v1`.
Both canonical names are also accepted as environment values. Unknown rules fail
at startup. Source snapshots include
both helpers and their SHA-256 hashes. Use distinct `RUN_LABEL`/`TAG` values for
each budget: the array launcher's existing completion check is keyed by output
path, so reusing a tag does not create another condition.

## Validation

- `tests/prediction_budget.jl`: 316 checks, including independently computed
  nearest-agent selection with reordered priorities, nested private views, no
  selection RNG/state mutation, and zero/full-budget regression checks.
- All 28 maps are checked with instrumented policies, including a deposited
  predecessor. Native policies are also checked on four maps. Comparisons include
  resulting states and the next RNG draw, not just completion scores.
- Complete native runs on `no_line_2`, seed 21235, parking unchanged:

| Condition | Deposit rounds for agents 1–8 |
|---|---|
| L0 | 13, 17, 24, 21, 19, 10, 20, 12 |
| L6 heuristic, budget 0 | 13, 17, 24, 21, 19, 10, 20, 12 |
| Pre-budget L1 heuristic | 11, 15, 22, 18, 18, 10, 19, 12 |
| L1 heuristic, budget 7 | 11, 15, 22, 18, 18, 10, 19, 12 |

All four runs deposited 8/8. The native source snapshot was also verified against
every saved hash. These are correctness checks, not an estimate of budget effects
on behavior, runtime or fit to people.

Run from the repository root:

```bash
julia --project=src tests/prediction_budget.jl
julia --project=src tests/parking.jl
julia --project=src tests/prediction_timing.jl
```

Historical full-budget regression checks use the archived pre-budget source at
`analysis/results/rollout_budget_validation_20261025/rollout_src`; alternatively set
`LINES_BUDGET_BASELINE_SRC`. Without that fixture, historical comparisons are
marked skipped; zero-budget and selection checks remain available.

## 26 October: alternative selection and short pilot

Both selection rules give the same model at budget0 (L0 for heuristics) and
budget7 (all predecessors). Changing the selector at intermediate budgets changes
which agents are forecast, not the number, forecasting level, observation timing,
or action rule. The default nearest implementation preserves previous states and
RNG draws. Queue selection also applies at every nested reasoning node.

The short L1 heuristic pilot is prepared in `cluster/prediction_budget_pilot_20261026`:
parking, temperature .0001, stopping off; `no_line_2` and `yes_line_8`, CSV run1;
budgets0,1,2,4,7. Intermediate budgets compare nearest/queue. Endpoints run once
per map, with their equivalent queue endpoint explicitly shared: 16 simulations.
This checks behaviour and compute cost, not human fit or reliable failure rates.

The selector suite checks priority permutations, direct/nested divergence,
private-forecast isolation, unchanged nearest behaviour, endpoint state/RNG
equivalence and native policies. The configuration suite checks aliases/defaults.
Full-run native smoke results and source metadata checks are saved with the
selector-validation receipt. No remote pilot is submitted until user authentication.

Current ghost-model results and the frozen
parking comparison remain separate from these new conditions. Implementation,
tests and documentation are uncommitted, with separate review patches for the
rollout-choice/action-cost change and the prediction-budget change.
