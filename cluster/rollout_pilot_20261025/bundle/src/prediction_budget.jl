using PDDL

"Validate the maximum number of directly forecast predecessors per decision."
function validate_prediction_budget(value::Integer, n_agents::Integer=8)
    0 <= value <= n_agents - 1 ||
        throw(ArgumentError("PREDICTION_BUDGET must be 0 through $(n_agents-1), got $value"))
    return Int(value)
end

"""
Select at most `budget` earlier movers by Manhattan distance in the common
round-start observation. Distance ties favour earlier turn priority. Return
their indices in execution order, never distance order. Every unselected actor
remains at its observed position. The same rule applies at each nested node;
the limit counts direct forecasts, not all distinct actors in a reasoning tree.
Deposited actors count when they are among the selected predecessors, so zero
budget makes a shallow heuristic exactly the no-prediction L0 policy.
"""
function prediction_predecessors(round_start::State, k::Int, order::Vector{Int},
                                 idx_in_order::Int;
                                 budget::Int=PREDICTION_BUDGET)
    validate_prediction_budget(budget, N_AGENTS)
    1 <= idx_in_order <= length(order) && order[idx_in_order] == k ||
        throw(ArgumentError("actor and turn index disagree"))
    candidates = collect(1:idx_in_order-1)
    length(candidates) <= budget && return candidates
    budget == 0 && return Int[]
    x, y = round_start[XLOC[k]], round_start[YLOC[k]]
    sort!(candidates; by=i -> (abs(round_start[XLOC[order[i]]] - x) +
                               abs(round_start[YLOC[order[i]]] - y), i))
    resize!(candidates, budget)
    return sort!(candidates)
end
