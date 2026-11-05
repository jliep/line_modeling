# Missing-depth ordinal fits

The existing 20-job queue and its input snapshot are frozen. This companion
preparation tool adds L3–L7 on all 39 stimuli and on the 20 D-optimal stimuli in
a separate ten-job grid. It does not change simulation code or start sampling.
Together with the existing queue, this covers the eight requested models,
L0–L7.

The next full five-run download must be built into a new analysis snapshot.
Preparation requires complete fit-ready coverage, a verified source receipt,
and five runs per map for every new model. It also requires that the previously
fitted shared models have exactly the same scores and stimulus metadata. A
ten-run analysis must instead use a separate full grid, to avoid mixing Monte
Carlo sample sizes across depths.

```bash
python3 work/ordinal_extension_20261024/prepare_companion_queue.py prepare \
  --base-root work/logan_fits_2622435 \
  --snapshot /ABS/COMPLETE_FIVE_RUN_SNAPSHOT \
  --output work/logan_fits_2622435_missing_depths
```

The same frozen original queue runner can manage the companion configuration.
This guarded start command refuses to overlap the existing queue or a surviving
worker:

```bash
MPLBACKEND=Agg python3 work/ordinal_extension_20261024/prepare_companion_queue.py start \
  --output work/logan_fits_2622435_missing_depths
```

For the full requested replication, a detached watcher can wait until the
predecessor queue finishes, then launch the companion once:

```bash
python3 work/ordinal_extension_20261024/prepare_companion_queue.py start-when-ready \
  --output work/logan_fits_2622435_missing_depths
python3 work/ordinal_extension_20261024/prepare_companion_queue.py watcher-status \
  --output work/logan_fits_2622435_missing_depths
```

The watcher has one lock, a heartbeat, and separate log/state files. It sets
`MPLBACKEND=Agg` for background plotting. It verifies pinned inputs every cycle
and stops on a predecessor runtime failure, changed input, or its own error;
there is no automatic retry loop for failed fits. Closing the terminal is fine,
but computation still requires this computer awake. `stop-watcher --output ...`
prevents a future start; it does not interrupt a running fit. Watcher failure
records and stop requests must be inspected and deliberately reset before a
restart. The existing queue continues to classify diagnostic problems as
`COMPLETE_REVIEW`, rather than treating them as numerical convergence approval.

The simulation repository records the local queue location in
`analysis/results/ordinal_queue_2622435_location.json`. Before downloading data
or computing a new analysis, the meeting wrapper can validate that pointer with
`preflight --pointer ... --runs 5`. The ordinal companion refuses ten-run inputs
before work starts, because its predecessor is frozen at five runs per map.

The following convergence problems apply to the whole reproduction.
The three corrected full-panel fits already have 179–317 divergent draws and
249–303 observations with PSIS Pareto-k above 0.7. They are reproduction outputs,
not a validated model ranking.

The existing model already uses 64-bit JAX and non-centered individual
intercepts and slopes. Further diagnosis should inspect the divergences and
individual-parameter mixing, compare a separately documented lighter-tail prior
sensitivity on the same models, and address unstable PSIS estimates with exact
refits or an explicit held-out validation design. Increasing the number of
simulation runs does not repair posterior sampling or PSIS instability.

The disk guard remains 20 GB. At inspection, 528 GB was free and each saved
full-panel fit used about 3 GB for NetCDF, so the ten added fits fit comfortably
in available space. The analysis is local and needs this computer awake.

Fifteen lifecycle/provenance guard tests pass:

```bash
python3 -m unittest discover -s work/ordinal_extension_20261024 -p 'test_*.py' -v
```
