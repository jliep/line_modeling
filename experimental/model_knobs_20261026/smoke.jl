using PDDL,PlanningDomains,SymbolicPlanners,Random
ENV["OCCUPANCY_COST"]="2";ENV["NAVIGATION"]="lookahead:4"
ENV["UNREACHABLE_POLICY"]="follow";ENV["CROWD_PLACEMENT"]="ballistic"
ENV["FINISH_BEHAVIOR"]="park";ENV["ZAP"]="false";ENV["DEPTH"]="2";ENV["LEVEL"]="0"
ENV["WRITE_SNAPSHOT"]="false"
module New;include(joinpath(@__DIR__,"src/main.jl"));end
d=PlanningDomains.load_domain(New.DOMAIN_FILE)
p=PlanningDomains.load_problem(joinpath(New.MAPS_DIR,"no_line_2.pddl"))
s=initstate(d,p);parking=New.ParkingContext(s,p)
c=New.build_steps_to_go_estimator();policies=New.build_agent_policies(d,c)
Random.seed!(21235)
for t in 1:2
    global s=New.simulation_step(s,policies,d,collect(1:8),c;parking=parking,t=t,log_io=stdout)
end
println("Experimental combined smoke completed")
