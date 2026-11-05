"""
Validate the optional historical inactivity stop.

Zero disables it. Positive values of at least two reproduce the historical
"N identical snapshots" convention: N-1 unchanged transitions. Repeated
snapshots are not proof that a stochastic policy cannot escape, so zero is
the production default. One and negative values are rejected rather than
silently terminating every run.
"""
function validate_stuck_patience(value::Integer)
    (value == 0 || value >= 2) ||
        throw(ArgumentError("STUCK_PATIENCE must be 0 (disabled) or at least 2 (legacy inactivity stop), got $value"))
    return Int(value)
end

"""
Count unchanged transitions for diagnostics or an explicitly enabled legacy
stop. A structural change, such as removal, resets the count. This helper
does not draw randomness and does not decide that a run is deadlocked.
"""
function inactivity_streak(previous_count::Integer, same_state::Bool;
                           structural_change::Bool=false)
    previous_count >= 0 || throw(ArgumentError("unchanged transition count must be nonnegative"))
    return structural_change || !same_state ? 0 : Int(previous_count) + 1
end

"""
Determine termination after a completed real execution round.

Only first-deposit times define task completion. Parking is not a second
completion requirement. An unfinished stochastic run continues to the fixed
horizon unless the caller explicitly enables the historical inactivity rule.
This function does not modify first-deposit times and must not be used to
truncate private predictions or fixed-depth imagined rollouts.

Reasons are :all_deposited, :horizon, :legacy_inactivity, or :continue.
"""
function termination_reason(deposit_rounds::AbstractVector{<:Integer},
                            rounds_executed::Integer, horizon::Integer;
                            stuck_patience::Integer=0,
                            unchanged_transitions::Integer=0)
    isempty(deposit_rounds) && throw(ArgumentError("at least one agent is required"))
    rounds_executed >= 0 || throw(ArgumentError("rounds executed must be nonnegative"))
    horizon > 0 || throw(ArgumentError("time horizon must be positive"))
    unchanged_transitions >= 0 || throw(ArgumentError("unchanged transition count must be nonnegative"))
    patience = validate_stuck_patience(stuck_patience)
    all(>(0), deposit_rounds) && return :all_deposited
    rounds_executed >= horizon && return :horizon
    if patience > 0 && unchanged_transitions >= patience - 1
        return :legacy_inactivity
    end
    return :continue
end
