"""Sample the native shallow policy once, retaining values from its actual view.

The adapter preserves available-action order, temperature and RNG. It avoids
calling the route estimator a second time solely for logging.
"""
function shallow_action_diagnostics(policy::BoltzmannPolicy, state::State)
    pairs = collect(SymbolicPlanners.get_action_values(policy, state))
    isempty(pairs) && error("Shallow decision has no available action")
    values = Float64[last(pair) for pair in pairs]
    fixed = RolloutActionValues(Pair{Term,Float64}[first(pair) => Float64(last(pair)) for pair in pairs])
    ranked = sort(values; rev=true)
    best = first(ranked)
    gap = length(ranked) == 1 ? Inf : best - ranked[2]
    stats = (best=best, gap=gap, n_actions=length(values),
             n_best=count(==(best), values), blind=all(==(-Inf), values))
    action = stats.blind && UNREACHABLE_POLICY != "uniform" ? recover_unreachable(policy,state,pairs) :
        SymbolicPlanners.get_action(BoltzmannPolicy(fixed, policy.temperature, policy.rng), state)
    return action, stats
end

function log_policy_diagnostics(io, stats)
    stats === nothing && return
    @printf(io, " policy_best=%.4f policy_gap=%.4f n_actions=%d n_best=%d blind=%s",
            stats.best, stats.gap, stats.n_actions, stats.n_best, string(stats.blind))
    stats.blind && print(io," recovery=",UNREACHABLE_POLICY)
end
