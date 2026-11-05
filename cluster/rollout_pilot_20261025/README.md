# Launch the six-case rollout pilot on MIT

From the `model-validation` checkout on the Mac:

```bash
python3 cluster/rollout_pilot_20261025/upload_and_start.py
```

Authenticate with your normal MIT login and Duo. The helper uploads the hashed
current source, verifies it remotely and submits one six-task array. No Git
commit/pull is needed. Once the accepted job ID is printed you can disconnect.
This does not update or cancel the running heuristic/parking experiments.

The experiment is current L1 forward rollout (`LEVEL=0 DEPTH=2`), comparing ghost
and parking with prediction budget7, temperature .0001, Boltzmann final choice,
action-cost evaluation on and inactivity stopping off. Each map/seed/finish
condition gets a separate Julia process, one CPU, 16 GB and a two-hour limit.
Up to six can run concurrently; actual start times depend on queue availability.

| Map | CSV run | Seed | Conditions |
|---|---:|---:|---|
| new_maybe_6 | 50 | 191284 | ghost, parking |
| yes_line_8 | 1 | 51235 | ghost, parking |
| new_maybe_5 | 1 | 181235 | ghost, parking |

After reconnecting to MIT:

```bash
module load miniforge
cd ~/line-cutting-rollout-pilot-20261025/bundle_8dad96df271b
python3 experiment.py status
squeue -u "$USER" -o '%.24i %.24j %.12T %.10M %R'
job_ids=$(python3 -c 'import json; print(",".join(r["jobid"] for r in json.load(open("logs/submissions.json"))))')
sacct -X --array -j "$job_ids" --format=JobID%24,State%18,ExitCode,Elapsed
```

Read `logs/*.err` and `logs/*.out` for process problems. A CSV marked `horizon`
is a completed simulation with unfinished agents. A Slurm TIMEOUT/missing CSV is
an unknown outcome. A two-hour allocation is a limit, not an ETA. If a task times
out, check its logs, then retry only the incomplete, inactive tasks with:

```bash
python3 experiment.py submit --time 04:00:00
```

Submission is idempotent while recorded tasks remain active and after results
validate. It does not cancel active jobs. A submit-limit rejection accepts no new
array and can be retried once queue room opens.

Download CSVs and trajectory/Slurm logs from the Mac:

```bash
python3 cluster/rollout_pilot_20261025/sync_results.py --logs
```

Outputs live separately under `data/rollout_pilot_20261025/8dad96df271b`.
The six simulations are a correctness/robustness pilot. They do not estimate
reliable failure rates or human fits. Matching seeds is not matching later RNG
draws once ghost and parking behavior diverge.

Launcher preparation passed eight unit tests covering canonical seeds, exact
settings, complete/horizon/missing outputs, six independent processes, atomic
source metadata, idempotent submission/retries and source-tampering rejection.
The Slurm script passes Bash syntax checks, and the bundle verifies against
all frozen hashes. Actual MIT submission still requires the user's login.
