# Launch the nearest-versus-queue budget pilot

From the `model-validation` checkout on the Mac:

```bash
python3 cluster/prediction_budget_pilot_20261026/upload_and_start.py
```

Authenticate with MIT and Duo. The helper freezes/uploads the tested uncommitted
source and submits one 16-task array. No Git commit or pull is required. Existing
parking and rollout experiments are separate. After an accepted job ID appears,
you can disconnect; Slurm continues the jobs.

This is L1 heuristic (`LEVEL=0 DEPTH=1`), parking, temperature .0001, stopping off.
Two maps: `no_line_2` and `yes_line_8`, CSV run1 (seeds21235 and51235). Budgets0/7
are shared endpoints. Budgets1/2/4 each compare nearest and queue selection.
Queue means the n immediately preceding active entries of ORDER, irrespective
of current physical distance. Deposited actors still count while present. This
is an attention-budget variant, not an inferred queue-position detector.

Sixteen independent processes use one CPU, 16GB and a one-hour allocation each;
up to eight can run concurrently on mit_normal. Allocation time is a limit, not
an ETA. This pilot checks behaviour and relative compute cost, not human fit or
reliable failure rates. It has one seed per map/condition.

After reconnecting to MIT:

```bash
module load miniforge
cd ~/line-cutting-budget-pilot-20261026/bundle_bc882bd67a03
python3 experiment.py status
job_ids=$(python3 -c 'import json; print(",".join(r["jobid"] for r in json.load(open("logs/submissions.json"))))')
sacct -X --array -j "$job_ids" --format=JobID%24,State%18,ExitCode,Elapsed
```

A horizon CSV may contain unfinished agents and is retained as a valid model
outcome. A Slurm TIMEOUT or absent CSV is an unknown outcome. After inspecting
logs, `python3 experiment.py submit --time 02:00:00` retries missing inactive
tasks. The submitter skips validated results and recorded active arrays.

Download results and trajectories from the Mac:

```bash
python3 cluster/prediction_budget_pilot_20261026/sync_results.py --logs
```

Downloads are isolated under `data/prediction_budget_pilot_20261026/bc882bd67a03`.
Source metadata records nearest for the shared budget0/7 jobs; their equivalent
queue endpoints are explicitly declared in the manifest, not rewritten as new
observations. Unit/native tests establish that equivalence.

Preparation passed six launcher tests covering canonical seeds, all 16 distinct
paths, source/settings validation, horizon outcomes, independent processes,
idempotent submission/retries and source tampering. The selector, configuration,
budget-regression and prediction-timing suites passed 1613 checks in total.
Five complete native smoke runs validate the shared endpoints, queue behaviour,
CSV/log/config metadata and source snapshot hashes. MIT submission still requires
the user's interactive login. No commits, pushes or attribution changes are made.
