# Rollout final choice and action cost — 25 October 2026

The previous implementation used different final choice rules: shallow heuristic
agents sampled a Boltzmann policy, whereas forward-rollout agents maximized their
evaluations, with a separate tie rule. At positive temperature these are different
models, including at very low temperature when candidates tie. This was a
comparability error. Historical results must retain their original settings.

Forward rollout now defaults to `ROLLOUT_CHOICE=boltzmann`, using the same
`SymbolicPlanners.BoltzmannPolicy` implementation, temperature and actor RNG as
shallow choice. Candidate values remain rollout evaluations; the two models can
still disagree because they evaluate different imagined futures. No new random
samples are taken to recompute the final choice's values. Candidate evaluation
itself can still sample other agents' actions.

`EVAL_STEPCOST=true` is now the default. Evaluation counts the focal agent's
actions spent plus its remaining exact planning cost. Previously, ignoring actions
spent made any deposit inside the rollout horizon worth zero: deposit immediately
and wait then deposit could tie. A fixture now checks values of −1 for immediate
deposit and at most −2 after waiting. This correction affects `DEPTH>=2` scoring;
it does not change the shallow route heuristic.

Explicit `ROLLOUT_CHOICE=legacy_argmax EVAL_STEPCOST=false` restores the old
selection/scoring settings; retain the historical `TIEBREAK`, finish, stopping,
source and other settings too when reproducing an older run. `TIEBREAK` applies
only to legacy argmax. Matched choice follows the library's behavior: random ties
at positive temperature and the first maximum at exactly zero temperature.

If every candidate evaluates to −Inf, the existing shallow fallback remains.
NaN and +Inf candidate evaluations are rejected in Boltzmann mode. Decision logs
record the maximum and sampled value separately; a sampled action need not
maximize the values. CSVs, trajectory headers and source snapshots identify the
choice rule. The generic array launcher forwards these settings explicitly.

## Validation

Julia 1.10.10, pinned repository dependencies:

- `tests/rollout_choice.jl`: 226 checks, including native sampler/RNG equality,
  seeded legacy-chooser equality, ties, a sampled inferior action's log, fallback,
  and immediate-versus-delayed deposit.
- At temperature 0.5, 20,000 draws chose the better of values −10 and −11 with
  frequency 0.8788, versus theoretical probability 0.880797.
- Combined source also passes 19,465 parking and 843 prediction-timing checks.
- `tests/rollout_budget_config.jl` checks new defaults and explicit legacy settings.

Run from the repository root:

```bash
julia --project=src tests/rollout_choice.jl
julia --project=src tests/rollout_budget_config.jl
```

The optional historical regression fixture is the archived pre-change source in
`analysis/results/rollout_budget_validation_20261025/before/src`. Set
`LINES_BASELINE_SRC` to another equivalent source directory if needed. Without a
historical fixture, that test group is marked skipped; the other tests still run.

These checks establish selection/scoring behavior, not a successful general
rollout model or improved human fit. The remaining rollout-failure diagnosis,
including failed imagined transitions and unreachable-tail evaluations, remains
open. No new cluster sweep was launched for this change. The frozen parking
comparison bundle `14bd27d9df0f` and its submitted jobs were not modified.
