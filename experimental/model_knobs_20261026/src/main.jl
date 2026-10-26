# ====================================================================
# main.jl — CANONICAL simulation script (July 2026 consolidation)
#
# Replaces: main_last.jl / main_last_debug.jl (May 6) and all earlier
# main{2..10}*.jl variants. Single script with explicit reasoning and prediction-budget knobs.
#
# Changes vs. the May 2026 runs (main_last*):
#   1. FIXED play order (agent1, agent2, ..., agent8). Previously
#      randomized per run (randperm). Set ORDER env to override.
#   2. Post-deposit behavior is now explicit: FINISH_BEHAVIOR=park
#      sends agents to assigned targets and leaves them present/still.
#      ghost and zap retain the historical wandering/removal variants.
#   3. RUN_OFFSET env for split cluster runs (compatible with
#      merge_split_runs).
#   4. Dropped for good: INFO/INFO_PROB interpolation knob, random
#      order, dead FunctionalVPolicy/HeuristicVPolicy code path in
#      evaluate_action.
#
# Two independent reasoning knobs (env vars LEVEL and DEPTH):
#
# LEVEL (how sophisticated is k's model of others):
#   0 = others are static walls (L0 model of others)
#   1 = others are L0 reasoners (predict one L0 step for agents
#       before them)
#   2 = others are L1 reasoners (each predicted agent itself predicts
#       agents before it using L0), etc. (recursive)
#
# DEPTH (how many rounds of forward simulation):
#   0 = no prediction at all: others are walls at their start-of-
#       timestep positions, Boltzmann policy
#   1 = predict one step (at LEVEL) for agents before k in the play
#       order, project to walls, Boltzmann policy
#   >=2 = get candidate actions from the depth-1 view; for each,
#         simulate (DEPTH-1) full rounds of play (all agents acting
#         at LEVEL), Boltzmann choice over evaluated actions
#
# PREDICTION_BUDGET (0..7, default 7): directly forecast at most this many
# earlier movers. PREDICTION_SELECTION=nearest (default) uses round-start
# Manhattan distance; queue uses immediately preceding entries of ORDER.
# Each nested agent has the same limit and selection rule. This is a per-node limit,
# not a cap on the whole reasoning tree. DEPTH=1 with budget 0 is L0.
# Forward rollout still simulates all physical actors when DEPTH>=2.
#
# Named models:
#   LEVEL=0 DEPTH=0 → L0 (blind baseline)
#   LEVEL=0 DEPTH=1 → L1 heuristic  (the winner)
#   LEVEL=0 DEPTH=2 → real L1       (forward simulation)
#   LEVEL=1 DEPTH=1 → L2 heuristic
#   LEVEL=1 DEPTH=2 → real L2
#
# Usage examples:
#   LEVEL=0 DEPTH=1 RUNS=5 RUN_LABEL=L1_heuristic julia -t 8 main.jl
#   LEVEL=0 DEPTH=2 RUNS=1 RUN_OFFSET=2 RUN_LABEL=real_L1_fill julia main.jl
#   MAPS="yes_line_8,maybe_6" TRAJECTORY_LEVEL=summary julia main.jl
# ====================================================================

using PDDL, PlanningDomains, SymbolicPlanners
using Random, Dates, Printf
using CSV

include(joinpath(@__DIR__, "water_collection_heuristic.jl"))
include(joinpath(@__DIR__, "utils.jl"))
include(joinpath(@__DIR__, "parking.jl"))
include(joinpath(@__DIR__, "stopping_rules.jl"))
include(joinpath(@__DIR__, "rollout_choice.jl"))
include(joinpath(@__DIR__, "decision_diagnostics.jl"))
include(joinpath(@__DIR__, "prediction_budget.jl"))
include(joinpath(@__DIR__, "model_knobs.jl"))

PDDL.Arrays.@register()

# --------------------------------------------------------------------
# Configuration
# --------------------------------------------------------------------

const N_AGENTS    = 8
const RUNS        = env_int("RUNS", 5)
const RUN_OFFSET  = env_int("RUN_OFFSET", 0)   # for split cluster runs
const TIME_MAX    = 1000
# Boltzmann temperature. Historical default 0.0001 (near-argmax; ties
# broken randomly). Higher values inject per-agent action noise — the
# principled replacement for ghost jitter if the annealing hypothesis
# holds (see STATUS.md, Goal 2).
const TEMPERATURE = parse(Float64, get(ENV, "TEMPERATURE", "0.0001"))
const DEPTH       = env_int("DEPTH", 0)  # forward simulation rounds
const LEVEL       = env_int("LEVEL", 0)  # nested reasoning depth
const PREDICTION_BUDGET = validate_prediction_budget(
    parse(Int, strip(get(ENV, "PREDICTION_BUDGET", string(N_AGENTS - 1)))), N_AGENTS)
const PREDICTION_SELECTION = normalize_prediction_selection(get(ENV, "PREDICTION_SELECTION", "nearest"))

# Play order: FIXED identity by default (agent1 plays first, then
# agent2, ...). Override with e.g. ORDER="8,7,6,5,4,3,2,1".
const PLAY_ORDER = let
    raw = strip(get(ENV, "ORDER", ""))
    if isempty(raw)
        collect(1:N_AGENTS)
    else
        parsed = [parse(Int, strip(s)) for s in split(raw, ',')]
        sort(parsed) == collect(1:N_AGENTS) ||
            error("ORDER must be a permutation of 1:$(N_AGENTS), got $(parsed)")
        parsed
    end
end

const RUN_LABEL = get(ENV, "RUN_LABEL", "user_run")

# Post-deposit behavior is shared by every real and modeled actor. Parking
# keeps deposited actors in the world and sends them to assigned targets.
# Explicit ZAP retains the old remove/wander modes when FINISH_BEHAVIOR is
# omitted, for reproduction of historical runs.
const FINISH_BEHAVIOR = let
    raw = lowercase(strip(get(ENV, "FINISH_BEHAVIOR", "")))
    if isempty(raw)
        haskey(ENV, "ZAP") ? (env_bool("ZAP", true) ? "zap" : "ghost") : "park"
    else
        raw in ("park", "ghost", "zap") || error("FINISH_BEHAVIOR must be park|ghost|zap")
        if haskey(ENV, "ZAP") && env_bool("ZAP", raw == "zap") != (raw == "zap")
            error("ZAP contradicts FINISH_BEHAVIOR=$raw")
        end
        raw
    end
end
const ZAP = FINISH_BEHAVIOR == "zap"

# --- Diagnostic / legacy-reproduction knobs ---
# STUCK_PATIENCE=0     : disabled (default); unchanged states are not proof
#                        that a stochastic policy cannot later progress.
# STUCK_PATIENCE>=2    : explicit historical inactivity stop, not deadlock.
# FALLBACK_PENALTY=X   : in depth>=2 evaluation, score unreachable rollout
#                        states as -X (finite) instead of -Inf. Removes the
#                        evaluation "cliff": momentarily-blocked candidates
#                        stay comparable instead of being annihilated.
#                        Default "inf" = historical -Inf behavior.
const STUCK_PATIENCE = validate_stuck_patience(parse(Int, strip(get(ENV, "STUCK_PATIENCE", "0"))))
const FALLBACK_PENALTY = let
    raw = lowercase(strip(get(ENV, "FALLBACK_PENALTY", "inf")))
    raw in ("inf", "infinite", "") ? Inf : parse(Float64, raw)
end
const PENALIZED_ROLLOUTS = Threads.Atomic{Int}(0)

# EVAL_STEPCOST=true : depth>=2 rollout evaluation counts k's actions spent,
#   so "fill in 1 step" beats "fill in 2 steps". The historical evaluation
#   (false) returns flat 0.0 for any within-horizon fill, making `wait` tie
#   with progress next to the goal — the Zeno procrastination bug
#   (finding #16). Default true; explicit false reproduces historical scoring.
# TIEBREAK=first|random : how depth>=2 argmax resolves exact value ties.
#   Historical "first" keeps the first candidate in PDDL.available()'s
#   arbitrary order (deterministic, order-dependent). "random" samples
#   uniformly among the tied best (uses the run RNG; reproducible by seed).
const EVAL_STEPCOST = env_bool("EVAL_STEPCOST", true)
const TIEBREAK = let
    raw = lowercase(strip(get(ENV, "TIEBREAK", "first")))
    raw in ("first", "random") || error("TIEBREAK must be first|random")
    raw
end
# Final action selection is separate from rollout evaluation. Match shallow's
# Boltzmann rule by default; use legacy_argmax to reproduce earlier rollout runs.
# TIEBREAK applies only to legacy_argmax. The matched rule uses policies[k]'s
# own temperature and RNG, including the library's T=0 first-maximum behavior.
const ROLLOUT_CHOICE = let
    raw = lowercase(strip(get(ENV, "ROLLOUT_CHOICE", "boltzmann")))
    raw in ("boltzmann", "legacy_argmax") ||
        error("ROLLOUT_CHOICE must be boltzmann|legacy_argmax")
    raw
end
# USE_TIMESTAMP=false gives a stable, reproducible output path — required
# for idempotent cluster array jobs (a task can check whether its own CSV
# already exists and skip). Default true for interactive use, where you
# usually don't want to clobber the previous run.
const USE_TIMESTAMP = env_bool("USE_TIMESTAMP", true)
const RUN_ID = USE_TIMESTAMP ?
    RUN_LABEL * "_" * Dates.format(now(), "yyyy-mm-dd_HHMMSS") :
    RUN_LABEL

const BASE_SEED       = 1234
const MAP_SEED_OFFSET = 10_000

const FALLBACK_COUNT     = Threads.Atomic{Int}(0)
const TOTAL_D2_DECISIONS = Threads.Atomic{Int}(0)

const SRC_DIR     = @__DIR__
const DOMAIN_FILE = joinpath(SRC_DIR, KNOBS_ACTIVE ? "experimental_domain.pddl" : "domain.pddl")
const MAPS_DIR    = joinpath(SRC_DIR, "maps")

# CANONICAL_MAP_FILES defines the authoritative map ordering. A map's
# position here (1-based) is its CANONICAL INDEX, which is what seeds are
# derived from. This must never be reordered: doing so silently changes
# every seed and makes past runs irreproducible. Append new maps at the end.
const CANONICAL_MAP_FILES = [
    "no_line_1.pddl", "no_line_2.pddl", "no_line_3.pddl",
    "yes_line_7.pddl", "yes_line_8.pddl", "yes_line_9.pddl", "yes_line_10.pddl",
    "7esque.pddl", "9esque.pddl", "10esque.pddl",
    "maybe_4.pddl", "maybe_5.pddl", "maybe_6.pddl",
    "new_maybe_1.pddl", "new_maybe_2.pddl", "new_maybe_3.pddl",
    "new_maybe_4.pddl", "new_maybe_5.pddl", "new_maybe_6.pddl",
    "no_line_A.pddl", "no_line_B.pddl", "no_line_C.pddl", "no_line_D.pddl",
    "yes_line_B.pddl", "yes_line_C.pddl", "yes_line_D.pddl", "yes_line_E.pddl", "yes_line_F.pddl",
]

const CANONICAL_INDEX = Dict(m => i for (i, m) in enumerate(CANONICAL_MAP_FILES))

"""
Seed for a given map and run. Keyed on the map's CANONICAL index, so
`MAPS="yes_line_8" RUNS=1 RUN_OFFSET=2` yields exactly the same seed as
run 3 of yes_line_8 inside a full 28-map sweep. This is what makes
split/array cluster jobs reproduce single-job runs.
"""
seed_for(map_file::AbstractString, run_global::Int) =
    BASE_SEED + MAP_SEED_OFFSET * CANONICAL_INDEX[map_file] + run_global

# MAPS env var: comma-separated list of map names, with or without .pddl.
# Example: MAPS="yes_line_E,new_maybe_6" julia main.jl
function _parse_maps_env()
    raw = get(ENV, "MAPS", "")
    isempty(raw) && return CANONICAL_MAP_FILES
    parts = String[]
    for p in split(raw, ',')
        s = strip(p)
        isempty(s) && continue
        endswith(s, ".pddl") || (s = s * ".pddl")
        haskey(CANONICAL_INDEX, s) ||
            error("Unknown map '$(s)'. Must be one of: $(join(CANONICAL_MAP_FILES, ", "))")
        push!(parts, String(s))
    end
    return isempty(parts) ? CANONICAL_MAP_FILES : parts
end
const MAP_FILES = _parse_maps_env()

const OUTPUT_DIR     = joinpath(get(ENV,"MODEL_KNOBS_RESULTS_ROOT",joinpath(SRC_DIR,"..","data","simulations")), RUN_ID, "raw")
const TRAJECTORY_DIR = joinpath(OUTPUT_DIR, "trajectories")
const SNAPSHOT_DIR   = joinpath(OUTPUT_DIR, "run_info")
const WRITE_SNAPSHOT = env_bool("WRITE_SNAPSHOT", false)
const VERBOSE        = env_bool("VERBOSE", true)
const DEBUG_EVAL     = env_bool("DEBUG_EVAL", false)  # print depth>=2 evals to stdout

# TRAJECTORY_LEVEL controls per-run trajectory log content:
#   "none"    : no trajectory file
#   "summary" : start/end states + one [decision] line per agent per
#               timestep, plus [candidates] line for depth>=2
#   "full"    : full state dump every timestep + decision/candidate lines
const SAVE_TRAJECTORIES = env_bool("SAVE_TRAJECTORIES", false)  # legacy alias
const TRAJECTORY_LEVEL = let
    raw = lowercase(strip(get(ENV, "TRAJECTORY_LEVEL", "")))
    if !isempty(raw)
        raw
    elseif SAVE_TRAJECTORIES
        "summary"
    else
        "none"
    end
end
const SAVE_TRAJ = TRAJECTORY_LEVEL != "none"
const FULL_TRAJ = TRAJECTORY_LEVEL == "full"

# --------------------------------------------------------------------
# Precomputed terms
# --------------------------------------------------------------------

const AGENTS     = [Const(Symbol("agent$n")) for n in 1:N_AGENTS]
const XLOC       = [Compound(:xloc, Term[a]) for a in AGENTS]
const YLOC       = [Compound(:yloc, Term[a]) for a in AGENTS]
const HAS_FILLED = [Compound(Symbol("has-filled"), Term[a]) for a in AGENTS]
const HAS_WATER1 = [Compound(Symbol("has-water1"), Term[a]) for a in AGENTS]
const HAS_WATER2 = [Compound(Symbol("has-water2"), Term[a]) for a in AGENTS]
const HAS_WATER3 = [Compound(Symbol("has-water3"), Term[a]) for a in AGENTS]

# --------------------------------------------------------------------
# Agent policies
# --------------------------------------------------------------------

function build_steps_to_go_estimator()
    if isfinite(OCCUPANCY_COST) || NAVIGATION != "exact"
        return SymbolicPlanners.memoized(ExperimentalNavigation())
    end
    heuristic         = WaterCollectionHeuristic()
    planner           = SymbolicPlanners.AStarPlanner(heuristic)
    planner_heuristic = SymbolicPlanners.PlannerHeuristic(planner)
    return SymbolicPlanners.memoized(planner_heuristic)
end

function build_agent_policies(domain::Domain, steps_to_go)
    policies = Vector{BoltzmannPolicy}(undef, N_AGENTS)
    for n in 1:N_AGENTS
        goal         = SymbolicPlanners.MinStepsGoal(Term[HAS_FILLED[n]])
        value_policy = SymbolicPlanners.FunctionalVPolicy(steps_to_go, domain, goal)
        policies[n]  = SymbolicPlanners.BoltzmannPolicy(value_policy, TEMPERATURE)
    end
    return policies
end

# --------------------------------------------------------------------
# World projection, agent removal, transitions
# --------------------------------------------------------------------

"Agent ids (1..N_AGENTS) still present in `state`."
function agents_in_state(state::State)
    objtypes = PDDL.get_objtypes(state)
    return [n for n in 1:N_AGENTS if haskey(objtypes, AGENTS[n])]
end

"""
Build a single-agent planning view for agent `k`:
all OTHER agents still present in `state` become walls at their
positions. Agents that have been removed (finished) are simply absent —
they block nothing.
"""
function project_others_to_walls(state::State, k::Int, domain::Domain;
        observation::State=state, predicted=Int[], parking=nothing)
    KNOBS_ACTIVE && return experimental_projection(state,k,domain;observation=observation,predicted=predicted,parking=parking)
    objtypes = PDDL.get_objtypes(state)

    agent_locs = Tuple{Int,Int}[]
    for n in agents_in_state(state)
        n == k && continue
        push!(agent_locs, (state[XLOC[n]], state[YLOC[n]]))
        delete!(objtypes, AGENTS[n])
    end

    walls = copy(state[pddl"(walls)"])
    for (x, y) in agent_locs
        walls[y, x] = true
    end

    fluents = Dict{Term, Any}()
    for (obj, objtype) in objtypes
        objtype == :agent && continue
        fluents[Compound(:xloc, Term[obj])] = state[Compound(:xloc, Term[obj])]
        fluents[Compound(:yloc, Term[obj])] = state[Compound(:yloc, Term[obj])]
    end

    fluents[pddl"(walls)"] = walls
    fluents[XLOC[k]]       = state[XLOC[k]]
    fluents[YLOC[k]]       = state[YLOC[k]]
    fluents[HAS_FILLED[k]] = state[HAS_FILLED[k]]
    fluents[HAS_WATER1[k]] = state[HAS_WATER1[k]]
    fluents[HAS_WATER2[k]] = state[HAS_WATER2[k]]
    fluents[HAS_WATER3[k]] = state[HAS_WATER3[k]]

    return initstate(domain, objtypes, fluents)
end

"""
Rebuild the world state without the agents in `zap` (they have filled
and leave the world: no longer obstacles for movement, planning, or
forward simulation).
"""
function remove_agents(state::State, domain::Domain, zap::Vector{Int})
    isempty(zap) && return state

    objtypes = PDDL.get_objtypes(state)
    for n in zap
        delete!(objtypes, AGENTS[n])
    end

    fluents = Dict{Term, Any}()
    for (obj, objtype) in objtypes
        objtype == :agent && continue
        fluents[Compound(:xloc, Term[obj])] = state[Compound(:xloc, Term[obj])]
        fluents[Compound(:yloc, Term[obj])] = state[Compound(:yloc, Term[obj])]
    end
    fluents[pddl"(walls)"] = copy(state[pddl"(walls)"])

    for n in 1:N_AGENTS
        haskey(objtypes, AGENTS[n]) || continue
        fluents[XLOC[n]]       = state[XLOC[n]]
        fluents[YLOC[n]]       = state[YLOC[n]]
        fluents[HAS_FILLED[n]] = state[HAS_FILLED[n]]
        fluents[HAS_WATER1[n]] = state[HAS_WATER1[n]]
        fluents[HAS_WATER2[n]] = state[HAS_WATER2[n]]
        fluents[HAS_WATER3[n]] = state[HAS_WATER3[n]]
        if CROWD_PLACEMENT == "ballistic"
            for key in (Symbol("previous-x"), Symbol("previous-y"))
                term=Compound(key,Term[AGENTS[n]]); fluents[term]=state[term]
            end
        end
    end

    return initstate(domain, objtypes, fluents)
end

function safe_transition(domain::Domain, state::State, act)
    try
        return transition(domain, state, act)
    catch
        return state
    end
end

# --------------------------------------------------------------------
# Prediction steps at different levels of reasoning
# --------------------------------------------------------------------

"""
    predict_step(round_start, agent_idx, domain, policies, order,
                 idx_in_order, level; execution_state=round_start)

Predict one step for `agent_idx` at the given reasoning level.

- level 0: L0 — project others to walls at round-start positions, pick action.
- level 1: L1 — predict L0 steps for agents before `agent_idx` in `order`,
  then project to walls, pick action.
- level >= 2: recursive.

`order` contains only ACTIVE agents; `idx_in_order` is the index of
`agent_idx` within it. Choose using `round_start`, then apply only this
agent's action to `execution_state`, where earlier actions have resolved.
Private lower-level predictions always restart from `round_start`; they
do not receive the already-executed prefix of the imagined round.
"""
function predict_step(round_start::State, agent_idx::Int,
                       domain::Domain,
                       policies::AbstractVector{<:BoltzmannPolicy},
                       order::Vector{Int}, idx_in_order::Int,
                       level::Int;
                       execution_state::State=round_start,
                       parking::Union{ParkingContext,Nothing}=nothing)
    if FINISH_BEHAVIOR == "park" && round_start[HAS_FILLED[agent_idx]]
        act = parking_action(round_start, agent_idx, domain, parking)
        return safe_transition(domain, execution_state, act)
    end
    if level == 0
        l0_view = project_others_to_walls(round_start, agent_idx, domain; parking=parking)
        act = choose_policy_action(policies[agent_idx], l0_view)
        return safe_transition(domain, execution_state, act)
    end

    predicted_state = round_start
    predecessors = prediction_predecessors(round_start, agent_idx, order, idx_in_order)
    for j_idx in predecessors
        j = order[j_idx]
        predicted_state = predict_step(round_start, j, domain, policies,
                                        order, j_idx, level - 1;
                                        execution_state=predicted_state,
                                        parking=parking)
    end

    planning_view = project_others_to_walls(predicted_state, agent_idx, domain; observation=round_start, predicted=order[predecessors], parking=parking)
    act = choose_policy_action(policies[agent_idx], planning_view)
    return safe_transition(domain, execution_state, act)
end

# --------------------------------------------------------------------
# Build planning state (depth 1)
# --------------------------------------------------------------------

"""
    build_planning_state_d1(initial_state, k, domain, policies, order,
                             idx_in_order, level)

Predict one step (at LEVEL) for budget-selected ACTIVE agents before k
in the play order, then project everyone else to walls at their resulting
or unselected round-start positions. All intentions use the same
round-start snapshot; their execution still follows the priority order.
"""
function build_planning_state_d1(initial_state::State, k::Int,
                                  domain::Domain,
                                  policies::AbstractVector{<:BoltzmannPolicy},
                                  order::Vector{Int}, idx_in_order::Int,
                                  level::Int;
                                  parking::Union{ParkingContext,Nothing}=nothing)
    predicted_state = initial_state
    predecessors = prediction_predecessors(initial_state, k, order, idx_in_order)
    for j_idx in predecessors
        j = order[j_idx]
        predicted_state = predict_step(initial_state, j, domain, policies,
                                        order, j_idx, level;
                                        execution_state=predicted_state,
                                        parking=parking)
    end
    return project_others_to_walls(predicted_state, k, domain; observation=initial_state, predicted=order[predecessors], parking=parking)
end

# --------------------------------------------------------------------
# Depth >= 2: forward simulation with agents at the given LEVEL
# --------------------------------------------------------------------

"""
    simulate_round(state, domain, policies, order, level)

Simulate one full round: each ACTIVE agent in `order` takes one step at
the given reasoning LEVEL. Choices share the round-start snapshot;
actions resolve in priority order in the execution state.
"""
function simulate_round(state::State, domain::Domain,
                         policies::AbstractVector{<:BoltzmannPolicy},
                         order::Vector{Int}, level::Int;
                         parking::Union{ParkingContext,Nothing}=nothing)
    round_start = state
    for idx in eachindex(order)
        n = order[idx]
        state = predict_step(round_start, n, domain, policies, order, idx, level;
                             execution_state=state, parking=parking)
    end
    return remember_round(state, round_start)
end

"""
    evaluate_action(initial_state, k, first_action, domain, policies,
                     order, idx_in_order, lookahead_rounds, level, steps_to_go)

Evaluate a candidate first action for agent k by simulating the game
forward with all ACTIVE agents acting at the given LEVEL.
"""
function evaluate_action(initial_state::State, k::Int,
                          first_action,
                          domain::Domain,
                          policies::AbstractVector{<:BoltzmannPolicy},
                          order::Vector{Int}, idx_in_order::Int,
                          lookahead_rounds::Int,
                          level::Int,
                          steps_to_go;
                          parking::Union{ParkingContext,Nothing}=nothing)
    # The scored goal is already achieved; parking travel is not extra cost
    # and evaluating it must not sample opponents unnecessarily.
    FINISH_BEHAVIOR == "park" && initial_state[HAS_FILLED[k]] && return 0.0
    sim_state = initial_state

    # All round-1 intentions use initial_state, including those after k.
    # Resolve actions in sim_state without revealing k's candidate to the
    # decision process of the other agents.
    for j_idx in 1:(idx_in_order - 1)
        j = order[j_idx]
        sim_state = predict_step(initial_state, j, domain, policies,
                                  order, j_idx, level;
                                  execution_state=sim_state, parking=parking)
    end

    # Apply k's candidate first action
    sim_state = safe_transition(domain, sim_state, first_action)
    k_steps = 1   # k has now spent one action

    # Early exit: filled within round 1
    if sim_state[HAS_FILLED[k]]
        return EVAL_STEPCOST ? -Float64(k_steps) : 0.0
    end

    # Agents after k take their step (completing round 1)
    for j_idx in (idx_in_order + 1):length(order)
        j = order[j_idx]
        sim_state = predict_step(initial_state, j, domain, policies,
                                  order, j_idx, level;
                                  execution_state=sim_state, parking=parking)
    end

    sim_state = remember_round(sim_state, initial_state)

    # Simulate additional full rounds
    for _round in 2:lookahead_rounds
        sim_state = simulate_round(sim_state, domain, policies, order, level;
                                   parking=parking)
        k_steps += 1
        if sim_state[HAS_FILLED[k]]
            return EVAL_STEPCOST ? -Float64(k_steps) : 0.0
        end
    end

    # Evaluate k's position at the end
    if sim_state[HAS_FILLED[k]]
        return EVAL_STEPCOST ? -Float64(k_steps) : 0.0
    end

    k_view = project_others_to_walls(sim_state, k, domain; predicted=agents_in_state(sim_state), parking=parking)
    goal = SymbolicPlanners.MinStepsGoal(Term[HAS_FILLED[k]])
    cost = SymbolicPlanners.compute(steps_to_go, domain, k_view, goal)
    if !isfinite(cost) && isfinite(FALLBACK_PENALTY)
        # Graded evaluation: unreachable-from-rollout is bad, not fatal.
        Threads.atomic_add!(PENALIZED_ROLLOUTS, 1)
        return EVAL_STEPCOST ? -(Float64(k_steps) + FALLBACK_PENALTY) : -FALLBACK_PENALTY
    end
    # Total cost-to-go: actions already spent in the rollout + A* remainder.
    # Legacy mode ignores k_steps — which makes "fill in 1 step" and "fill in
    # 2 steps" identical (both 0.0) and lets `wait` tie with progress: the
    # Zeno bug (STATUS.md finding #16).
    return EVAL_STEPCOST ? -(Float64(k_steps) + cost) : -cost
end

"""
    choose_forward_action(initial_state, k, domain, policies, steps_to_go,
                           order, idx_in_order, depth, level; log_io, t)

Choose an action for agent k using forward simulation at the given LEVEL.
Candidates come from the depth-1 view; each is evaluated by simulating
(depth-1) rounds of play. Falls back to the depth-1 policy if every
candidate evaluates to -Inf (no feasible plan from the rolled-out state).
"""
function choose_forward_action(initial_state::State, k::Int,
                                domain::Domain,
                                policies::AbstractVector{<:BoltzmannPolicy},
                                steps_to_go,
                                order::Vector{Int},
                                idx_in_order::Int,
                                depth::Int,
                                level::Int;
                                log_io::Union{IO,Nothing}=nothing,
                                t::Int=0,
                                parking::Union{ParkingContext,Nothing}=nothing)
    if FINISH_BEHAVIOR == "park" && initial_state[HAS_FILLED[k]]
        chosen = parking_action(initial_state, k, domain, parking)
        _log_decision(log_io, t, idx_in_order, k, initial_state, chosen, "PARK")
        return chosen
    end
    d1_view = build_planning_state_d1(initial_state, k, domain, policies,
                                       order, idx_in_order, level; parking=parking)

    candidate_actions = collect(PDDL.available(domain, d1_view))

    if isempty(candidate_actions)
        chosen = choose_policy_action(policies[k], d1_view)
        _log_decision(log_io, t, idx_in_order, k, initial_state, chosen, "EMPTY")
        return chosen
    end

    if length(candidate_actions) == 1
        chosen = candidate_actions[1]
        _log_decision(log_io, t, idx_in_order, k, initial_state, chosen, "SOLE")
        return chosen
    end

    lookahead_rounds = depth - 1
    best_action = nothing
    best_value = -Inf
    second_best_value = -Inf
    tied_best = Any[]   # candidates within TIE_EPS of best (TIEBREAK=random)
    candidate_values = Vector{Float64}(undef, length(candidate_actions))

    log_pairs = (DEBUG_EVAL || log_io !== nothing) ?
                Vector{Tuple{Any,Float64}}() : nothing

    for (candidate_idx, act) in enumerate(candidate_actions)
        value = evaluate_action(initial_state, k, act, domain, policies,
                                 order, idx_in_order, lookahead_rounds,
                                 level, steps_to_go; parking=parking)
        candidate_values[candidate_idx] = Float64(value)
        if ROLLOUT_CHOICE == "boltzmann" && (isnan(value) || value == Inf)
            throw(ArgumentError("rollout evaluations must be finite or -Inf"))
        end
        log_pairs !== nothing && push!(log_pairs, (act, Float64(value)))
        if value > best_value + 1e-9
            second_best_value = best_value
            best_value = value
            best_action = act
            empty!(tied_best); push!(tied_best, act)
        elseif value > best_value - 1e-9   # exact tie with current best
            push!(tied_best, act)
            second_best_value = max(second_best_value, value)
        elseif value > second_best_value
            second_best_value = value
        end
    end

    if ROLLOUT_CHOICE == "legacy_argmax" && TIEBREAK == "random" &&
       length(tied_best) > 1 && best_value > -Inf
        best_action = tied_best[rand(1:length(tied_best))]
    end

    fallback = best_value == -Inf
    policy_stats = nothing
    chosen = if fallback
        sampled, policy_stats = shallow_action_diagnostics(policies[k], d1_view)
        sampled
    elseif ROLLOUT_CHOICE == "boltzmann"
        sample_rollout_action(candidate_actions, candidate_values, policies[k], d1_view)
    else
        best_action
    end
    chosen_idx = findfirst(==(chosen), candidate_actions)
    chosen_value = chosen_idx === nothing ? NaN : candidate_values[chosen_idx]

    if DEBUG_EVAL
        kpos = (initial_state[XLOC[k]], initial_state[YLOC[k]])
        @printf("[DEBUG d>=2] k=%d (idx=%d in order) at %s — %d candidates, lookahead=%d\n",
                k, idx_in_order, kpos, length(candidate_actions), lookahead_rounds)
        for (a, v) in log_pairs
            marker = (a == chosen) ? "  *" : "   "
            @printf("%s %-50s  value=%.4f\n", marker, string(a), v)
        end
        @printf("        chosen: %s  (chosen_value=%.4f best_value=%.4f choice=%s fallback=%s)\n",
                string(chosen), chosen_value, best_value, ROLLOUT_CHOICE, string(fallback))
    end

    if log_io !== nothing
        tag = fallback ? "FALLBACK" : "OK"
        _log_decision(log_io, t, idx_in_order, k, initial_state, chosen, tag;
                      best_value=best_value, second_best=second_best_value,
                      chosen_value=chosen_value, choice_rule=ROLLOUT_CHOICE, policy_stats=policy_stats)
        _log_candidates(log_io, t, idx_in_order, k, log_pairs, best_action;
                        chosen_action=chosen, choice_rule=ROLLOUT_CHOICE)
    end

    Threads.atomic_add!(TOTAL_D2_DECISIONS, 1)
    fallback && Threads.atomic_add!(FALLBACK_COUNT, 1)
    return chosen
end

# --------------------------------------------------------------------
# Logging helpers
# --------------------------------------------------------------------

function _log_decision(io::Union{IO,Nothing}, t::Int, idx::Int, k::Int,
                       state::State, action, tag::String;
                       best_value=nothing, second_best=nothing,
                       chosen_value=nothing, choice_rule=nothing, policy_stats=nothing)
    io === nothing && return
    pos = (state[XLOC[k]], state[YLOC[k]])
    if best_value === nothing
        @printf(io, "[decision] t=%d idx=%d k=%d pos=(%d,%d) chose=%s tag=%s",
                t, idx, k, pos[1], pos[2], string(action), tag)
    else
        gap = (second_best === nothing || second_best == -Inf) ?
              NaN : (best_value - second_best)
        @printf(io, "[decision] t=%d idx=%d k=%d pos=(%d,%d) chose=%s tag=%s best=%.4f gap=%.4f",
                t, idx, k, pos[1], pos[2], string(action), tag, best_value, gap)
        chosen_value !== nothing && @printf(io, " chosen_value=%.4f", chosen_value)
        choice_rule !== nothing && @printf(io, " choice=%s", choice_rule)
    end
    log_policy_diagnostics(io, policy_stats)
    println(io)
end

function _log_candidates(io::Union{IO,Nothing}, t::Int, idx::Int, k::Int,
                         pairs, best_action; chosen_action=nothing, choice_rule=nothing)
    io === nothing && return
    pairs === nothing && return
    parts = String[]
    for (a, v) in pairs
        push!(parts, @sprintf("%s=%.4f", string(a), v))
    end
    @printf(io, "[candidates] t=%d idx=%d k=%d %s best=%s",
            t, idx, k, join(parts, " "),
            best_action === nothing ? "NONE" : string(best_action))
    chosen_action !== nothing && @printf(io, " chosen=%s", string(chosen_action))
    choice_rule !== nothing && @printf(io, " choice=%s", choice_rule)
    println(io)
end

# --------------------------------------------------------------------
# Simulation step
# --------------------------------------------------------------------

"""
Run one simulation timestep over the ACTIVE agents in `order`.

- Depth 0: others are walls at start-of-timestep positions.
- Depth 1: predict agents before k at LEVEL, Boltzmann policy.
- Depth >= 2: candidates from depth-1 view, evaluated by forward
  simulation, use the configured final choice rule.
"""
function simulation_step(state::State,
                         policies::AbstractVector{<:BoltzmannPolicy},
                         domain::Domain,
                         order::Vector{Int},
                         steps_to_go;
                         log_io::Union{IO,Nothing}=nothing,
                         t::Int=0,
                         parking::Union{ParkingContext,Nothing}=nothing)
    initial_state = state

    for idx in eachindex(order)
        k = order[idx]

        if FINISH_BEHAVIOR == "park" && initial_state[HAS_FILLED[k]]
            act = parking_action(initial_state, k, domain, parking)
            _log_decision(log_io, t, idx, k, initial_state, act, "PARK")
        elseif DEPTH == 0
            planning_state = project_others_to_walls(initial_state, k, domain; parking=parking)
            act, stats = shallow_action_diagnostics(policies[k], planning_state)
            _log_decision(log_io, t, idx, k, initial_state, act, "L0"; policy_stats=stats)
        elseif DEPTH == 1
            planning_state = build_planning_state_d1(initial_state, k, domain,
                                                      policies, order, idx, LEVEL;
                                                      parking=parking)
            act, stats = shallow_action_diagnostics(policies[k], planning_state)
            _log_decision(log_io, t, idx, k, initial_state, act, "HEUR"; policy_stats=stats)
        else
            act = choose_forward_action(initial_state, k, domain, policies,
                                         steps_to_go, order, idx, DEPTH, LEVEL;
                                         log_io=log_io, t=t, parking=parking)
        end

        state = safe_transition(domain, state, act)
    end

    return remember_round(state, initial_state)
end

# --------------------------------------------------------------------
# Main simulation loop
# --------------------------------------------------------------------

function run_simulations()
    mkpath(OUTPUT_DIR)
    SAVE_TRAJ && mkpath(TRAJECTORY_DIR)

    println("Starting simulations (LEVEL×DEPTH, shared round-start observations):")
    println("  level = $(LEVEL)")
    println("  experimental crowd=$(CROWD_PLACEMENT) occupancy=$(OCCUPANCY_COST) recovery=$(UNREACHABLE_POLICY) navigation=$(NAVIGATION)")
    println("  depth = $(DEPTH)")
    println("  prediction budget = $(PREDICTION_BUDGET)   selection = $(PREDICTION_SELECTION)")
    println("  play order = $(PLAY_ORDER)")
    println("  finish behavior = $(FINISH_BEHAVIOR)   stuck patience = $(STUCK_PATIENCE)   fallback penalty = $(FALLBACK_PENALTY)")
    println("  eval stepcost = $(EVAL_STEPCOST)   tiebreak = $(TIEBREAK)   temperature = $(TEMPERATURE)   rollout choice = $(ROLLOUT_CHOICE)")
    println("  maps = $(length(MAP_FILES))")
    println("  runs per map = $(RUNS) (offset $(RUN_OFFSET))")
    println("  threads = $(Threads.nthreads())")
    println("  output dir = $(OUTPUT_DIR)")
    println("  trajectory level = $(TRAJECTORY_LEVEL)")
    println()

    WRITE_SNAPSHOT && write_snapshot!(SNAPSHOT_DIR, SRC_DIR)

    Threads.@threads for map_index in eachindex(MAP_FILES)
        map = MAP_FILES[map_index]
        map_name = replace(map, ".pddl" => "")

        VERBOSE && tprintln("Starting map $map_name (thread $(Threads.threadid()))")

        domain      = PlanningDomains.load_domain(DOMAIN_FILE)
        steps_to_go = build_steps_to_go_estimator()
        policies    = build_agent_policies(domain, steps_to_go)

        problem       = PlanningDomains.load_problem(joinpath(MAPS_DIR, map))
        initial_state = initstate(domain, problem)
        parking = FINISH_BEHAVIOR == "park" ? ParkingContext(initial_state, problem) : nothing

        results = Vector{NamedTuple}(undef, RUNS)

        for run in 1:RUNS
            run_global = RUN_OFFSET + run
            VERBOSE && tprintln("[$(Threads.threadid())] map=$(map) run=$(run_global)")

            seed_this_run = seed_for(map, run_global)
            Random.seed!(seed_this_run)

            state           = initial_state
            state_t_minus_1 = state
            agent_filled    = fill(0, N_AGENTS)
            active          = trues(N_AGENTS)
            last_zap_t      = 0   # comparisons suspended on zap steps (object set changes)
            same_count      = 0   # consecutive identical states seen so far
            stop_reason     = :horizon
            rounds_executed = 0

            traj_path = joinpath(TRAJECTORY_DIR,
                                 "trajectory_$(map_name)_run$(run_global).log")

            elapsed_run = @elapsed begin
                io_handle = SAVE_TRAJ ? open(traj_path, "w") : nothing
                try
                    if io_handle !== nothing
                        @printf(io_handle, "# map=%s run=%d seed=%d temp=%.6g level=%d depth=%d order=%s zap_on_fill=%s stuck_patience=%d fallback_penalty=%s trajectory_level=%s finish_behavior=%s rollout_choice=%s prediction_budget=%d prediction_selection=%s\n",
                                map, run_global, seed_this_run, TEMPERATURE, LEVEL, DEPTH,
                                string(PLAY_ORDER), string(ZAP), STUCK_PATIENCE, string(FALLBACK_PENALTY), TRAJECTORY_LEVEL, FINISH_BEHAVIOR, ROLLOUT_CHOICE, PREDICTION_BUDGET, PREDICTION_SELECTION)
                        println(io_handle, "# crowd_placement=$(CROWD_PLACEMENT) occupancy_cost=$(OCCUPANCY_COST) unreachable_policy=$(UNREACHABLE_POLICY) navigation=$(NAVIGATION)")
                        println(io_handle, "# t=0")
                        show(io_handle, state); println(io_handle)
                    end

                    for t in 1:TIME_MAX
                        round_order = [k for k in PLAY_ORDER if active[k]]
                        isempty(round_order) && break

                        state = simulation_step(state, policies, domain,
                                                round_order, steps_to_go;
                                                log_io=io_handle, t=t, parking=parking)
                        rounds_executed = t

                        if io_handle !== nothing && FULL_TRAJ
                            println(io_handle, "# t=$t")
                            show(io_handle, state); println(io_handle)
                        end

                        # Detect fills, then ZAP: finished agents leave the world.
                        newly_filled = Int[]
                        for n in 1:N_AGENTS
                            if active[n] && agent_filled[n] == 0 && state[HAS_FILLED[n]]
                                agent_filled[n] = t
                                push!(newly_filled, n)
                            end
                        end
                        if !isempty(newly_filled)
                            if ZAP
                                state = remove_agents(state, domain, newly_filled)
                                for n in newly_filled
                                    active[n] = false
                                end
                                last_zap_t = t
                                if io_handle !== nothing
                                    @printf(io_handle, "[zap] t=%d removed=%s\n",
                                            t, string(newly_filled))
                                end
                            else
                                # Deposited agents remain in round_order.
                                # The selected controller starts next round;
                                # deposit does not also grant a parking move.
                                if io_handle !== nothing
                                    @printf(io_handle, "[filled] t=%d agents=%s (finish_behavior=%s)\n",
                                            t, string(newly_filled), FINISH_BEHAVIOR)
                                end
                            end
                        end

                        # Stagnation is diagnostic only by default. Repeated
                        # snapshots do not prove permanent stochastic deadlock.
                        same_count = inactivity_streak(same_count, state == state_t_minus_1;
                                                       structural_change=t == last_zap_t)
                        stop_reason = termination_reason(agent_filled, t, TIME_MAX;
                                                         stuck_patience=STUCK_PATIENCE,
                                                         unchanged_transitions=same_count)
                        if stop_reason != :continue
                            break
                        end

                        state_t_minus_1 = state
                    end
                    if io_handle !== nothing
                        # Also save horizon-censored terminal states. Deposit
                        # times remain successful even if parking is blocked.
                        println(io_handle, "# t=$rounds_executed (final)")
                        show(io_handle, state); println(io_handle)
                        @printf(io_handle, "[termination] t=%d reason=%s unchanged_transitions=%d\n",
                                rounds_executed, string(stop_reason), same_count)
                    end
                finally
                    io_handle !== nothing && close(io_handle)
                end
            end

            for n in 1:N_AGENTS
                agent_filled[n] == 0 && (agent_filled[n] = -1)
            end

            results[run] = (
                run                 = run_global,
                agent_1             = agent_filled[1],
                agent_2             = agent_filled[2],
                agent_3             = agent_filled[3],
                agent_4             = agent_filled[4],
                agent_5             = agent_filled[5],
                agent_6             = agent_filled[6],
                agent_7             = agent_filled[7],
                agent_8             = agent_filled[8],
                map                 = map_name,
                seed                = seed_this_run,
                temperature         = TEMPERATURE,
                time_max            = TIME_MAX,
                n_agents            = N_AGENTS,
                run_elapsed_seconds = elapsed_run,
                level               = LEVEL,
                depth               = DEPTH,
                order               = string(PLAY_ORDER),
                zap                 = ZAP,
                finish_behavior     = FINISH_BEHAVIOR,
                parking_rule        = FINISH_BEHAVIOR == "park" ? "shortest_round_start_v1" : "none",
                stuck_patience      = STUCK_PATIENCE,
                termination_reason  = string(stop_reason),
                rounds_executed     = rounds_executed,
                fallback_penalty    = string(FALLBACK_PENALTY),
                eval_stepcost       = EVAL_STEPCOST,
                tiebreak            = TIEBREAK,
                rollout_choice      = ROLLOUT_CHOICE,
                prediction_budget   = PREDICTION_BUDGET,
                prediction_selection = PREDICTION_SELECTION,
                decision_diagnostics = "actual_policy_view_v1",
                crowd_placement = CROWD_PLACEMENT,
                occupancy_cost = string(OCCUPANCY_COST),
                unreachable_policy = UNREACHABLE_POLICY,
                navigation = NAVIGATION,
                occupancy_rule = "max_mobile_cost_remaining_collection_v1",
                ballistic_rule = "previous_observed_displacement_one_step_v1",
            )
        end

        csv_name = joinpath(OUTPUT_DIR, map_name * ".csv")
        CSV.write(csv_name, results)
        println("Finished map $map_name → wrote $(basename(csv_name))")
    end

    if DEPTH >= 2
        total = TOTAL_D2_DECISIONS[]
        fallbacks = FALLBACK_COUNT[]
        pct = total > 0 ? round(100.0 * fallbacks / total, digits=2) : 0.0
        println("\n[depth>=2 stats] fallbacks: $fallbacks / $total decisions ($pct%)")
        if isfinite(FALLBACK_PENALTY)
            println("[depth>=2 stats] penalized rollouts (would have been -Inf): $(PENALIZED_ROLLOUTS[])")
        end
    end
end

if abspath(PROGRAM_FILE) == @__FILE__
    run_simulations()
end
