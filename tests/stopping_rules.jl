using Test
include(get(ENV,"LINES_STOPPING_SRC",joinpath(@__DIR__, "..", "src", "stopping_rules.jl")))

# Replay fixed state/outcome fixtures rather than running any simulation.
# This isolates the stopping contract from policy randomness and parking.
function replay_stop(states, deposits; patience=0, horizon=length(states)-1)
    @assert length(states) == length(deposits) + 1
    streak = 0
    for round in eachindex(deposits)
        streak = inactivity_streak(streak, states[round] == states[round+1])
        reason = termination_reason(deposits[round], round, horizon;
                                    stuck_patience=patience,
                                    unchanged_transitions=streak)
        reason == :continue || return (; round, reason, deposits=copy(deposits[round]))
    end
    error("fixture did not reach its expected stopping event")
end

@testset "finite-horizon production stopping" begin
    @test validate_stuck_patience(0) == 0
    @test validate_stuck_patience(2) == 2
    @test validate_stuck_patience(3) == 3
    @test_throws ArgumentError validate_stuck_patience(1)
    @test_throws ArgumentError validate_stuck_patience(-1)

    @testset "temporary inactivity can escape" begin
        # Three identical snapshots occur before progress resumes. The old
        # patience-3 rule stops after two unchanged transitions, before deposit.
        states = [:A, :A, :A, :B, :C, :D]
        deposits = [[0, 0], [0, 0], [0, 0], [4, 0], [4, 5]]
        corrected = replay_stop(states, deposits)
        historical = replay_stop(states, deposits; patience=3)
        @test corrected == (round=5, reason=:all_deposited, deposits=[4, 5])
        @test historical == (round=2, reason=:legacy_inactivity, deposits=[0, 0])
    end

    @testset "unchanged and cyclic trajectories are censored at horizon" begin
        unchanged = replay_stop(fill(:A, 1001), [[0, 0] for _ in 1:1000])
        @test unchanged.round == 1000
        @test unchanged.reason == :horizon
        @test unchanged.deposits == [0, 0]
        cycle = replay_stop([isodd(i) ? :A : :B for i in 1:1001],
                            [[0, 0] for _ in 1:1000])
        @test cycle.round == 1000
        @test cycle.reason == :horizon
        @test cycle.deposits == [0, 0]
    end

    @testset "deposit is the outcome; parked position is irrelevant" begin
        filled = [7, 9, 14]
        before = copy(filled)
        @test termination_reason(filled, 14, 1000) == :all_deposited
        @test filled == before
        @test termination_reason([7, 0, 14], 14, 1000) == :continue
        # Finish on the final allowed round still counts as task completion.
        @test termination_reason([7, 1000], 1000, 1000;
                                 stuck_patience=3, unchanged_transitions=1000) == :all_deposited
        @test termination_reason([7, 0], 1000, 1000;
                                 stuck_patience=3, unchanged_transitions=1000) == :horizon
        partial = [7, 0]
        @test termination_reason(partial, 1000, 1000) == :horizon
        @test partial == [7, 0] # preserve first deposit; finalization is separate
    end

    @testset "zero means disabled, with no threshold off-by-one" begin
        for streak in (0, 1, 2, 3, 1000)
            @test termination_reason([0], 10, 1000;
                                     stuck_patience=0, unchanged_transitions=streak) == :continue
        end
        @test termination_reason([0], 10, 1000;
                                 stuck_patience=3, unchanged_transitions=1) == :continue
        @test termination_reason([0], 10, 1000;
                                 stuck_patience=3, unchanged_transitions=2) == :legacy_inactivity
        @test termination_reason([0], 10, 1000;
                                 stuck_patience=2, unchanged_transitions=1) == :legacy_inactivity
    end

    @testset "diagnostic streak resets after progress or removal" begin
        @test inactivity_streak(0, true) == 1
        @test inactivity_streak(1, true) == 2
        @test inactivity_streak(100, false) == 0
        @test inactivity_streak(100, true; structural_change=true) == 0
        @test inactivity_streak(100, false; structural_change=true) == 0
    end

    @testset "invalid contracts fail clearly" begin
        @test_throws ArgumentError inactivity_streak(-1, true)
        @test_throws ArgumentError termination_reason(Int[], 1, 1000)
        @test_throws ArgumentError termination_reason([0], -1, 1000)
        @test_throws ArgumentError termination_reason([0], 1, 0)
        @test_throws ArgumentError termination_reason([0], 1, 1000; unchanged_transitions=-1)
        @test_throws ArgumentError termination_reason([0], 1, 1000; stuck_patience=1)
    end
end
