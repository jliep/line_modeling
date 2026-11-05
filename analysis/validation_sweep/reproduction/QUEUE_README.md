# Local ordinal-analysis queue

The queue runs one fit at a time: four parallel chains, 2,000 warmup iterations
and 2,000 posterior draws per chain, with target acceptance 0.99. The statistical
model and preprocessing come from the existing Logan package. The stricter
sampler tuning is applied to every model in this comparison.

The 20 fits are eight model scores on all 39 stimuli, the same eight on the
20 D-optimal stimuli, then complete-case sensitivities for corrected and old L0
on both stimulus sets. The primary fits use horizon-capped scores. L1, L2 and
historical reference fits remain separate from the original analysis outputs.

Initialize only after the real-runtime smoke check succeeds and the driver is
final. Initialization records hashes; it does not start sampling:

```bash
python3 analysis_queue.py init \
  --logan-repo "$LOGAN_REPO" \
  --anon-data "$LOGAN_REPO/data/anon/crosscultural_may2026" \
  --snapshot "$FIVE_RUN_SNAPSHOT" \
  --driver "$VALIDATION_FIT_DRIVER"
MPLBACKEND=Agg python3 analysis_queue.py start
python3 analysis_queue.py status
tail -n 30 queue.log
```

The default root is this script's folder. An independent queue can use
`python3 analysis_queue.py --root /ABS/NEW-QUEUE ...`. Keep five-run and ten-run
analyses in different queue roots. This queue is configured against the current
fit-ready five-run snapshot, not pending ten-run simulations.

`start` detaches the controller and workers, so closing the terminal or chat
does not interrupt them. **This is local analysis: progress requires this
computer to remain awake.** It is not a cluster job or scheduled cloud task.
No other fit should be launched concurrently by hand without checking available
memory. The queue reserves a 20 GB free-disk margin before each fit.

Each fit gets a new `grid/<job>/attempt_XX/fit/` output directory and separate
logs. The earlier failed L1 fit is preserved. `queue_state.json`, `queue.log`
and each attempt's `fit_status.json` show progress. A controller can be restarted
with `start`; it adopts a surviving locked worker instead of duplicating it.

Always set `MPLBACKEND=Agg` when starting this detached queue. On macOS the
interactive Matplotlib backend can abort when a background worker first plots,
even after sampling and NetCDF saving succeeded. The backend is inherited by
the controller and every worker; this setting does not change sampling or the
statistical model. The pinned queue and fit driver remain unchanged.

The first all-stimulus corrected L1 attempt completed sampling and NetCDF
saving, then hit this plotting failure. Its original failure records remain
preserved. `recover_postprocess.py` reads that saved NetCDF into a separate new
output directory without resampling. `accept_recovered_postprocess.py` checks
the frozen input hashes, saved-NetCDF hash, sample counts and genuine completed
diagnostic outputs before marking only that job `COMPLETE_REVIEW`. Its recovery
certificate and previous queue state are retained beside the recovered output.
The 179 divergent draws remain diagnostic flags; recovery is not convergence
approval.

Runtime errors pause the entire queue and preserve every attempt. Inspect the
failed fit log and repair the cause before explicitly using
`start --retry-failed`. Changed frozen inputs, including the analysis driver,
pause execution; create a new queue root after deliberate source/input changes.
The queue does not retry failed fits automatically.

```bash
python3 analysis_queue.py stop
```

This request lets the current fit finish and prevents the next fit from
starting. A later `start` clears the stop request when no controller is active.

Any divergent draw, population R-hat above 1.01, missing convergence diagnostics
or Pareto-k above 0.7 marks the completed fit for review. The queue continues
other models so one model's difficult geometry does not prevent collecting the
remaining evidence. Completed status alone does not establish a trustworthy
model comparison; diagnostic flags need review before interpreting slopes or
LOO differences.

Run lifecycle tests without MCMC:

```bash
python3 -m unittest discover -s . -p test_analysis_queue.py -v
```
