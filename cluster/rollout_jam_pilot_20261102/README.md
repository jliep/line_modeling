# Matched rollout-jam pilot, 2 November 2026

Run from `model-validation` on the Mac:

```bash
python3 cluster/rollout_jam_pilot_20261102/upload_and_start.py
```

Use normal MIT authentication and Duo. No Git commit is needed. The launcher
builds a temporary, self-contained frozen bundle from the existing comprehensive
campaign source. It does not add map copies to the checkout or change the source,
maps, settings, jobs or feeder of that campaign.

The design is nine observed failure map/seeds × rollout L1/L2/L7 × ghost/parking:
54 comparisons. Eighteen verified L1/L2 parking CSVs are included verbatim as
references, so only36 new simulations are submitted. All arms use budget7,
T=.0001, Boltzmann final choice, counted own actions, fixed priority, hard static
occupancy, exact navigation, all-present eligibility, horizon1000 and patience0.

Cases, using one-based CSV runs:

| Map | Runs |
|---|---|
|9esque|2,3|
|new_maybe_1|3|
|new_maybe_6|2|
|no_line_3|4|
|yes_line_B|3|
|yes_line_F|2,3,4|

This is an outcome-selected mechanism study. Its failure percentages and human
fits must not be treated as population estimates or pooled into the full-map
campaign. The question is which changed controls let the same cases finish and
which local deadlocks remain.

The cluster-side controller survives SSH disconnection. For each fresh arm,
`no_line_3` run4 and `yes_line_F` run4 gate the other seven cases. A validated
horizon outcome passes the gate, while a timeout or missing result does not.
Up to four condition arrays, each with concurrency2, can be active. This small
pilot shares the user's normal scheduler limits with the main campaign and may
wait for resources.

L1/L2 initial allocations are4h; L7 is8h. Retryable infrastructure failures get
at most three attempts with longer limits, while other errors block the arm and
remain visible. Allocations are limits, not completion estimates. No Julia
simulation runs on a login node. Valid outputs and queued attempts are never
blindly duplicated; the reused mature controller records and reconciles uncertain
submission outcomes.

The launcher prints the exact remote folder. After reconnecting:

```bash
module load miniforge
cd ~/line-cutting-rollout-jams-20261102/bundle_<printed-prefix>
python3 feeder.py status --brief
tail -n 20 logs/feeder.log
```

Before disconnecting after the first launch, confirm accepted Slurm job IDs and a
fresh controller heartbeat. A `NEEDS_ATTENTION` or blocked condition needs review.
Use `python3 experiment.py status` for arm-by-arm output coverage. Feeder stop
requests stop submission only; they do not cancel Slurm jobs.

Download from the Mac:

```bash
python3 cluster/rollout_jam_pilot_20261102/sync_results.py --logs
```

The launcher and sync receipt is separate from Git; the user handles all commits.
