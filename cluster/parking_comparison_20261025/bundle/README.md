# Parking comparison — 25 October 2026

Five canonical run folders 0–4, all 28 maps, near-zero temperature, fixed order.
The bundle contains exact frozen uncommitted parking sources and file hashes;
it neither uses Git nor updates the old cluster campaign.

## Four arms

1. `L0_park`: corrected route/prediction implementation, L0, parking.
2. `new_L1_park`: corrected shallow L1, parking.
3. `legacy_L1_ghost`: old L1 forecasting rule, wandering ghosts.
4. `legacy_L1_park`: old L1 forecasting rule, parking.

Each arm has 140 simulations. Two additional `L0_ghost_stop0` cells rerun the
failed original L0 controls at yes_line_F/run0 and 9esque/run1. Total: 562
new simulations. All use disabled inactivity stopping and a 1,000-round horizon.

“Legacy L1” means the old progressively observed prediction prefix, with the
same corrected route heuristic as the other arms. It is a deliberately
labelled diagnostic, not an exact reproduction of every poster-era setting.
The override exists only in `experiment_main.jl`, supports shallow LEVEL0 /
DEPTH1 only, and is never added to canonical production source. Deposited
parking actors always use the common round-start parking controller, even
inside legacy forecasts.

Existing completed corrected ghost runs are reusable as controls: disabling
an inactivity rule that never fired changes no actions, RNG calls or deposit
outcomes. Do not rewrite their raw patience-3 metadata. Preserve an explicit
derived-control equivalence note. The two unsuccessful L0 runs need fresh
ghost/0 outcomes because their old stopping reason is unknown. Old L1 gets
fresh ghost/0 controls so route changes are not mixed into its parking contrast.

## Scheduling

There are 140 Slurm array tasks, one per map/run pair. Each task starts four
separate Julia processes sequentially, plus the L0 correction where needed.
Each process still has a cold policy cache and one CPU. This keeps total queued
tasks below the previous 500-job limit and keeps matched arms on the same node.
The script validates complete outputs before skipping them and locks each cell.

The pilot is no_line_2/run0, yes_line_8/run0 and new_maybe_5/run0. Remaining tasks
are submitted with an `afterok` dependency, so they start automatically after
all three pilot tasks exit successfully. Successful model runs may contain
unfinished actors; this does not fail a pilot. A timeout, malformed CSV or
source mismatch does fail it, preventing blind continuation. Pilot results
are included in the final panel rather than rerun.

Default partition: mit_normal; 2 hours/task; main concurrency: 12. Environment
overrides: PARK_PARTITION, PARK_TIME, PARK_CONCURRENCY when calling `submit`.
The grouped task time includes all four processes, so use pilot resource data
to assess the request. If a pilot times out, inspect logs and resume missing
arms with a longer request; completed arms remain validated and skipped.
Dependent jobs blocked by a failed pilot must be cancelled before resubmission.

The scheduler continues after logout; no login-node feeder process is needed.
`python3 experiment.py submit` resumes missing cells without duplicating cells
already covered by active recorded jobs. Valid CSVs with -1 are complete
simulation outcomes; missing or partial CSVs are infrastructure incompleteness.

## Check results

```bash
module load miniforge
python3 experiment.py status
squeue -u "$USER" -o '%.24i %.26j %.12T %.10M %R'
```

`logs/submissions.json` records pilot/main IDs. Standard output/error files live
under logs/. Inspect errors with `tail -n 40 logs/*.err` and task states with
`sacct -X --array -j PILOT_ID,MAIN_ID --format=JobID%24,State,ExitCode,Elapsed`.

The analysis should report unfinished runs/agents, individual deposit times,
both complete-case and horizon-capped welfare, correlations with the same
fixed human panels, and simulation uncertainty. Matching numeric seeds does
not couple later tie-breaking: parking consumes no ghost-policy RNG draws.
No parking benefit, L0 deterioration or human-fit ordering is required for the
experiment to be informative. No rollout models or prediction budgets change.
