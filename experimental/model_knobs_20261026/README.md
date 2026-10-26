# Experimental crowd assumptions and navigation — 26 October 2026

This source is separate from `cluster/comprehensive_20261026/bundle/src`.
It must not replace that frozen source or reuse its result labels. Nothing here
is included in the66,640-simulation reference campaign. Defaults reproduce the
reference model; nondefault settings are new models, not silent bug corrections.

## Settings

| Setting | Values | Meaning |
|---|---|---|
| `CROWD_PLACEMENT` | `static`, `ballistic` | Placement of people not explicitly forecast |
| `OCCUPANCY_COST` | `Inf`, any finite nonnegative p | Extra future route cost per mobile occupied cell |
| `UNREACHABLE_POLICY` | `uniform`, `wait`, `follow` | Recovery when every shallow action value is −Inf |
| `NAVIGATION` | `exact`, `manhattan`, `lookahead:K` | Exact cost or bounded route evaluation |

Thus ballistic placement and soft costs compose. All-present prediction-budget
eligibility and nearest/queue selectors are retained at every nesting level.
Budget0 heuristic shares L0 within a fixed set of new assumptions; ballistic
L0 is a new motion-extrapolation baseline, not the original no-forecast model.

`static / Inf / uniform / exact` retains the original domain, planner and native
choice rule. Experimental settings use an additional domain file containing
belief matrices and previous-position memory. Action preconditions and effects
are identical; the extra fields never permit physical movement through a person.
Every run saves settings, source/maps and hashes in its own new namespace.

### Occupancy

Physical candidate moves obey the hard occupancy in the selected planning view;
real execution still checks the actual world in priority order. Only future route
evaluation can cross a soft occupied cell. Its extra cost is
`max(p, remaining compulsory collection actions)`. Collection phases imply two
or one actions remaining; this is an observable heuristic, not a guarantee of
actual future clearance time. A deposited actor still walking to its target is
mobile. An actor already parked at its target is permanently hard. Real walls,
wells and tanks remain hard. Finite p does not guarantee every route exists.

### Ballistic placement

An unselected actor is extrapolated by one cell in its last observed displacement
direction, if that move is legal in the common observation. With no previous
movement, it stays. No turning or goal inference occurs. Competing extrapolations
resolve in priority order without overlapping. Already parked actors stay.
Selected explicit forecasts are not extrapolated again. Rollout's final tail
uses its already simulated end-of-round positions rather than extrapolating again.

Previous positions update only at completed real or imagined round boundaries.
All imagined decisions in a round share its start-state memory; nested private
forecasts never reveal an executed prefix. Parking itself uses the original
controller. It receives no new navigation or recovery assumption.

### Unreachable states

Uniform retains the installed library's positive-temperature behaviour. Wait
chooses a legal wait, otherwise a legal task action. Follow revalues legal actions
using the same navigation setting with mobile crowd obstacles removed and known
permanent obstacles retained, then applies the usual temperature. If that also
has no route, it waits when legal. Partial collectors cannot wait, so their
available collection action remains legal.

These rules apply to real and imagined shallow decisions. Rollout first falls
back to its shallow planning view when all rollout candidates are −Inf. If that
view has finite values, those values still control its choice; the recovery rule
only applies if that view is also blind. The existing finite rollout-tail penalty
is a separate knob and stays at Inf in the examples here.

### Navigation

Exact evaluates shortest weighted routes in the declared belief geometry; it
does not predict true crowd clearance time. Manhattan uses a wall-blind lower
bound over all well/tank service alternatives, with collection and deposit costs.
It is not a byte-for-byte recreation of the old erroneous heuristic.

Lookahead K searches at most K **own action transitions**, including collection,
with an optimistic straight-line estimate beyond that boundary. K0 is Manhattan.
The candidate action is already applied when its remaining-route evaluation
begins. It does not simulate other agents for K rounds. Nonnegative weighted costs and
Pareto pruning prevent loops from manufacturing a new hopeful frontier forever.
No navigation computation draws randomness. Temperature remains choice noise.

## Run later experiments

From model-validation:

```bash
python3 experimental/model_knobs_20261026/run.py --list-navigation
python3 experimental/model_knobs_20261026/run.py --model L0 --occupancy-cost 2 --maps yes_line_8 --dry-run
python3 experimental/model_knobs_20261026/run.py --model H1 --budget 1 --selection queue --crowd-placement ballistic --occupancy-cost 4 --navigation lookahead:4
python3 experimental/model_knobs_20261026/run.py --model H1 --unreachable-policy wait --maps yes_line_8
```

The wrapper creates a unique settings-based label, retains canonical seed indices
and defaults to separate `data/model_knobs_20261026` outputs. It never submits
cluster jobs. Do not run the entire cross-product before reviewing a small pilot.

## Verification

Run `test_knobs.jl` with the repository's Julia1.10/project environment.
Tests compare default native execution and next RNG draws against the frozen
reference, weighted distances against independent PDDL uniform-cost search,
bounded estimates and large-horizon agreement, physical occupancy, service and
parking distinctions, actual-view recovery and ballistic memory/isolation.
`smoke.jl` exercises ballistic+soft+limited navigation inside a real rollout round.
The core suite passed333 checks, partial-collection coverage15, private-history
isolation23, and existing prediction-timing/budget regressions843/316. A complete
combined native run on no_line_2 deposited8/8 by round32; all14 saved source hashes
and the exported settings were verified. These establish implementation behaviour,
not general success rates or fit to human judgments.

This is an uncommitted experimental implementation. No Git history, authorship,
or ongoing/frozen cluster source is changed.
