using Test, Random, PDDL, PlanningDomains, SymbolicPlanners

# Override when the frozen baseline lives in another checkout/worktree.
const TARGET_SRC = get(ENV, "LINES_TARGET_SRC", normpath(joinpath(@__DIR__, "..", "src")))
const LINES_BASELINE_SRC = get(ENV, "LINES_BASELINE_SRC", normpath(joinpath(@__DIR__, "..", "analysis", "results", "rollout_budget_validation_20261025", "before", "src")))

const HAVE_BASELINE = isfile(joinpath(LINES_BASELINE_SRC, "main.jl"))
haskey(ENV, "LINES_BASELINE_SRC") && !HAVE_BASELINE && error("LINES_BASELINE_SRC does not contain main.jl")

# Load definitions only. These includes do not run production simulations.
ENV["TEMPERATURE"] = "0.5"
ENV["DEPTH"] = "2"
ENV["LEVEL"] = "0"
ENV["ZAP"] = "false"
ENV["FINISH_BEHAVIOR"] = "ghost"
pop!(ENV, "EVAL_STEPCOST", nothing) # exercise the new default
ENV["TIEBREAK"] = "random"
ENV["WRITE_SNAPSHOT"] = "false"
ENV["TRAJECTORY_LEVEL"] = "none"
ENV["USE_TIMESTAMP"] = "false"
ENV["RUN_LABEL"] = "matched_choice_test_only"
ENV["ROLLOUT_CHOICE"] = "boltzmann"
module Matched
include(joinpath(Main.TARGET_SRC, "main.jl"))
end
ENV["ROLLOUT_CHOICE"] = "legacy_argmax"
module Legacy
include(joinpath(Main.TARGET_SRC, "main.jl"))
end
ENV["EVAL_STEPCOST"] = "true" # compare selector alone with historical scoring held fixed
module Original
if Main.HAVE_BASELINE
    include(joinpath(Main.LINES_BASELINE_SRC, "main.jl"))
end
end

function lone_world(mod)
    domain = PlanningDomains.load_domain(mod.DOMAIN_FILE)
    problem = PlanningDomains.load_problem(joinpath(mod.MAPS_DIR, "yes_line_8.pddl"))
    state = mod.remove_agents(initstate(domain, problem), domain, collect(2:8))
    state[mod.XLOC[1]], state[mod.YLOC[1]] = 2, 10
    state[mod.HAS_WATER3[1]] = true
    steps = mod.build_steps_to_go_estimator()
    policies = mod.build_agent_policies(domain, steps)
    return domain, state, steps, policies
end

domain, state, steps, policies = lone_world(Matched)
actions = Term[pddl"(wait agent1)", pddl"(right agent1)"]
fixed_policy(temp, rng) = BoltzmannPolicy(
    Matched.RolloutActionValues(Pair{Term,Float64}[actions[1] => -10.0, actions[2] => -11.0]),
    temp, rng,
)

@testset "matched rollout final choice" begin
    @test Matched.EVAL_STEPCOST
    @testset "actions spent distinguish immediate and delayed deposit" begin
        available_actions = collect(PDDL.available(domain, state))
        fill_idx = findfirst(a -> startswith(string(a.name), "fill"), available_actions)
        @test fill_idx !== nothing
        immediate = Matched.evaluate_action(state, 1, available_actions[fill_idx], domain, policies, [1], 1, 2, 0, steps)
        delayed = Matched.evaluate_action(state, 1, pddl"(wait agent1)", domain, policies, [1], 1, 2, 0, steps)
        @test immediate == -1.0
        @test delayed <= -2.0
        @test immediate > delayed
    end
    @testset "same actual library selector and RNG" begin
        for temp in (0.0, 0.0001, 0.5)
            actual = fixed_policy(temp, MersenneTwister(314))
            matched = fixed_policy(temp, MersenneTwister(314))
            @test [get_action(actual, state) for _ in 1:100] ==
                  [Matched.sample_rollout_action(actions, [-10.0, -11.0], matched, state) for _ in 1:100]
        end
    end

    @testset "frequency, shift invariance, seed reproduction" begin
        sample_many(temp, values, seed, n=20_000) = let p = fixed_policy(temp, MersenneTwister(seed))
            [Matched.sample_rollout_action(actions, values, p, state) for _ in 1:n]
        end
        draws = sample_many(0.5, [-10.0, -11.0], 987)
        probability = count(==(actions[1]), draws) / length(draws)
        expected = 1 / (1 + exp(-2))
        @test abs(probability - expected) < 0.015
        println("T=.5 best-action empirical probability = ", probability, "; expected = ", expected)
        @test draws == sample_many(0.5, [-10.0, -11.0], 987)
        @test draws == sample_many(0.5, [-1_000_000.0, -1_000_001.0], 987)
        ties = sample_many(0.0001, [-10.0, -10.0], 24)
        @test 0.48 < count(==(actions[1]), ties) / length(ties) < 0.52
        @test all(==(actions[1]), sample_many(0.0001, [-10.0, -11.0], 24, 100))
        @test all(==(actions[1]), sample_many(0.5, [-10.0, -Inf], 24, 100))
        @test_throws ArgumentError Matched.sample_rollout_action(actions, [-Inf, -Inf], fixed_policy(.5, MersenneTwister(1)), state)
        @test_throws ArgumentError Matched.sample_rollout_action(actions, [NaN, 0.0], fixed_policy(.5, MersenneTwister(1)), state)
        @test_throws ArgumentError Matched.sample_rollout_action(actions, [Inf, 0.0], fixed_policy(.5, MersenneTwister(1)), state)
    end

    @testset "actual chooser equals shallow in single-agent depth-two case" begin
        for seed in 1:40
            Random.seed!(seed)
            shallow = get_action(policies[1], state)
            Random.seed!(seed)
            rollout = Matched.choose_forward_action(state, 1, domain, policies, steps, [1], 1, 2, 0)
            @test shallow == rollout
        end
        io = IOBuffer()
        sampled_worse = false
        for seed in 1:100
            truncate(io, 0); seekstart(io)
            Random.seed!(seed)
            Matched.choose_forward_action(state, 1, domain, policies, steps, [1], 1, 2, 0; log_io=io, t=7)
            text = String(take!(io))
            @test occursin("choice=boltzmann", text)
            @test occursin("chosen_value=", text)
            decision = match(r"chose=(.*?) tag=.*?best=([-0-9.]+).*?chosen_value=([-0-9.]+)", text)
            @test decision !== nothing
            if decision !== nothing && parse(Float64, decision[3]) < parse(Float64, decision[2])
                @test occursin("chosen=" * decision[1], text)
                sampled_worse = true
                println("Sampled-worse-action logging example: ", first(split(text, '\n')))
                break
            end
        end
        @test sampled_worse
    end

    @testset "all-unreachable candidates preserve shallow fallback" begin
        trapped = copy(state)
        walls = copy(trapped[pddl"(walls)"])
        service_locations = Set((trapped[Compound(:xloc, Term[o])], trapped[Compound(:yloc, Term[o])])
                                for o in vcat(PDDL.get_objects(trapped, :tank), PDDL.get_objects(trapped, :well)))
        found = false
        for y in 2:(size(walls, 1)-1), x in 2:(size(walls, 2)-2)
            any(abs(x-sx) + abs(y-sy) <= 2 for (sx, sy) in service_locations) && continue
            walls .= true
            walls[y, x] = false
            walls[y, x+1] = false
            trapped[Matched.XLOC[1]], trapped[Matched.YLOC[1]] = x, y
            found = true
            break
        end
        @test found
        trapped[pddl"(walls)"] = walls
        io = IOBuffer()
        before = Matched.FALLBACK_COUNT[]
        Random.seed!(55)
        expected = get_action(policies[1], trapped)
        Random.seed!(55)
        actual = Matched.choose_forward_action(trapped, 1, domain, policies, steps, [1], 1, 2, 0; log_io=io)
        @test actual == expected
        @test Matched.FALLBACK_COUNT[] == before + 1
        @test occursin("tag=FALLBACK", String(take!(io)))
    end

    @testset "legacy mode matches original seeded chooser" begin
        if HAVE_BASELINE
        old_domain, old_state, old_steps, old_policies = lone_world(Original)
        legacy_domain, legacy_state, legacy_steps, legacy_policies = lone_world(Legacy)
        # Filled ghosts supply genuine equal-valued candidates and test the
        # legacy random tie-break's exact RNG behavior, not only a unique best.
        for filled in (false, true)
            old_state[Original.HAS_FILLED[1]] = filled
            legacy_state[Legacy.HAS_FILLED[1]] = filled
            if filled
                old_state[Original.HAS_WATER3[1]] = false
                legacy_state[Legacy.HAS_WATER3[1]] = false
            end
            for seed in 1:40
                Random.seed!(seed)
                old_action = Original.choose_forward_action(old_state, 1, old_domain, old_policies, old_steps, [1], 1, 2, 0)
                old_next_random = rand()
                Random.seed!(seed)
                legacy_action = Legacy.choose_forward_action(legacy_state, 1, legacy_domain, legacy_policies, legacy_steps, [1], 1, 2, 0)
                @test old_action == legacy_action
                @test old_next_random == rand()
            end
        end
        else
            @test_skip false # set LINES_BASELINE_SRC for historical regression checks
        end
    end
end
println("Definitions loaded read-only; no production run invoked.")
