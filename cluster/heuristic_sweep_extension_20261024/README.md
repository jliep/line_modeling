# Extend the frozen heuristic sweep to ten runs

This kit changes submission control only. Simulation source stays at commit
`2622435`, with parking and ghosts unchanged. No existing Slurm jobs are
cancelled, altered or resubmitted by the upgrade.

The original target is 8 models × 28 maps × 5 runs = 1,120 results.
The extended target is 2,240 results: five additional seeds per map/model.
Existing results and in-flight attempts count toward that target.

## Scheduling

All original 1,120 CSVs must validate before any additional seed is submitted.
A result containing unfinished agents (`-1`) is valid data and satisfies that
gate. A missing CSV after a terminal infrastructure failure blocks its model
and needs review; the controller does not silently retry it. An unresolved
first-five failure therefore also holds the extension gate.

After that gate, the feeder favors models with fewer completed results, with
a rotating tie break. Additional seed6 visits all 28 maps before seed7, then
seed8,9,10. It retains one active batch per model, a 400-task user queue soft
cap, adaptive batches up to25, and a five-minute poll. The cap includes the
user's unrelated jobs. These are submission preferences; Slurm controls
actual execution order and start times.

The detached feeder can continue after SSH disconnects. Its state remains in
the original `logs/feeder_20261023` directory; restarting retains receipts,
failed-attempt protection, quota backoff and the ten-run target. A login-node
restart or process eviction can stop it; inspect the heartbeat after reconnecting.

## Stable IDs and outputs

The old array IDs0–139 retain their original meaning. IDs140–279 add the
second block of five runs:

```text
block = cell //140
map_index = (cell %140) //5
global_run_index = (cell %5) +5*block
```

Boundary IDs139,140,279 map respectively to `yes_line_F_run4`,
`no_line_1_run5`, `yes_line_F_run9`. CSV run numbers are one based, so the
extension records run6–10, with canonical seed
`1234 +10000*(map_index+1) +global_run_index+1`.

Both blocks use the existing frozen model tags and different global-run
directories. New submissions use a separate home-directory batch launcher.
Old pending jobs retain Slurm's original script copies. Unique cell IDs
avoid ambiguities between old and new accounting receipts. A per-result
lock protects new tasks against accidental duplicates.

## Upgrade on the cluster

From the Mac, this single command copies the kit and performs the cluster
upgrade through the normal SSH/MFA connection:

```sh
python3 cluster/heuristic_sweep_extension_20261024/upload_and_start.py
```

This assumes the kit has been installed under the repository's `cluster/`
directory. It may ask for authentication for both rsync and SSH. It does not
change SSH configuration, store passwords, or submit until the cluster-side
source and state checks pass.

Copy this entire kit to a directory in the cluster home folder. Then:

```sh
module load miniforge
python3 "$HOME/heuristic_sweep_extension_20261024/upgrade_to_10_20261024.py"
python3 "$HOME/heuristic_sweep_feeder_20261023.py" status
python3 "$HOME/check_heuristic_sweep_20261023.py"
```

The upgrader verifies the kit hashes and frozen source, requests the old
feeder to stop, and waits for its daemon lock. It also holds the shared
submission lock. It then backs up the old scripts, state and ledgers under
`logs/feeder_upgrade_backups/`, atomically installs the new scripts, records
`logs/sweep_target_20261024.json`, and starts the updated feeder detached.
No simulation source files are installed or edited.

If the old feeder is busy for longer than 60 seconds, the command stops
before replacing scripts; wait and rerun it. A manual submission in progress
also prevents installation. Do not cancel Slurm jobs to upgrade. If startup
reports `NEEDS_ATTENTION`, inspect the specific error before disconnecting.

To inspect later:

```sh
module load miniforge
python3 "$HOME/heuristic_sweep_feeder_20261023.py" status
python3 "$HOME/check_heuristic_sweep_20261023.py"
squeue -u julien10 -o '%.28i %.18j %.12T %.10M %.10l %R'
tail -n 40 "$HOME/line-cutting-heuristic-sweep/logs/feeder_20261023/feeder.log"
```

If the feeder stopped because its host/process went away, and its last state
contains no unresolved failure, restart explicitly at the persisted target:

```sh
python3 "$HOME/heuristic_sweep_feeder_20261023.py" start --runs-per-map 10
```

Starting with the old default five-run target is refused after the upgrade.
Do not run a second independent feeder for the extension.

## Analysis isolation

Keep the existing five-run snapshots and downloaded inputs. Download all ten
runs into a separate local directory, and use the separate ten-run dataset
configuration when building a new immutable analysis snapshot. The cluster
source receipt alone does not establish run coverage; the ten-run target
receipt and per-map coverage should accompany the extended analysis.

## Offline verification

Tests use fake Git/Slurm/Julia commands, never the cluster or simulations:

```sh
python3 -m unittest discover -s heuristic_sweep_extension_20261024 -p 'test_*.py' -v
```

They cover original-cell compatibility, extension boundaries and seeds,
valid unfinished results, global first-five gate, active-job preservation,
fair refill, quota handling, accounting ambiguity, failure blocking,
detached start/stop, hash validation and transactional installation locks.
