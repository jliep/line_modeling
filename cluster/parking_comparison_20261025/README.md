# Run the parking comparison on MIT

From the `model-validation` repository on the Mac:

```bash
python3 cluster/parking_comparison_20261025/upload_and_start.py
```

Authenticate normally to MIT, including Duo. This uploads an exact hashed
source bundle to a new cluster directory and submits the experiment. No Git
commit or pull is required, and the old heuristic sweep is untouched.

The four groups are L0 parking, corrected L1 parking, old-rule L1 ghosts and
old-rule L1 parking. Each uses all 28 maps and run folders 0–4 (CSV runs 1–5).
Two additional L0 ghost runs resolve the stopping-rule controls. Total: 562
simulations in 140 Slurm tasks. Each model starts in its own Julia process.

The old-rule comparison retains the old prediction information leak while
using the common corrected route heuristic and parking controller. It is
explicitly labelled `legacy_prefix`, rather than presented as an exact
replication of all historical settings. The experiment-only wrapper leaves
canonical production source unchanged.

Three pilot cases run first; the rest are submitted with an `afterok`
dependency and start automatically if those pilot tasks complete successfully.
A model reaching the 1,000-round horizon is a valid outcome and does not fail
the pilot. A process error, invalid CSV or timeout blocks continuation.
Once submission prints both job IDs, you can disconnect.

The command prints the frozen cluster directory. After reconnecting:

```bash
module load miniforge
cd ~/line-cutting-parking-20261025/bundle_14bd27d9df0f
python3 experiment.py status
squeue -u "$USER" -o '%.24i %.26j %.12T %.10M %R'
```

Job IDs are saved in `logs/submissions.json`. Inspect those jobs with `sacct`;
read `logs/*.err` for process failures. If a pilot fails, inspect it before
resuming; cancel dependent jobs that cannot start, then rerun `submit` with an
appropriate `PARK_TIME` if needed. Completed arms are validated and skipped.

Download CSVs from the Mac:

```bash
python3 cluster/parking_comparison_20261025/sync_results.py
```

Add `--logs` to include trajectories. Downloads go into a new
`data/parking_comparison_20261025/<bundle-id>` namespace.

Prepared validation: 915 old-rule comparison checks against the frozen
pre-timing-fix driver (same corrected route helper), including state/RNG
agreement, intentional information differences and common parking information.
Native old-rule ghost and parking smoke simulations complete and validate
their added CSV metadata. Launcher tests cover all 562 cell/arm mappings,
source/settings validation, pilot dependencies, idempotent submission and
four independent subprocesses per ordinary task. These are preparation checks;
cluster submission still requires the user's interactive authentication.

Detailed design and limitations: `bundle/README.md`. In particular, matching
seeds does not preserve identical future tie-breaking after ghosts stop
consuming RNG. Report aggregate effects and unfinished outcomes explicitly.
