# Blocked movement audit

The standard sweep sync intentionally downloads CSVs only. To inspect the
existing corrected L1 trajectory logs, run on the Mac from model-validation:

```bash
bash analysis/validation_sweep/fetch_trajectory_logs.sh L1h
```

This reads existing logs from the cluster and preserves them separately under
`data/validation_sweep_2622435/trajectory_logs/`. It does not submit jobs or edit
the source. SSH/MFA works the same way as the CSV download. Other supported
arguments are L0 and L2h through L7h.

Then audit the new L1 logs into a fresh output folder:

```bash
.venv/bin/python analysis/validation_sweep/audit_trajectories.py \
  --root data/validation_sweep_2622435/trajectory_logs/L1h_ghost_2622435_20261023 \
  --out analysis/results/validation_2622435/new_L1_collision_audit \
  --runs 1,2,3,4,5 --model new_L1h
```

Use a new output name when refreshing; previous audit results are preserved.
For the historical matched-five comparison, use
`--root data/simulations/L1h_ghost --model old_L1h_first5` and a distinct output.

Summary trajectories record chosen actions and round-start positions. The
auditor reconstructs each action's actual outcome from the next round's
positions, using priority order to determine whether its destination was
occupied at execution. A final state dump supplies terminal outcomes when
present. Missing terminal outcomes are explicitly censored, not counted as
blocked movements. Wait actions and unexplained rejected moves are separate.

Counts are split before deposit and after deposit (wandering ghosts), and
reported by agent, run and map. Before-deposit rejection rates are the primary
efficiency diagnostic; ghost movement does not change that ghost's recorded
deposit time, though it can obstruct other agents.

These logs do not contain private forecasts. They measure blocked actual
movement, not prediction errors. A separate native-policy trace in the task
workspace verified the predicted-L0 / actual-L1 mismatch without altering the
production driver or its RNG behavior.
