using Test, Random, PDDL, PlanningDomains, SymbolicPlanners
const TARGET_SRC = get(ENV,"LINES_TARGET_SRC",normpath(joinpath(@__DIR__,"..","src")))
const BASELINE_SRC = get(ENV,"LINES_SELECTOR_BASELINE_SRC","")
ENV["FINISH_BEHAVIOR"]="park";ENV["ZAP"]="false";ENV["STUCK_PATIENCE"]="0"
ENV["WRITE_SNAPSHOT"]="false";ENV["TRAJECTORY_LEVEL"]="none";ENV["TEMPERATURE"]="0.0001"
ENV["PREDICTION_SELECTION"]="nearest";ENV["PREDICTION_BUDGET"]="0";ENV["DEPTH"]="0";ENV["LEVEL"]="0"
module L0;include(joinpath(Main.TARGET_SRC,"main.jl"));end
ENV["DEPTH"]="1"
module Nearest0;include(joinpath(Main.TARGET_SRC,"main.jl"));end
ENV["PREDICTION_SELECTION"]="queue";ENV["LEVEL"]="5"
module Queue0;include(joinpath(Main.TARGET_SRC,"main.jl"));end
ENV["PREDICTION_BUDGET"]="7";ENV["LEVEL"]="1"
module Queue7;include(joinpath(Main.TARGET_SRC,"main.jl"));end
ENV["PREDICTION_SELECTION"]="nearest"
module Nearest7;include(joinpath(Main.TARGET_SRC,"main.jl"));end
ENV["PREDICTION_BUDGET"]="1"
module Nearest1L2;include(joinpath(Main.TARGET_SRC,"main.jl"));end
ENV["PREDICTION_SELECTION"]="queue"
module Queue1L2;include(joinpath(Main.TARGET_SRC,"main.jl"));end
ENV["PREDICTION_BUDGET"]="2";ENV["PREDICTION_SELECTION"]="nearest";ENV["LEVEL"]="0"
module Nearest2;include(joinpath(Main.TARGET_SRC,"main.jl"));end
module Before2
    if !isempty(Main.BASELINE_SRC);include(joinpath(Main.BASELINE_SRC,"main.jl"));end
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
function SymbolicPlanners.get_action_values(p::Probe,s::State)
    push!(p.seen,(k=p.k,walls=copy(s[pddl"(walls)"])))
    legal=Set(PDDL.available(DOMAIN,s))
    for name in (:up,:right,:down,:left,:wait)
        a=act(name,p.k)
        a in legal && return Dict{Term,Float64}(a=>0.)
    end
    error("No probe action")
end
function probes()
    seen=Any[]
    return [BoltzmannPolicy(Probe(k,seen),.0001) for k in 1:8],seen
end
function step_record(mod,state,initial,problem;native=false)
    cost=native ? mod.build_steps_to_go_estimator() : nothing
    p,seen=native ? (mod.build_agent_policies(DOMAIN,cost),Any[]) : probes()
    context=mod.ParkingContext(initial,problem)
    Random.seed!(439)
    after=mod.simulation_step(state,p,DOMAIN,collect(1:8),cost;parking=context)
    return (state=copy(after),seen=copy(seen),next_rng=rand(UInt64))
end
@testset "prediction identity selection" begin
    @test Nearest7.normalize_prediction_selection("nearest")=="nearest_predecessors_manhattan_v1"
    @test Queue7.normalize_prediction_selection(" QUEUE ")=="immediate_predecessors_order_v1"
    @test Queue7.normalize_prediction_selection(Queue7.PREDICTION_SELECTION)==Queue7.PREDICTION_SELECTION
    @test_throws ArgumentError Queue7.normalize_prediction_selection("first_agents")
    @testset "queue is immediate priority predecessors, not smallest identities or geometry" begin
        state,_=world("no_line_1.pddl")
        for order in (collect(1:8),[7,3,1,6,2,5,4,8]),idx in 1:8,budget in 0:7
            expected=collect(max(1,idx-budget):(idx-1))
            before=copy(state);Random.seed!(12);next=rand(UInt64);Random.seed!(12)
            actual=Queue7.prediction_predecessors(state,order[idx],order,idx;budget=budget)
            @test actual==expected
            @test state==before && rand(UInt64)==next
        end
        @test Queue7.prediction_predecessors(state,8,collect(1:8),8;budget=2)==[6,7]
        @test_throws ArgumentError Queue7.prediction_predecessors(state,8,collect(1:8),8;selection="invalid")
    end
    @testset "recursive actors share the selector without leaking private forecasts" begin
        full,problem=world("no_line_1.pddl")
        state=L0.remove_agents(full,DOMAIN,collect(5:8))
        for (k,x) in enumerate((6,10,8,5));state[L0.XLOC[k]],state[L0.YLOC[k]]=x,5;end
        p,seen=probes();before=copy(state)
        q=Queue1L2.build_planning_state_d1(state,4,DOMAIN,p,[1,2,3,4],4,1;parking=Queue1L2.ParkingContext(full,problem))
        @test [r.k for r in seen]==[2,3]
        @test seen[2].walls[4,10]
        @test q[pddl"(walls)"][5,10] && !q[pddl"(walls)"][4,10]
        @test q[pddl"(walls)"][4,8]
        p,seen=probes()
        n=Nearest1L2.build_planning_state_d1(state,4,DOMAIN,p,[1,2,3,4],4,1;parking=Nearest1L2.ParkingContext(full,problem))
        @test [r.k for r in seen]==[1]
        @test n[pddl"(walls)"][4,6] && n[pddl"(walls)"][5,8]
        @test state==before
    end
    @testset "zero equals L0 and full agrees for both selectors" begin
        for map in L0.CANONICAL_MAP_FILES,deposited in (false,true)
            initial,problem=world(map);state=copy(initial)
            if deposited;state[L0.HAS_FILLED[1]]=true;end
            @test step_record(L0,state,initial,problem)==step_record(Nearest0,state,initial,problem)==step_record(Queue0,state,initial,problem)
            @test step_record(Nearest7,state,initial,problem)==step_record(Queue7,state,initial,problem)
            if isdefined(Before2,:simulation_step)
                @test step_record(Before2,state,initial,problem)==step_record(Nearest2,state,initial,problem)
            end
        end
    end
    @testset "native sampler states and RNG" begin
        pairs=[(L0,Queue0),(Nearest0,Queue0),(Nearest7,Queue7)]
        isdefined(Before2,:simulation_step) && push!(pairs,(Before2,Nearest2))
        for map in ("no_line_2.pddl","yes_line_8.pddl"),pair in pairs
            initial,problem=world(map)
            @test step_record(pair[1],initial,initial,problem;native=true)==step_record(pair[2],initial,initial,problem;native=true)
        end
    end
end
