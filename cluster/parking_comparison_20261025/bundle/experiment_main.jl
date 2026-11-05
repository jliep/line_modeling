# Experiment-only legacy forecasting comparison. Canonical src/main.jl is
# copied unchanged; the old information leak is never enabled in production.
using SHA
const EXPERIMENT_RULE = get(ENV, "PREDICTION_RULE", "corrected")
EXPERIMENT_RULE in ("corrected", "legacy_prefix") || error("Unknown prediction rule")
include(joinpath(@__DIR__, "src", "main.jl"))

if EXPERIMENT_RULE == "legacy_prefix"
    DEPTH == 1 && LEVEL == 0 || error("Legacy comparison supports shallow L1 only")
    # Old L1 lets each imagined L0 predecessor observe the progressively
    # advanced prefix. For deposited parking actors, keep the common parking
    # controller's round-start information rule, identical in every arm.
    @eval function build_planning_state_d1(initial_state::State, k::Int,
                                          domain::Domain,
                                          policies::AbstractVector{<:BoltzmannPolicy},
                                          order::Vector{Int}, idx_in_order::Int,
                                          level::Int;
                                          parking::Union{ParkingContext,Nothing}=nothing)
        level == 0 || error("Legacy comparison requires LEVEL=0")
        predicted_state = initial_state
        for j_idx in 1:(idx_in_order - 1)
            j = order[j_idx]
            if FINISH_BEHAVIOR == "park" && initial_state[HAS_FILLED[j]]
                action = parking_action(initial_state, j, domain, parking)
            else
                view = project_others_to_walls(predicted_state, j, domain)
                action = SymbolicPlanners.get_action(policies[j], view)
            end
            predicted_state = safe_transition(domain, predicted_state, action)
        end
        return project_others_to_walls(predicted_state, k, domain)
    end
end

function run_experiment()
    run_simulations()
    bundle = get(ENV, "SOURCE_BUNDLE_ID", "")
    isempty(bundle) && error("SOURCE_BUNDLE_ID required")
    for map in MAP_FILES
        name = replace(map, ".pddl" => "")
        path = joinpath(OUTPUT_DIR, name * ".csv")
        rows = [merge(NamedTuple(row), (prediction_rule=EXPERIMENT_RULE,
                                       source_bundle_id=bundle)) for row in CSV.File(path)]
        temporary = path * ".metadata.tmp"
        CSV.write(temporary, rows)
        mv(temporary, path; force=true)
    end
    if SAVE_TRAJ
        for map in MAP_FILES, run in 1:RUNS
            name = replace(map, ".pddl" => "")
            path = joinpath(TRAJECTORY_DIR, "trajectory_$(name)_run$(RUN_OFFSET + run).log")
            open(path, "a") do io
                println(io, "[experiment] prediction_rule=$EXPERIMENT_RULE source_bundle_id=$bundle")
            end
        end
    end
end

if abspath(PROGRAM_FILE) == @__FILE__
    run_experiment()
end
