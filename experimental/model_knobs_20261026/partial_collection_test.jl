using PDDL,PlanningDomains,SymbolicPlanners,Test
ENV["OCCUPANCY_COST"]="2";ENV["NAVIGATION"]="exact"
ENV["CROWD_PLACEMENT"]="static";ENV["UNREACHABLE_POLICY"]="uniform"
ENV["FINISH_BEHAVIOR"]="park";ENV["ZAP"]="false"
module New;include(joinpath(@__DIR__,"src/main.jl"));end
d=PlanningDomains.load_domain(New.DOMAIN_FILE)
p=PlanningDomains.load_problem(joinpath(New.MAPS_DIR,"no_line_2.pddl"))
s=initstate(d,p);parking=New.ParkingContext(s,p)
s[New.XLOC[1]]=7;s[New.YLOC[1]]=5
@test PDDL.available(d,s,pddl"(collect1 agent1 well3)")
costs=Float64[]
@testset "Partial phases and cached completion" begin
    for phase in 0:3
        s[New.HAS_WATER1[1]]=phase in (1,2)
        s[New.HAS_WATER2[1]]=phase==2
        s[New.HAS_WATER3[1]]=phase==3
        view=New.project_others_to_walls(s,1,d;parking=parking)
        push!(costs,New.navigation_distance(view,New.AGENTS[1]))
        @test isfinite(last(costs))
        @test New.navigation_distance(view,New.AGENTS[1];horizon=0)<=last(costs)
        @test New.navigation_distance(view,New.AGENTS[1];horizon=80)==last(costs)
    end
    @test costs[1]-costs[2]==costs[2]-costs[3]==costs[3]-costs[4]==1.0
    s[New.HAS_FILLED[1]]=true;s[New.HAS_WATER3[1]]=false
    view=New.project_others_to_walls(s,1,d;parking=parking)
    @test New.navigation_distance(view,New.AGENTS[1])==0
end
