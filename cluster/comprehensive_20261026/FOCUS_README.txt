Focused continuation of the frozen 26 October campaign — 2 November 2026

Six active conditions:
  L0
  H1_b7                 heuristic L1, full budget
  H2_b7                 heuristic L2, full budget
  H7_b7                 heuristic L7, full budget
  H1_b1_nearest          heuristic L1, one closest earlier mover
  H1_b1_queue            heuristic L1, immediate earlier mover in priority order

The feeder first obtains the first five canonical runs on all 28 maps for all
six conditions, then ten, then twenty. These targets are 840, 1,680, and 3,360
valid CSVs. A valid simulation with unfinished agents still counts as an observed
result. Missing CSVs and infrastructure failures remain distinct.

All other conditions are paused, not deleted. Existing results are retained.
Switching stops the original submission controller and waits for its shared lock.
Only pending tasks belonging to this campaign and outside the six-condition target
are canceled. Exact array task IDs must match the saved submission receipt.
Tasks already running are left to finish, even outside the new target. The state
filter on cancellation also protects a task that starts after the queue snapshot.
Other experiments, including the temperature and coordination pilots, are untouched.

No simulation source, map, seed, condition definition, scoring rule, source hash,
worker, original feeder, Git history, or result is changed. This is a new scheduling
add-on under logs/control, sharing the original database and per-cell locks.
The original 66,640-cell catalogue remains the provenance denominator. Focused
coverage is reported separately; already collected inactive conditions do not count
toward the six-condition target.

From model-validation on the Mac, use:
  python3 cluster/comprehensive_20261026/refocus_campaign.py --apply

MIT/Duo authentication is required. Omitting --apply prints a live preview without
stopping the feeder or canceling jobs. The two add-on scripts are uploaded to the
existing remote bundle's logs/control directory. Use --target-runs 5 or 10 if you
want an earlier endpoint; the default is the agreed balanced 5 -> 10 -> 20.

After reconnecting to the cluster:
  module load miniforge
  cd ~/line-cutting-comprehensive-20261026/bundle_b6c464e189ad
  python3 logs/control/focus_feeder.py --root . status --brief
  tail -n 20 logs/feeder.log

Resume this focused campaign with:
  python3 logs/control/focus_feeder.py --root . start

Stop future focused submissions while leaving Slurm jobs running with:
  python3 logs/control/focus_feeder.py --root . stop

Use the focused start command after switching. The original feeder.py start would
attempt the original broad catalogue; it does not understand the new focus policy.
Previously canceled tasks would then need explicit inspection and retry approval.

Switch receipts and exact canceled-task plans are saved under logs/control.
If switching cannot verify ownership or cannot acquire the old feeder's lock, it
fails closed. If a cancellation fails, the feeder remains stopped and the receipt
shows the attempted changes. No controller is force-killed by a host-local PID.

The original sync_results.py download remains compatible. Its global count includes
all historical collected cells; the focused status has separate progress totals.
