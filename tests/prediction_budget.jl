using Test, Random, PDDL, PlanningDomains, SymbolicPlanners
const TARGET_SRC = get(ENV,"LINES_TARGET_SRC",normpath(joinpath(@__DIR__,"..","src")))
const BASELINE_SRC = get(ENV,"LINES_BUDGET_BASELINE_SRC",normpath(joinpath(@__DIR__,"..","analysis","results","rollout_budget_validation_20261025","rollout_src")))
const HAVE_BASELINE = isfile(joinpath(BASELINE_SRC,"main.jl"))
haskey(ENV,"LINES_BUDGET_BASELINE_SRC") && !HAVE_BASELINE && error("LINES_BUDGET_BASELINE_SRC does not contain main.jl")
ENV["FINISH_BEHAVIOR"]="park"; ENV["ZAP"]="false"
ENV["STUCK_PATIENCE"]="0"; ENV["WRITE_SNAPSHOT"]="false"
ENV["TRAJECTORY_LEVEL"]="none"; ENV["TEMPERATURE"]="0.0001"
ENV["ROLLOUT_CHOICE"]="boltzmann"; ENV["EVAL_STEPCOST"]="true"
ENV["PREDICTION_SELECTION"]="nearest"
ENV["LEVEL"]="0"; ENV["DEPTH"]="0"; ENV["PREDICTION_BUDGET"]="0"
module L0; include(joinpath(Main.TARGET_SRC,"main.jl")); end
ENV["DEPTH"]="1"
module Budget0; include(joinpath(Main.TARGET_SRC,"main.jl")); end
ENV["LEVEL"]="5"
module Budget0Deep; include(joinpath(Main.TARGET_SRC,"main.jl")); end
ENV["PREDICTION_BUDGET"]="1"; ENV["LEVEL"]="1"
module Budget1L2; include(joinpath(Main.TARGET_SRC,"main.jl")); end
ENV["PREDICTION_BUDGET"]="7"; ENV["LEVEL"]="0"
module Budget7; include(joinpath(Main.TARGET_SRC,"main.jl")); end
module BeforeBudget
    if Main.HAVE_BASELINE; include(joinpath(Main.BASELINE_SRC,"main.jl")); end
end
ENV["LEVEL"]="1"
module Budget7L2; include(joinpath(Main.TARGET_SRC,"main.jl")); end
module BeforeBudgetL2
    if Main.HAVE_BASELINE; include(joinpath(Main.BASELINE_SRC,"main.jl")); end
end

const DOMAIN=PlanningDomains.load_domain(L0.DOMAIN_FILE)
act(name,k)=Compound(name,Term[L0.AGENTS[k]])
function world(map)
    problem=PlanningDomains.load_problem(joinpath(L0.MAPS_DIR,map))
    return initstate(DOMAIN,problem),problem
end
struct Probe <: PolicySolution
    k::Int
    seen::Vector{Any}
end
function SymbolicPlanners.get_action_values(policy::Probe,state::State)
    push!(policy.seen,(k=policy.k,walls=copy(state[pddl"(walls)"]),
                       pos=(state[L0.XLOC[policy.k]],state[L0.YLOC[policy.k]])))
    legal=Set(PDDL.available(DOMAIN,state))
    for name in (:up,:right,:down,:left,:wait)
        action=act(name,policy.k)
        action in legal && return Dict{Term,Float64}(action=>0.)
    end
    return Dict{Term,Float64}(first(legal)=>0.)
end
function probes()
    seen=Any[]
    return [BoltzmannPolicy(Probe(k,seen),.0001) for k in 1:8],seen
end
function filled!(state,k)
    state[L0.HAS_FILLED[k]]=true
    state[L0.HAS_WATER1[k]]=false;state[L0.HAS_WATER2[k]]=false;state[L0.HAS_WATER3[k]]=false
end

@testset "nearest-predecessor prediction budget" begin
    @testset "selection, execution order, bounds and no RNG" begin
        state,_=world("no_line_1.pddl")
        positions=[(10,6),(5,6),(6,9),(6,5),(8,6),(5,5),(6,4),(6,6)]
        for k in 1:8; state[L0.XLOC[k]],state[L0.YLOC[k]]=positions[k];end
        for order in (collect(1:8),[7,3,1,6,2,5,4,8]), budget in 0:7
            expected=sort(sort(collect(1:7);by=i->(sum(abs.(positions[order[i]].-positions[8])),i))[1:budget])
            before=copy(state);Random.seed!(456);next_rng=rand(UInt64);Random.seed!(456)
            selected=Budget7.prediction_predecessors(state,8,order,8;budget=budget)
            @test selected==expected
            @test state==before
            @test rand(UInt64)==next_rng
        end
        @test Budget7.prediction_predecessors(state,8,collect(1:8),8;budget=3)==[2,4,5]
        @test isempty(Budget7.prediction_predecessors(state,1,collect(1:8),1;budget=7))
        @test_throws ArgumentError Budget7.validate_prediction_budget(-1)
        @test_throws ArgumentError Budget7.validate_prediction_budget(8)
        @test_throws ArgumentError Budget7.prediction_predecessors(state,7,collect(1:8),8)
    end
    @testset "nested actors have the same limit and do not share private forecasts" begin
        full,problem=world("no_line_1.pddl")
        state=L0.remove_agents(full,DOMAIN,collect(5:8))
        for k in 1:4;state[L0.XLOC[k]],state[L0.YLOC[k]]=k+2,5;end
        context=Budget1L2.ParkingContext(full,problem)
        p,seen=probes();before=copy(state)
        view=Budget1L2.build_planning_state_d1(state,4,DOMAIN,p,[1,2,3,4],4,1;parking=context)
        @test [s.k for s in seen]==[2,3]
        @test seen[1].walls[5,3] # private L0 actor2 still sees actor1 at round start
        @test seen[2].walls[4,4] # actor3 privately predicts actor2 moving up
        @test view[pddl"(walls)"][5,4] # focal actor4 did not itself select actor2
        @test !view[pddl"(walls)"][4,4]
        @test view[pddl"(walls)"][4,5] # selected actor3's move is resolved
        @test state==before
    end
    @testset "zero budget is L0 at every nesting depth" begin
        for map in L0.CANONICAL_MAP_FILES, deposited in (false,true), seed in (17,28)
            state,problem=world(map)
            deposited && filled!(state,1)
            observed=Any[]
            for mod in (L0,Budget0,Budget0Deep)
                context=mod.ParkingContext(first(world(map)),problem)
                p,seen=probes();Random.seed!(seed)
                result=mod.simulation_step(state,p,DOMAIN,collect(1:8),nothing;parking=context)
                push!(observed,(result=copy(result),seen=copy(seen),next_rng=rand(UInt64)))
            end
            @test observed[1]==observed[2]==observed[3]
        end
    end
    @testset "full budget preserves pre-budget shallow states and RNG" begin
        if HAVE_BASELINE
        for map in L0.CANONICAL_MAP_FILES, deposited in (false,true), level in (0,1)
            state,problem=world(map);deposited && filled!(state,1)
            oldmod,newmod=level==0 ? (BeforeBudget,Budget7) : (BeforeBudgetL2,Budget7L2)
            observations=Any[]
            for mod in (oldmod,newmod)
                context=mod.ParkingContext(first(world(map)),problem)
                p,seen=probes();Random.seed!(319)
                result=mod.simulation_step(state,p,DOMAIN,collect(1:8),nothing;parking=context)
                push!(observations,(result=copy(result),seen=copy(seen),next_rng=rand(UInt64)))
            end
            @test observations[1]==observations[2]
        end
        else
            @test_skip false # set LINES_BUDGET_BASELINE_SRC for historical regression checks
        end
    end
    @testset "native policies: zero equals L0 and full equals previous model" begin
        for map in ("no_line_1.pddl","no_line_2.pddl","yes_line_8.pddl","new_maybe_5.pddl"), deposited in (false,true)
            state,problem=world(map);deposited && filled!(state,1)
            pairs = [(L0,Budget0),(L0,Budget0Deep)]
            HAVE_BASELINE && append!(pairs,[(BeforeBudget,Budget7),(BeforeBudgetL2,Budget7L2)])
            for pair in pairs
                observations=Any[]
                for mod in pair
                    context=mod.ParkingContext(first(world(map)),problem)
                    cost=mod.build_steps_to_go_estimator();p=mod.build_agent_policies(DOMAIN,cost)
                    Random.seed!(998)
                    result=mod.simulation_step(state,p,DOMAIN,collect(1:8),cost;parking=context)
                    push!(observations,(result=copy(result),next_rng=rand(UInt64)))
                end
                @test observations[1]==observations[2]
            end
        end
    end
end
