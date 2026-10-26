# Experimental assumptions. Defaults preserve the frozen hard-wall reference.
const CROWD_PLACEMENT = lowercase(strip(get(ENV,"CROWD_PLACEMENT","static")))
CROWD_PLACEMENT in ("static","ballistic") || error("CROWD_PLACEMENT must be static|ballistic")
const OCCUPANCY_COST = parse(Float64,strip(get(ENV,"OCCUPANCY_COST","Inf")))
(!isnan(OCCUPANCY_COST) && OCCUPANCY_COST>=0) || error("OCCUPANCY_COST must be nonnegative or Inf")
const UNREACHABLE_POLICY = lowercase(strip(get(ENV,"UNREACHABLE_POLICY","uniform")))
UNREACHABLE_POLICY in ("uniform","wait","follow") || error("UNREACHABLE_POLICY must be uniform|wait|follow")
const NAVIGATION = lowercase(strip(get(ENV,"NAVIGATION","exact")))
const NAVIGATION_HORIZON = if NAVIGATION=="exact"
    -1
elseif NAVIGATION=="manhattan"
    0
elseif startswith(NAVIGATION,"lookahead:")
    occursin(r"^lookahead:\d+$",NAVIGATION) || error("NAVIGATION horizon must be an integer")
    value=parse(Int,split(NAVIGATION,':')[2])
    0<=value<=1000 || error("Navigation action horizon must be 0..1000")
    value
else
    error("NAVIGATION must be exact|manhattan|lookahead:K")
end
const KNOBS_ACTIVE = CROWD_PLACEMENT!="static" || isfinite(OCCUPANCY_COST) ||
                     UNREACHABLE_POLICY!="uniform" || NAVIGATION!="exact"

"Update previous observed positions only at a completed round boundary."
function remember_round(state::State, observation::State)
    CROWD_PLACEMENT=="ballistic" || return state
    result=copy(state)
    for k in agents_in_state(state)
        result[Compound(Symbol("previous-x"),Term[AGENTS[k]])]=observation[XLOC[k]]
        result[Compound(Symbol("previous-y"),Term[AGENTS[k]])]=observation[YLOC[k]]
    end
    return result
end

function ballistic_destination(observation::State,k::Int,domain::Domain)
    x,y=observation[XLOC[k]],observation[YLOC[k]]
    px=observation[Compound(Symbol("previous-x"),Term[AGENTS[k]])]
    py=observation[Compound(Symbol("previous-y"),Term[AGENTS[k]])]
    dx,dy=x-px,y-py
    abs(dx)+abs(dy)==1 || return (x,y)
    name=dx==1 ? :right : dx==-1 ? :left : dy==1 ? :down : :up
    action=Compound(name,Term[AGENTS[k]])
    # Intentions use the common observation, never the executed prefix.
    return PDDL.available(domain,observation,action) ? (x+dx,y+dy) : (x,y)
end

function experimental_projection(state::State,k::Int,domain::Domain;
        observation::State=state,predicted=Int[],parking=nothing)
    present=agents_in_state(state)
    locations=Dict(n=>(state[XLOC[n]],state[YLOC[n]]) for n in present)
    if CROWD_PLACEMENT=="ballistic"
        for n in PLAY_ORDER
            (n==k || !(n in present) || n in predicted) && continue
            parking!==nothing && state[HAS_FILLED[n]] &&
                (state[XLOC[n]],state[YLOC[n]])==parking.targets[n] && continue
            target=ballistic_destination(observation,n,domain)
            any(j!=n && p==target for (j,p) in locations) || (locations[n]=target)
        end
    end
    static=copy(BitMatrix(state[pddl"(walls)"]))
    occupied=falses(size(static));permanent=falses(size(static));costs=zeros(Float64,size(static))
    for n in present
        n==k && continue
        x,y=locations[n];occupied[y,x]=true
        parked=parking!==nothing && state[HAS_FILLED[n]] &&
               (state[XLOC[n]],state[YLOC[n]])==parking.targets[n]
        permanent[y,x] |= parked
        remaining=state[HAS_WATER2[n]] ? 1 : state[HAS_WATER1[n]] ? 2 : 0
        costs[y,x]=parked ? Inf : max(costs[y,x],OCCUPANCY_COST,Float64(remaining))
    end
    objects=PDDL.get_objtypes(state)
    for n in present;n==k || delete!(objects,AGENTS[n]);end
    fluents=Dict{Term,Any}()
    for (obj,kind) in objects
        kind==:agent && continue
        fluents[Compound(:xloc,Term[obj])]=state[Compound(:xloc,Term[obj])]
        fluents[Compound(:yloc,Term[obj])]=state[Compound(:yloc,Term[obj])]
    end
    fluents[pddl"(walls)"]=static .| occupied
    fluents[pddl"(nav-static)"]=static
    fluents[pddl"(nav-permanent)"]=permanent
    fluents[pddl"(nav-costs)"]=costs
    for term in (XLOC[k],YLOC[k],HAS_FILLED[k],HAS_WATER1[k],HAS_WATER2[k],HAS_WATER3[k])
        fluents[term]=state[term]
    end
    return initstate(domain,objects,fluents)
end

"Exact or finite-horizon cost in the declared belief geometry, not real crowd time."
struct ExperimentalNavigation <: SymbolicPlanners.Heuristic end

function navigation_geometry(state::State;ignore_mobile=false)
    walls=BitMatrix(state[pddl"(walls)"])
    static=state[pddl"(nav-static)"]
    static=size(static)==size(walls) ? BitMatrix(static) : walls
    costs=state[pddl"(nav-costs)"]
    costs=size(costs)==size(walls) ? Matrix{Float64}(costs) : zeros(Float64,size(walls))
    permanent=state[pddl"(nav-permanent)"]
    permanent=size(permanent)==size(walls) ? BitMatrix(permanent) : falses(size(walls))
    passable=.!static .& .!permanent
    wells=[get_obj_loc(state,o) for o in PDDL.get_objects(state,:well)]
    tanks=[get_obj_loc(state,o) for o in PDDL.get_objects(state,:tank)]
    for (x,y) in vcat(wells,tanks);passable[y,x]=false;end
    ignore_mobile && (costs=zeros(Float64,size(walls)))
    return passable,costs,wells,tanks
end

function service_coordinates(objects,width,height)
    result=Tuple{Int,Int}[]
    for (x,y) in objects,(dx,dy) in ((0,-1),(0,1),(-1,0),(1,0))
        nx,ny=x+dx,y+dy
        1<=nx<=width && 1<=ny<=height && push!(result,(nx,ny))
    end
    return unique(result)
end

function straight_line_tables(wells,tanks,width,height)
    wc=service_coordinates(wells,width,height);tc=service_coordinates(tanks,width,height)
    full=fill(Inf,height,width);empty=fill(Inf,height,width)
    for y in 1:height,x in 1:width
        full[y,x]=minimum((abs(x-tx)+abs(y-ty)+1.0 for (tx,ty) in tc);init=Inf)
    end
    for y in 1:height,x in 1:width
        empty[y,x]=minimum((abs(x-wx)+abs(y-wy)+3.0+full[wy,wx] for (wx,wy) in wc);init=Inf)
    end
    return empty,full
end

function navigation_distance(state::State,agent::Const;ignore_mobile=false,horizon=NAVIGATION_HORIZON)
    state[Compound(Symbol("has-filled"),Term[agent])] && return 0.0
    passable,costs,wells,tanks=navigation_geometry(state;ignore_mobile=ignore_mobile)
    height,width=size(passable);x,y=get_obj_loc(state,agent)
    f=[state[Compound(Symbol("has-water$i"),Term[agent])] for i in 1:3]
    phase= f==[false,false,false] ? 0 : f==[true,false,false] ? 1 : f==[true,true,false] ? 2 : f==[false,false,true] ? 3 : -1
    phase<0 && return 0.0
    adjacent(cx,cy,objects)=any(abs(cx-ox)+abs(cy-oy)==1 for (ox,oy) in objects)
    lower_empty,lower_full=horizon>=0 ? straight_line_tables(wells,tanks,width,height) : (nothing,nothing)
    function lower(cx,cy,p)
        p==0 && return lower_empty[cy,cx]
        p==3 && return lower_full[cy,cx]
        return adjacent(cx,cy,wells) ? 3.0-p+lower_full[cy,cx] : Inf
    end
    horizon==0 && return lower(x,y,phase)
    start=(x,y,phase,0)
    queue=SymbolicPlanners.PriorityQueue{NTuple{4,Int},Float64}()
    queue[start]=0.0
    # Pareto dominance in (actions spent,cost) prunes loops in bounded search.
    layers=horizon<0 ? 1 : horizon+1
    best=fill(Inf,height,width,4,layers);best[y,x,phase+1,1]=0.0
    answer=Inf
    while !isempty(queue)
        node=SymbolicPlanners.dequeue!(queue);cx,cy,p,depth=node
        layer=horizon<0 ? 1 : depth+1;g=best[cy,cx,p+1,layer]
        g>=answer && continue
        if p==3 && adjacent(cx,cy,tanks);answer=min(answer,g+1.0);end
        if horizon>=0 && depth==horizon
            answer=min(answer,g+lower(cx,cy,p));continue
        end
        nexts=Tuple{Int,Int,Int,Float64}[]
        if p in (0,3)
            for (dx,dy) in ((0,-1),(0,1),(-1,0),(1,0))
                nx,ny=cx+dx,cy+dy
                1<=nx<=width && 1<=ny<=height && passable[ny,nx] && isfinite(costs[ny,nx]) &&
                    push!(nexts,(nx,ny,p,1.0+costs[ny,nx]))
            end
        end
        p<3 && adjacent(cx,cy,wells) && push!(nexts,(cx,cy,p+1,1.0))
        for (nx,ny,np,edge) in nexts
            nd=horizon<0 ? 0 : depth+1;nl=horizon<0 ? 1 : nd+1;ng=g+edge
            any(best[ny,nx,np+1,i]<=ng for i in 1:nl) && continue
            best[ny,nx,np+1,nl]=ng;queue[(nx,ny,np,nd)]=ng
        end
    end
    return answer
end

function SymbolicPlanners.compute(::ExperimentalNavigation,domain::Domain,state::State,spec::SymbolicPlanners.Specification)
    agents=_water_goal_agents(spec)
    agents===nothing && return 0.0
    isempty(agents) && return 0.0
    present=PDDL.get_objects(state,:agent)
    any(a->!(a in present),agents) && return 0.0
    return maximum(navigation_distance(state,a) for a in agents)
end

function recover_unreachable(policy::BoltzmannPolicy,state::State,pairs)
    actor=first(pairs).first.args[1]
    wait=Compound(:wait,Term[actor]);actions=first.(pairs)
    if UNREACHABLE_POLICY=="follow"
        values=Float64[]
        for action in actions
            next=transition(policy.policy.domain,state,action)
            push!(values,-1.0-navigation_distance(next,actor;ignore_mobile=true))
        end
        if any(isfinite,values)
            fixed=RolloutActionValues(Pair{Term,Float64}[a=>v for (a,v) in zip(actions,values)])
            return SymbolicPlanners.get_action(BoltzmannPolicy(fixed,policy.temperature,policy.rng),state)
        end
    end
    wait in actions && return wait
    # Partially loaded actors cannot wait; preserve their legal task actions.
    fixed=RolloutActionValues(Pair{Term,Float64}[a=>0.0 for a in actions])
    return SymbolicPlanners.get_action(BoltzmannPolicy(fixed,policy.temperature,policy.rng),state)
end

choose_policy_action(policy::BoltzmannPolicy,state::State) = UNREACHABLE_POLICY=="uniform" ?
    SymbolicPlanners.get_action(policy,state) : first(shallow_action_diagnostics(policy,state))
