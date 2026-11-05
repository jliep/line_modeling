# Temperature pilot, 2 November 2026

This is a separate frozen experiment using the comprehensive campaign's unchanged Julia source and maps. It leaves the main campaign's stop flag and existing jobs alone. The user handles all commits.

The pilot compares L0 (budget0), heuristic L1 (budget7), and rollout L1 (budget7) at temperatures0.0001,0.2,and0.5. All conditions use parking, the original fixed order, hard static occupancy, exact navigation, Boltzmann action selection, horizon1000 and patience0. The same temperature is used by actual actors and imagined policies. No recovery memory or action-learning penalty is added.

Six maps × four existing canonical seeds × nine arms =216 comparisons:72 verified low-temperature references and144 fresh simulations. Controls are no_line_1 and no_line_2; congestion cases are maybe_6,no_line_3,yes_line_E,andyes_line_F. Because maps were selected partly for observed failures, this diagnoses mechanisms; it cannot estimate representative human fit or overall failure rates.

Report unfinished worlds and agents, per-map paired universalization scores (cap1000 and the existing map-scaled cap), conditional successful-world timing, and execution seconds. Missing outputs remain unknown. All horizons apply equally to late successes and unfinished agents.

The controller gates each fresh arm on no_line_1/run1 and yes_line_F/run4. Valid horizon outputs pass the gate. It runs at most two arrays with one simultaneous task each, checks the user-wide queue cap, preserves submission receipts, and retries infrastructure timeouts/OOM at most three attempts. Initial limits:2h for L0/H1 and4h for rollout; RAM16GB. Source files and reference receipts are hashed. Copied source/maps live only in temporary upload payloads, not in this Git directory.

From model-validation on the Mac:

```bash
python3 cluster/temperature_pilot_20261102/upload_and_start.py
```

The launcher requires MIT authentication, seeds the72 baseline references, uploads a separate bundle and starts its detached cluster-side feeder. After launch, read the printed cluster folder, then `python3 feeder.py status --brief` and `tail -n 10 logs/feeder.log`. Accepted jobs and a fresh heartbeat confirm startup. Disconnecting does not stop the feeder.

Download results separately:

```bash
python3 cluster/temperature_pilot_20261102/sync_results.py
```

Use `--logs` to include trajectory logs. This pilot's results never mix with the main campaign's data namespace. In its own cluster bundle, `python3 feeder.py stop` stops new pilot submissions; existing jobs continue. `python3 feeder.py start` resumes using the saved index and queue receipts.
