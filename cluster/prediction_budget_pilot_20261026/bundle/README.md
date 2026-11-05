# Nearest versus queue prediction-budget pilot

Sixteen independent L1 heuristic simulations. Two map/seeds: no_line_2 CSV run1
(seed21235) and yes_line_8 CSV run1 (seed51235). Each uses parking, LEVEL=0,
DEPTH=1, temperature .0001, budget0/1/2/4/7, fixed priority1–8, stopping disabled
and the 1000-round horizon. No rollout is used in this pilot.

At budgets1,2,4, compare PREDICTION_SELECTION=nearest against queue. Nearest uses
round-start Manhattan distance; queue takes the n immediate predecessors in
ORDER. Both resolve predictions in turn order, share round-start observations,
and apply the same per-node selector inside nested reasoning. Deposited actors
count while present, just as under the existing budget convention. Queue does
not infer or reorder a physical queue from coordinates.

The selectors are identical at budget0 (heuristic L0) and budget7 (all earlier
movers), as checked by states, RNG draws and full native runs. Each endpoint is
therefore run once per map with nearest recorded in its raw metadata. Its queue
equivalent is a declared shared endpoint, not a missing result or relabelled CSV.
The two maps each have eight unique conditions, for 16 total jobs.

These are diagnostic seeds, not enough maps/runs to estimate a reliable failure
rate, human fit, or whether one selection definition is generally better. After
checking validity, compare completion, per-agent deposit times and runtime, then
choose a larger matched-map/seed experiment. Do not pool with old model outputs.

Jobs use one CPU, 16GB and a one-hour limit by default, with up to eight concurrent
tasks. A valid horizon CSV is a finished simulation with unfinished agents; Slurm
TIMEOUT and missing CSVs have unknown simulation outcomes. After checking logs,
`python3 experiment.py submit --time 02:00:00` retries incomplete, inactive tasks.
The submitter skips validated results and active recorded arrays; it cancels no
jobs. The cluster continues after disconnecting.

Source and helpers are frozen and hashed. Verify before each task; use another
bundle to change code or conditions. Results record both prediction_budget and
canonical prediction_selection, plus source_bundle_id and native source hashes.
