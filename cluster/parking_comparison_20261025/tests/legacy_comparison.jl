using Test, Random, PDDL, PlanningDomains, SymbolicPlanners
const BUNDLE = normpath(joinpath(@__DIR__, "..", isdir(joinpath(@__DIR__, "..", "payload")) ? "payload" : "bundle"))
const REFERENCE_FILE = joinpath(@__DIR__, "legacy_reference.jl")
ENV["FINISH_BEHAVIOR"] = "ghost"
ENV["ZAP"] = "false"
ENV["STUCK_PATIENCE"] = "0"
ENV["LEVEL"] = "0"
ENV["DEPTH"] = "1"
ENV["WRITE_SNAPSHOT"] = "false"
ENV["TRAJECTORY_LEVEL"] = "none"
ENV["TEMPERATURE"] = "0.0001"
ENV["PREDICTION_RULE"] = "legacy_prefix"
module Legacy
    include(joinpath(Main.BUNDLE, "experiment_main.jl"))
end
module Reference
    # Original pre-timing-fix driver, paired with the same corrected route
    # helper for a focused comparison of the forecasting rule only.
    Base.include_string(@__MODULE__, read(Main.REFERENCE_FILE, String),
                        joinpath(Main.BUNDLE, "src", "reference_main.jl"))
end
ENV["PREDICTION_RULE"] = "corrected"
module Corrected
    include(joinpath(Main.BUNDLE, "experiment_main.jl"))
end
ENV["FINISH_BEHAVIOR"] = "park"
ENV["PREDICTION_RULE"] = "legacy_prefix"
module LegacyPark
    include(joinpath(Main.BUNDLE, "experiment_main.jl"))
end
ENV["PREDICTION_RULE"] = "corrected"
module CorrectedPark
    include(joinpath(Main.BUNDLE, "experiment_main.jl"))
end

const DOMAIN = PlanningDomains.load_domain(Corrected.DOMAIN_FILE)
initial(map) = initstate(DOMAIN, PlanningDomains.load_problem(joinpath(Corrected.MAPS_DIR, map)))
act(name, k) = Compound(name, Term[Corrected.AGENTS[k]])
struct Probe <: PolicySolution
    k::Int
    seen::Vector{Any}
end
function SymbolicPlanners.get_action_values(policy::Probe, state::State)
    push!(policy.seen, (k=policy.k, walls=copy(state[pddl"(walls)"]),
                       x=state[Corrected.XLOC[policy.k]], y=state[Corrected.YLOC[policy.k]]))
    legal = Set(PDDL.available(DOMAIN, state))
    for name in (:right, :up, :down, :left, :wait)
        action = act(name, policy.k)
        action in legal && return Dict{Term,Float64}(action => 0.)
    end
    return Dict{Term,Float64}(first(legal) => 0.)
end
function policies()
    seen = Any[]
    return [BoltzmannPolicy(Probe(k, seen), .0001) for k in 1:8], seen
end

@testset "experiment-only old L1 rule" begin
    @testset "matches original prefix rule with ghosts" begin
        for map in Corrected.CANONICAL_MAP_FILES, ghosts in (false, true), idx in (3, 8), seed in (71, 82)
            world = initial(map)
            if ghosts
                world[Corrected.HAS_FILLED[1]] = true
                world[Corrected.HAS_FILLED[3]] = true
            end
            before = copy(world)
            p, seen = policies(); Random.seed!(seed)
            expected = Reference.build_planning_state_d1(world, idx, DOMAIN, p, collect(1:8), idx, 0)
            next_rng = rand(UInt64); log = copy(seen)
            p, seen = policies(); Random.seed!(seed)
            actual = Legacy.build_planning_state_d1(world, idx, DOMAIN, p, collect(1:8), idx, 0)
            @test actual == expected
            @test seen == log
            @test rand(UInt64) == next_rng
            @test world == before
        end
    end
    @testset "controlled queue exposes the intended information difference" begin
        world = Corrected.remove_agents(initial("no_line_1.pddl"), DOMAIN, collect(4:8))
        for (k, x) in ((1,5), (2,4), (3,3))
            world[Corrected.XLOC[k]], world[Corrected.YLOC[k]] = x, 5
        end
        p, _ = policies()
        old = Legacy.build_planning_state_d1(world, 3, DOMAIN, p, [1,2,3], 3, 0)
        p, _ = policies()
        new = Corrected.build_planning_state_d1(world, 3, DOMAIN, p, [1,2,3], 3, 0)
        @test old[pddl"(walls)"][5,5]
        @test !old[pddl"(walls)"][4,4]
        @test new[pddl"(walls)"][4,4]
        @test !new[pddl"(walls)"][5,5]
    end
    @testset "parking actors retain the common snapshot in both rules" begin
        problem = PlanningDomains.load_problem(joinpath(Corrected.MAPS_DIR, "no_line_1.pddl"))
        full = initstate(DOMAIN, problem)
        context_old = LegacyPark.ParkingContext(full, problem)
        context_new = CorrectedPark.ParkingContext(full, problem)
        world = Corrected.remove_agents(full, DOMAIN, collect(4:8))
        world[Corrected.XLOC[1]], world[Corrected.YLOC[1]] = 8,14
        world[Corrected.XLOC[2]], world[Corrected.YLOC[2]] = 8,13
        for k in (1,2); world[Corrected.HAS_FILLED[k]] = true; end
        before = copy(world)
        p, seen = policies(); Random.seed!(444); expected_rng = rand(UInt64); Random.seed!(444)
        old = LegacyPark.build_planning_state_d1(world, 3, DOMAIN, p, [1,2,3], 3, 0; parking=context_old)
        @test isempty(seen)
        @test rand(UInt64) == expected_rng
        p, seen = policies(); Random.seed!(444)
        new = CorrectedPark.build_planning_state_d1(world, 3, DOMAIN, p, [1,2,3], 3, 0; parking=context_new)
        @test isempty(seen)
        @test rand(UInt64) == expected_rng
        @test old == new
        @test old[pddl"(walls)"][14,9]
        @test old[pddl"(walls)"][13,8]
        @test !old[pddl"(walls)"][14,8]
        @test world == before
    end
    @testset "native Boltzmann policies reproduce old prefix execution" begin
        for map in ("no_line_1.pddl", "no_line_2.pddl", "yes_line_8.pddl")
            world = initial(map)
            p_old = Reference.build_agent_policies(DOMAIN, Reference.build_steps_to_go_estimator())
            p_legacy = Legacy.build_agent_policies(DOMAIN, Legacy.build_steps_to_go_estimator())
            Random.seed!(2468)
            expected = Reference.build_planning_state_d1(world, 8, DOMAIN, p_old, collect(1:8), 8, 0)
            next_rng = rand(UInt64)
            Random.seed!(2468)
            actual = Legacy.build_planning_state_d1(world, 8, DOMAIN, p_legacy, collect(1:8), 8, 0)
            @test actual == expected
            @test rand(UInt64) == next_rng
        end
    end
end
