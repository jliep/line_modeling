# Current-code L1 rollout pilot

Six independent array tasks: ghost and parking for three map/seeds. Both finish
conditions use LEVEL=0, DEPTH=2, PREDICTION_BUDGET=7, TEMPERATURE=.0001,
ROLLOUT_CHOICE=boltzmann, EVAL_STEPCOST=true, STUCK_PATIENCE=0, fixed priority1–8,
FALLBACK_PENALTY=inf, one Julia thread, a 1000-round horizon and summary logs.
`TIEBREAK=first` is recorded but ignored by the Boltzmann final selector.

| Tasks | Map | CSV run | RUN_OFFSET | Seed |
|---|---|---:|---:|---:|
| 0 ghost, 1 park | new_maybe_6 | 50 | 49 | 191284 |
| 2 ghost, 3 park | yes_line_8 | 1 | 0 | 51235 |
| 4 ghost, 5 park | new_maybe_5 | 1 | 0 | 181235 |

The original failing seed is matched to the old `realL1_fixed` case, but its code
is current (corrected routes, common observations, matched choice). The purpose
is to check that failure and expose conspicuous problems before a larger sweep;
one seed per map/condition is not a failure-rate or human-fit estimate.
Ghost and parking arms share a seed, but their later RNG consumption diverges.

Each task starts a separate Julia process with a two-hour Slurm limit, 1 CPU and
16 GB. All six may run concurrently. Ghost/parking are separate tasks so that
one timeout cannot prevent the paired arm from running. Jobs survive disconnect.
A valid horizon CSV with unfinished agents is retained as a completed simulation.
A missing CSV after TIMEOUT or process failure is an unknown simulation outcome.
Use `sacct` for scheduler states; do not treat missing CSVs as model failures.

`experiment.py verify` checks the content-addressed bundle before every run.
`submit` records accepted job IDs, skips active/completed tasks and resubmits only
missing tasks when no corresponding array is active. To retry a timeout after
checking logs, use `python3 experiment.py submit --time 04:00:00`.
No jobs are canceled automatically. Partial CSVs are retained with a .partial
suffix. Settings and source identity are checked before outputs count as complete.

This folder is immutable experiment input. Avoid editing it or updating packages;
create another bundle to change source/settings. Julia uses the copied pinned
Project/Manifest. Each result has a source_bundle_id and a native source snapshot.
The older parking comparison bundle and all old simulation outputs are separate.
