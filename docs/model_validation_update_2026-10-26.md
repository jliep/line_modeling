# Model-validation update — 26 October 2026

The reference campaign is frozen under `cluster/comprehensive_20261026`, bundle
`b6c464e189ad87fc5a3245882607358bca397f34e66a8c757ff0bd2f7cb68fe6`.
It contains119 unique conditions ×28maps ×20canonical runs =66,640 simulations,
with global five/ten/twenty-run stages and per-condition pilot gates. Scope:
L0, heuristic L1–L7, rollout L1–L2, budgets0–7, nearest and immediate-predecessor
selectors. Shared endpoints have explicit aliases. New full-budget L1 heuristic
`H1_b7` is the reference, not a fitting target.

The user explicitly retained all-present prediction eligibility. Deposited actors
can still move while parking. Parking, T=.0001, shared observations, matched
Boltzmann final choice, exact navigation and native uniform unreachable behaviour
remain fixed. No finite rollout-tail penalty arm or ghost rerun was added.

Actual-view L0/HEUR diagnostics and shallow-fallback diagnostics now retain best
value, gap, available/tied counts and a blind flag without changing native draws.
Validation:2088 source checks;11 launcher/controller tests; native full-run result
11,15,22,18,18,10,19,12 on no_line_2/run1 and176 diagnostic lines. Controller
outputs, retries and source hashes are explicit; horizon failure and infrastructure
failure are distinct. The source is retained once to avoid per-run duplicate files.

Launch requires the user's MIT/Duo authentication. The assistant's BatchMode SSH
attempt was rejected for missing authentication and submitted no jobs. Check the
remote feeder heartbeat/job receipts for actual subsequent launch status. The
Mac can disconnect after the cluster-side detached feeder starts; a login-node
restart/eviction can still require resuming it. No completion date is guaranteed.

The pre-fit scoring declaration is `bundle/SCORING_PLAN.json`: primary horizon1000
plus completion rates; horizon500, map-scaled min(1000,4×line max), median and
conditional complete-case sensitivities. Joint human/run resampling and the
separate failure-fraction predictor remain analysis tasks; ordinal folds/statistics
must be fixed before campaign fitting. `build_analysis.py` exports coverage and
strict-complete-map score matrices for full/subset analyses. It performs no fits.

New assumptions are implemented separately in `experimental/model_knobs_20261026`:
static/ballistic placement × hard/finite occupancy, uniform/wait/follow recovery,
and exact/manhattan/limited-action-horizon navigation. Defaults preserve reference
behaviour. Real physical preconditions are identical; additional domain fields
carry belief costs/history only. Selected forecasts are not extrapolated twice;
real and imagined histories update only at round boundaries. Parked actors remain
hard, deposited moving actors remain mobile, compulsory collection supplies an
observable delay floor. Partial collectors never receive an illegal wait.

Experimental validation:333 core checks,15 partial-phase checks,23 private-history
checks and843/316 existing prediction regressions. The combined ballistic+soft+
lookahead4, queue-budget1 H1 smoke deposited8/8 by32 rounds and verified all14
source-snapshot hashes. These are implementation checks, not general failure
rates or evidence of improved human fit. No experimental cross-product launched.

The original live `src/`, old datasets and frozen earlier bundles were not changed
by this work. No commits, tags, pushes, authorship or Git history changes were made.
