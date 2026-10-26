using PDDL,PlanningDomains,SymbolicPlanners,Random,Test
ENV["CROWD_PLACEMENT"]="ballistic";ENV["OCCUPANCY_COST"]="2"
ENV["NAVIGATION"]="lookahead:4";ENV["UNREACHABLE_POLICY"]="uniform"
ENV["FINISH_BEHAVIOR"]="park";ENV["ZAP"]="false"
ENV["PREDICTION_BUDGET"]="7";ENV["PREDICTION_SELECTION"]="nearest"
module New;include(joinpath(@__DIR__,"src/main.jl"));end
struct Probe <: SymbolicPlanners.PolicySolution
    k::Int
    seen::Vector{Any}
    domain::PDDL.Domain
end
function SymbolicPlanners.get_action_values(policy::Probe,state::State)
    push!(policy.seen,(k=policy.k,walls=copy(state[pddl"(walls)"]),costs=copy(state[pddl"(nav-costs)"])))
    available=collect(PDDL.available(policy.domain,state))
    action=first(available)
    for name in (:right,:up,:down,:left,:wait)
        candidate=Compound(name,Term[New.AGENTS[policy.k]])
        if candidate in available;action=candidate;break;end
    end
    return Pair{Term,Float64}[action=>0.0]
end
d=PlanningDomains.load_domain(New.DOMAIN_FILE)
p=PlanningDomains.load_problem(joinpath(New.MAPS_DIR,"no_line_2.pddl"))
s=initstate(d,p);parking=New.ParkingContext(s,p)
for k in 1:8
    s[Compound(Symbol("previous-x"),Term[New.AGENTS[k]])]=s[New.XLOC[k]]
    s[Compound(Symbol("previous-y"),Term[New.AGENTS[k]])]=s[New.YLOC[k]]
end
s[Compound(Symbol("previous-x"),Term[New.AGENTS[1]])]=s[New.XLOC[1]]-1
seen=Any[];policies=[BoltzmannPolicy(Probe(k,seen,d),.0001) for k in 1:8]
prefix=transition(d,s,pddl"(right agent1)")
prefix[Compound(Symbol("previous-x"),Term[New.AGENTS[1]])]=1
before=copy(s)
@testset "Ballistic forecasts never receive execution-prefix history" begin
    for level in (0,1,2)
        empty!(seen);Random.seed!(92)
        New.predict_step(s,3,d,policies,collect(1:8),3,level;execution_state=s,parking=parking)
        first_seen=deepcopy(seen)
        empty!(seen);Random.seed!(92)
        New.predict_step(s,3,d,policies,collect(1:8),3,level;execution_state=prefix,parking=parking)
        @test seen==first_seen
        @test s==before
    end
    Random.seed!(92)
    imagined=New.simulate_round(s,d,policies,collect(1:8),1;parking=parking)
    for k in 1:8
        @test imagined[Compound(Symbol("previous-x"),Term[New.AGENTS[k]])]==s[New.XLOC[k]]
        @test imagined[Compound(Symbol("previous-y"),Term[New.AGENTS[k]])]==s[New.YLOC[k]]
    end
    @test s==before
end
