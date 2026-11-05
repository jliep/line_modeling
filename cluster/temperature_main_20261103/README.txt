Separate temperature follow-up, 3 November 2026

Default experiment: T=0.2, parking, all28 maps, twenty canonical runs per model.
Models: L0; heuristic L1 nearest-one; full-budget heuristic L1,L2,L7.
There are2,800 new simulations. The feeder first completes five runs throughout,
then ten, then twenty. Pilot gates use no_line_2/run1 and yes_line_8/run1.
A valid horizon result with unfinished agents counts as observed data and passes
the gate. Missing/invalid CSVs and infrastructure failures remain separate.

All Julia source and maps are byte-for-byte copies of the verified cold campaign
b6c464e189ad87fc5a3245882607358bca397f34e66a8c757ff0bd2f7cb68fe6.
Only the experiment harness, temperature and condition catalogue are different.
The actual agents and their imagined agents use the same temperature.
Prediction eligibility remains all-present. Hard static crowd walls, exact
navigation, fixed update order, no inactivity stop and horizon1000 are unchanged.
The baseline scoring plan is retained; alternative caps are analysis choices.

The source bundle and each CSV carry source identity, parent source identity,
condition ID, canonical map/run/seed and temperature profile. Data go into a new
namespace. Neither old results nor running cold-campaign jobs are changed.
The48 compatible T=.2 pilot observations are not reused, keeping independent
controller receipts simple. This duplicates48 simulations, not new independent
seeds. Never pool these duplicate map/seed observations as extra replicates.

Optional T=.1 diagnostic: nine specific baseline failure cases, six for L0 and
three for rollout L1. These were selected before this follow-up, all from the
previous six-map/four-seed pilot. There is no full-map T=.1 sweep by default.
Compare these outcomes with the same cases at .0001/.2/.5. They diagnose escape
from jams and cannot estimate a general failure rate or select human-fit winners.
The selected cases and original baseline-file hashes are frozen in design.json.

After installing this kit as cluster/temperature_main_20261103 in model-validation,
run from that repository on the Mac:

  python3 cluster/temperature_main_20261103/upload_and_start.py --include-t01-jams

This builds and verifies both frozen profiles, authenticates once to MIT/Duo,
uploads them into separate namespaces, and starts detached cluster-side feeders.
The default without --include-t01-jams starts only the five-model T=.2 experiment.
For only the small diagnostic use --profile t01-jams. --upload-only never starts
controllers. --batch-mode requires existing authentication and does not prompt.
The launcher stores per-profile progress of upload/start in last_launch.json.

Initial allocation: one CPU,16GB per simulation, at most four simultaneous tasks
per main condition array. The main controller keeps at most five active arrays.
The diagnostic permits two arrays with two simultaneous tasks each. Both enforce
a100-task user-wide queue cap, including other experiments. Slurm controls starts.
Infrastructure timeouts/OOM/node failures have at most three documented attempts
with larger resources; canceling a task does not blindly resubmit it.

Before disconnecting, confirm a fresh WAITING state and accepted job IDs in the
printed folder's logs/feeder.log. On the cluster, module load miniforge, cd to the
printed profile folder, then use:

  python3 feeder.py status --brief
  tail -n20 logs/feeder.log

Disconnecting does not stop a detached feeder. Host restarts or cleanup can stop
it, so check its heartbeat after reconnecting. In that same folder:

  python3 feeder.py stop     (future submissions stop; Slurm jobs continue)
  python3 feeder.py start    (resume the same frozen experiment)

Download both launched profiles from the Mac with one login:

  python3 cluster/temperature_main_20261103/sync_results.py

Use --logs for trajectories, or --profile main-t02 / t01-jams for one profile.
Downloaded results live under data/temperature_main_20261103/profile/bundleID,
separately from every existing cold/parking/temperature-pilot dataset.

Run offline tests with:
  python3 -m unittest discover -s cluster/temperature_main_20261103 -p test_kit.py

No Git actions, authorship changes, messages to other people or cluster contact
are performed by the builder or offline tests. Only the explicit launcher contacts
MIT and starts controllers. Preparing this kit does not constitute launching it.
