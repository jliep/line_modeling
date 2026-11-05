using PDDL

"Validate and canonicalise the identity-selection rule for direct forecasts."
function normalize_prediction_selection(raw::AbstractString)
    raw in ("nearest_predecessors_manhattan_v1", "immediate_predecessors_order_v1") && return String(raw)
    value = lowercase(strip(raw))
    value in ("nearest", "nearest_predecessors_manhattan_v1") && return "nearest_predecessors_manhattan_v1"
    value in ("queue", "immediate_predecessors_order_v1") && return "immediate_predecessors_order_v1"
    throw(ArgumentError("PREDICTION_SELECTION must be nearest|queue, got $(repr(raw))"))
end

"Validate the maximum number of directly forecast predecessors per decision."
function validate_prediction_budget(value::Integer, n_agents::Integer=8)
    0 <= value <= n_agents - 1 ||
        throw(ArgumentError("PREDICTION_BUDGET must be 0 through $(n_agents-1), got $value"))
    return Int(value)
end

"""
Select at most `budget` earlier movers by the configured identity rule. Nearest
uses Manhattan distance in the common round-start observation, with distance
ties favouring earlier turn priority. Queue uses the immediately preceding
entries of `order`, independent of spatial distance. Return
their indices in execution order, never distance order. Every unselected actor
remains at its observed position. The same rule applies at each nested node;
the limit counts direct forecasts, not all distinct actors in a reasoning tree.
Deposited actors count when they are among the selected predecessors, so zero
budget makes a shallow heuristic exactly the no-prediction L0 policy.
"""
function prediction_predecessors(round_start::State, k::Int, order::Vector{Int},
                                 idx_in_order::Int;
                                 budget::Int=PREDICTION_BUDGET,
                                 selection::AbstractString=PREDICTION_SELECTION)
    validate_prediction_budget(budget, N_AGENTS)
    rule = normalize_prediction_selection(selection)
    1 <= idx_in_order <= length(order) && order[idx_in_order] == k ||
        throw(ArgumentError("actor and turn index disagree"))
    candidates = collect(1:idx_in_order-1)
    length(candidates) <= budget && return candidates
    budget == 0 && return Int[]
    if rule == "immediate_predecessors_order_v1"
        return collect((idx_in_order - budget):(idx_in_order - 1))
    end
    x, y = round_start[XLOC[k]], round_start[YLOC[k]]
    sort!(candidates; by=i -> (abs(round_start[XLOC[order[i]]] - x) +
                               abs(round_start[YLOC[order[i]]] - y), i))
    resize!(candidates, budget)
    return sort!(candidates)
end
