using PDDL, SymbolicPlanners

"Already evaluated rollout candidates, adapted to the existing policy sampler."
struct RolloutActionValues <: SymbolicPlanners.PolicySolution
    values::Vector{Pair{Term,Float64}}
end

SymbolicPlanners.get_action_values(policy::RolloutActionValues, ::State) = policy.values

"Sample with exactly the BoltzmannPolicy implementation used by shallow."
function sample_rollout_action(actions, values, policy::BoltzmannPolicy, state::State)
    length(actions) == length(values) || throw(DimensionMismatch("actions and values differ"))
    isempty(actions) && throw(ArgumentError("rollout candidates cannot be empty"))
    any(v -> isnan(v) || v == Inf, values) &&
        throw(ArgumentError("rollout evaluations must be finite or -Inf"))
    all(==(-Inf), values) &&
        throw(ArgumentError("all-unreachable candidates require the shallow fallback"))
    fixed = RolloutActionValues(Pair{Term,Float64}[act => Float64(value)
                                                for (act, value) in zip(actions, values)])
    matched = BoltzmannPolicy(fixed, policy.temperature, policy.rng)
    return SymbolicPlanners.get_action(matched, state)
end

