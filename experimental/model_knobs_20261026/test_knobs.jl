using PDDL,PlanningDomains,SymbolicPlanners,Random,Test
const HERE=@__DIR__
const REFERENCE_SRC = isfile(joinpath(HERE,"../../cluster/comprehensive_20261026/bundle/src/main.jl")) ?
    normpath(joinpath(HERE,"../../cluster/comprehensive_20261026/bundle/src")) :
    normpath(joinpath(HERE,"../comprehensive_20261026/bundle/src"))
ENV["FINISH_BEHAVIOR"]="park";ENV["ZAP"]="false";ENV["DEPTH"]="1";ENV["LEVEL"]="0"
ENV["PREDICTION_BUDGET"]="7";ENV["PREDICTION_SELECTION"]="nearest";ENV["WRITE_SNAPSHOT"]="false"
ENV["CROWD_PLACEMENT"]="static";ENV["OCCUPANCY_COST"]="Inf";ENV["UNREACHABLE_POLICY"]="uniform";ENV["NAVIGATION"]="exact"
module Reference;include(joinpath(Main.REFERENCE_SRC,"main.jl"));end
module Default;include(joinpath(Main.HERE,"src/main.jl"));end
ENV["OCCUPANCY_COST"]="2"
module Soft;include(joinpath(Main.HERE,"src/main.jl"));end
ENV["NAVIGATION"]="manhattan"
module Manhattan;include(joinpath(Main.HERE,"src/main.jl"));end
ENV["NAVIGATION"]="lookahead:4"
module Limited;include(joinpath(Main.HERE,"src/main.jl"));end
ENV["NAVIGATION"]="exact";ENV["OCCUPANCY_COST"]="Inf";ENV["UNREACHABLE_POLICY"]="wait"
module Wait;include(joinpath(Main.HERE,"src/main.jl"));end
ENV["UNREACHABLE_POLICY"]="follow"
module Follow;include(joinpath(Main.HERE,"src/main.jl"));end
ENV["UNREACHABLE_POLICY"]="uniform";ENV["CROWD_PLACEMENT"]="ballistic";ENV["OCCUPANCY_COST"]="2"
module Ballistic;include(joinpath(Main.HERE,"src/main.jl"));end
ENV["DEPTH"]="2"
module BallisticRoll;include(joinpath(Main.HERE,"src/main.jl"));end

function world(mod,map="no_line_2.pddl")
    domain=PlanningDomains.load_domain(mod.DOMAIN_FILE)
    problem=PlanningDomains.load_problem(joinpath(mod.MAPS_DIR,map))
    state=initstate(domain,problem);parking=mod.ParkingContext(state,problem)
    cost=mod.build_steps_to_go_estimator();policies=mod.build_agent_policies(domain,cost)
    return domain,state,cost,policies,parking
end

struct WeightedGoal <: SymbolicPlanners.Goal
    terms::Vector{Term}
    penalties::Matrix{Float64}
end
SymbolicPlanners.get_goal_terms(g::WeightedGoal)=g.terms
SymbolicPlanners.set_goal_terms(g::WeightedGoal,t)=WeightedGoal(t,g.penalties)
SymbolicPlanners.is_goal(g::WeightedGoal,d::Domain,s::State)=satisfy(d,s,g.terms)
SymbolicPlanners.is_violated(::WeightedGoal,::Domain,::State)=false
function SymbolicPlanners.get_cost(g::WeightedGoal,d::Domain,s::State,a::Term,next::State)
    a.name in (:up,:down,:left,:right) || return 1.0
    who=a.args[1]
    return 1.0+g.penalties[next[Compound(:yloc,Term[who])],next[Compound(:xloc,Term[who])]]
end

# Independent oracle: real PDDL actions, uninformed search and destination costs.
function oracle(mod,domain,view,k)
    relaxed=copy(view)
    permanent=BitMatrix(view[pddl"(nav-permanent)"])
    costs=Matrix{Float64}(view[pddl"(nav-costs)"])
    relaxed[pddl"(walls)"]=BitMatrix(view[pddl"(nav-static)"]) .| permanent .| isinf.(costs)
    goal=WeightedGoal(Term[mod.HAS_FILLED[k]],costs)
    solution=SymbolicPlanners.UniformCostPlanner()(domain,relaxed,goal)
    solution isa SymbolicPlanners.NullSolution && return Inf
    total=0.0;cursor=relaxed
    for action in solution.plan
        next=transition(domain,cursor,action)
        total+=SymbolicPlanners.get_cost(goal,domain,cursor,action,next);cursor=next
    end
    @test cursor[mod.HAS_FILLED[k]]
    return total
end

@testset "Defaults preserve current native policy and RNG" begin
    @test !Default.KNOBS_ACTIVE
    for map in Default.CANONICAL_MAP_FILES
        d,s,c,p,parking=world(Reference,map);dn,sn,cn,pn,parkn=world(Default,map)
        Random.seed!(811);a=Reference.simulation_step(s,p,d,collect(1:8),c;parking=parking);ra=rand()
        Random.seed!(811);b=Default.simulation_step(sn,pn,dn,collect(1:8),cn;parking=parkn);rb=rand()
        @test a==b;@test ra==rb
    end
end

@testset "Weighted distances match independent PDDL uniform-cost search" begin
    for map in ("no_line_2.pddl","yes_line_8.pddl","maybe_6.pddl","9esque.pddl"),k in (1,8),loaded in (false,true)
        d,s,c,p,parking=world(Soft,map)
        loaded && (s[Soft.HAS_WATER3[k]]=true)
        before=copy(s)
        view=Soft.project_others_to_walls(s,k,d;parking=parking)
        actual=Soft.navigation_distance(view,Soft.AGENTS[k])
        @test actual==oracle(Soft,d,view,k)
        @test s==before
        @test any(view[pddl"(walls)"] .!= view[pddl"(nav-static)"])
        for action in PDDL.available(d,view)
            if action.name in (:up,:down,:left,:right)
                next=transition(d,view,action)
                @test !view[pddl"(walls)"][next[Soft.YLOC[k]],next[Soft.XLOC[k]]]
            end
        end
        h0=Soft.navigation_distance(view,Soft.AGENTS[k];horizon=0)
        h2=Soft.navigation_distance(view,Soft.AGENTS[k];horizon=2)
        h4=Soft.navigation_distance(view,Soft.AGENTS[k];horizon=4)
        @test h0<=h2<=h4<=actual
        @test Soft.navigation_distance(view,Soft.AGENTS[k];horizon=80)==actual
    end
end

@testset "Service delay and permanent parking are distinct" begin
    d,s,c,p,parking=world(Soft)
    s[Soft.HAS_WATER1[2]]=true
    view=Soft.project_others_to_walls(s,1,d;parking=parking)
    @test view[pddl"(nav-costs)"][s[Soft.YLOC[2]],s[Soft.XLOC[2]]]==2.0
    s[Soft.HAS_FILLED[2]]=true;s[Soft.HAS_WATER1[2]]=false
    moving=Soft.project_others_to_walls(s,1,d;parking=parking)
    @test isfinite(moving[pddl"(nav-costs)"][s[Soft.YLOC[2]],s[Soft.XLOC[2]]])
    s[Soft.XLOC[2]],s[Soft.YLOC[2]]=parking.targets[2]
    parked=Soft.project_others_to_walls(s,1,d;parking=parking)
    @test isinf(parked[pddl"(nav-costs)"][s[Soft.YLOC[2]],s[Soft.XLOC[2]]])
    @test parked[pddl"(nav-permanent)"][s[Soft.YLOC[2]],s[Soft.XLOC[2]]]
end

@testset "Wait and follow only replace truly blind decisions" begin
    for mod in (Wait,Follow)
        d,s,c,p,parking=world(mod,"yes_line_8.pddl")
        Random.seed!(51235)
        view=mod.build_planning_state_d1(s,2,d,p,collect(1:8),2,0;parking=parking)
        qs=collect(SymbolicPlanners.get_action_values(p[2],view))
        @test all(v->last(v)==-Inf,qs)
        Random.seed!(19);action,stats=mod.shallow_action_diagnostics(p[2],view)
        @test stats.blind
        @test PDDL.available(d,view,action)
        mod===Wait && @test action==pddl"(wait agent2)"
        # A partial collector has no wait action; recovery must remain legal.
        service_objects=vcat(PDDL.get_objects(s,:well),PDDL.get_objects(s,:tank))
        service_positions=Set(mod.get_obj_loc(s,o) for o in service_objects)
        peer_positions=Set((s[mod.XLOC[k]],s[mod.YLOC[k]]) for k in 1:8 if k!=2)
        locations=Tuple{Int,Int}[]
        for well in PDDL.get_objects(s,:well)
            wx,wy=mod.get_obj_loc(s,well)
            for (dx,dy) in ((0,-1),(0,1),(-1,0),(1,0))
                nx,ny=wx+dx,wy+dy
                if 1<=nx<=size(s[pddl"(walls)"],2) && 1<=ny<=size(s[pddl"(walls)"],1) && !s[pddl"(walls)"][ny,nx] &&
                    !((nx,ny) in service_positions) && !((nx,ny) in peer_positions)
                    push!(locations,(nx,ny))
                end
            end
        end
        @test !isempty(locations)
        s[mod.XLOC[2]],s[mod.YLOC[2]]=first(locations)
        s[mod.HAS_WATER1[2]]=true
        v=mod.project_others_to_walls(s,2,d;parking=parking)
        action=mod.choose_policy_action(p[2],v)
        @test PDDL.available(d,v,action)
        @test action.name!=:wait
    end
end

@testset "Ballistic history is observed, private and not double extrapolated" begin
    d,s,c,p,parking=world(Ballistic)
    for k in 1:8
        s[Compound(Symbol("previous-x"),Term[Ballistic.AGENTS[k]])]=s[Ballistic.XLOC[k]]
        s[Compound(Symbol("previous-y"),Term[Ballistic.AGENTS[k]])]=s[Ballistic.YLOC[k]]
    end
    static=.!BitMatrix(s[pddl"(walls)"])
    for kind in (:well,:tank),o in PDDL.get_objects(s,kind)
        ox,oy=Ballistic.get_obj_loc(s,o);static[oy,ox]=false
    end
    peers=Set((s[Ballistic.XLOC[k]],s[Ballistic.YLOC[k]]) for k in 1:8 if k!=2)
    candidates=Tuple{Int,Int,Int,Int}[]
    for y in 2:size(static,1)-1,x in 2:size(static,2)-1,(dx,dy) in ((1,0),(0,1))
        cells=((x-dx,y-dy),(x,y),(x+dx,y+dy))
        all(static[cy,cx] && !((cx,cy) in peers) for (cx,cy) in cells) && push!(candidates,(x,y,dx,dy))
    end
    @test !isempty(candidates)
    x,y,dx,dy=first(candidates)
    s[Ballistic.XLOC[2]]=x;s[Ballistic.YLOC[2]]=y
    s[Compound(Symbol("previous-x"),Term[Ballistic.AGENTS[2]])]=x-dx
    s[Compound(Symbol("previous-y"),Term[Ballistic.AGENTS[2]])]=y-dy
    before=copy(s)
    view=Ballistic.project_others_to_walls(s,1,d;parking=parking)
    @test view[pddl"(walls)"][y+dy,x+dx]
    @test !view[pddl"(walls)"][y,x]
    predicted=Ballistic.project_others_to_walls(s,1,d;parking=parking,predicted=[2])
    @test predicted[pddl"(walls)"][y,x]
    @test !predicted[pddl"(walls)"][y+dy,x+dx]
    @test s==before
    s[Ballistic.HAS_WATER1[2]]=true
    @test Ballistic.ballistic_destination(s,2,d)==(x,y)
    after=Ballistic.remember_round(s,before)
    @test after[Compound(Symbol("previous-x"),Term[Ballistic.AGENTS[2]])]==before[Ballistic.XLOC[2]]
    @test before[Compound(Symbol("previous-x"),Term[Ballistic.AGENTS[2]])]==x-dx
    @test s[Compound(Symbol("previous-x"),Term[Ballistic.AGENTS[2]])]==x-dx
    s[Ballistic.HAS_WATER1[2]]=false;s[Ballistic.HAS_FILLED[2]]=true
    s[Ballistic.XLOC[2]],s[Ballistic.YLOC[2]]=parking.targets[2]
    s[Compound(Symbol("previous-x"),Term[Ballistic.AGENTS[2]])]=s[Ballistic.XLOC[2]]-1
    s[Compound(Symbol("previous-y"),Term[Ballistic.AGENTS[2]])]=s[Ballistic.YLOC[2]]
    parked=Ballistic.project_others_to_walls(s,1,d;parking=parking)
    @test parked[pddl"(nav-permanent)"][s[Ballistic.YLOC[2]],s[Ballistic.XLOC[2]]]
end

@testset "Combined rollout completes rounds without violating physical occupancy" begin
    for mod in (Soft,Manhattan,Limited,Ballistic,BallisticRoll)
        d,s,c,p,parking=world(mod);original=copy(s)
        Random.seed!(21235)
        for t in 1:3
            previous=copy(s)
            s=mod.simulation_step(s,p,d,collect(1:8),c;parking=parking,t=t)
            @test length(unique((s[mod.XLOC[k]],s[mod.YLOC[k]]) for k in 1:8))==8
            if mod.CROWD_PLACEMENT=="ballistic"
                for k in 1:8
                    @test s[Compound(Symbol("previous-x"),Term[mod.AGENTS[k]])]==previous[mod.XLOC[k]]
                    @test s[Compound(Symbol("previous-y"),Term[mod.AGENTS[k]])]==previous[mod.YLOC[k]]
                end
            end
        end
        @test !original[mod.HAS_FILLED[1]]
    end
end
