using Test, Random, PDDL, PlanningDomains, SymbolicPlanners

const TARGET_SRC = get(ENV, "LINES_TARGET_SRC", normpath(joinpath(@__DIR__, "..", "src")))
ENV["FINISH_BEHAVIOR"] = "park"
ENV["ZAP"] = "false"
ENV["STUCK_PATIENCE"] = "0"
ENV["DEPTH"] = "0"
ENV["LEVEL"] = "0"
ENV["TEMPERATURE"] = "0.0001"
ENV["EVAL_STEPCOST"] = "false"
ENV["TIEBREAK"] = "first"
ENV["WRITE_SNAPSHOT"] = "false"
ENV["TRAJECTORY_LEVEL"] = "none"
ENV["USE_TIMESTAMP"] = "false"
ENV["RUN_LABEL"] = "parking_unit_test"

module ParkingL0
    include(joinpath(Main.TARGET_SRC, "main.jl"))
end
ENV["DEPTH"] = "1"
module ParkingL1
    include(joinpath(Main.TARGET_SRC, "main.jl"))
end
ENV["LEVEL"] = "1"
module ParkingL2
    include(joinpath(Main.TARGET_SRC, "main.jl"))
end
ENV["DEPTH"] = "2"
module ParkingRollout
    include(joinpath(Main.TARGET_SRC, "main.jl"))
end

const Current = ParkingL0
const DOMAIN = PlanningDomains.load_domain(Current.DOMAIN_FILE)
const MOVES = Dict(:up => (0,-1), :down => (0,1), :left => (-1,0), :right => (1,0), :wait => (0,0))
const MODULES = (ParkingL0, ParkingL1, ParkingL2, ParkingRollout)
const ROUTE_RESULTS = NamedTuple[]

act(name, k) = Compound(name, Term[Current.AGENTS[k]])
position(state, k) = (state[Current.XLOC[k]], state[Current.YLOC[k]])
function move_agent!(state, k, xy)
    state[Current.XLOC[k]], state[Current.YLOC[k]] = xy
    return state
end
function mark_filled!(state, k)
    state[Current.HAS_FILLED[k]] = true
    state[Current.HAS_WATER1[k]] = false
    state[Current.HAS_WATER2[k]] = false
    state[Current.HAS_WATER3[k]] = false
    return state
end
function load_world(map)
    problem = PlanningDomains.load_problem(joinpath(Current.MAPS_DIR, map))
    state = initstate(DOMAIN, problem)
    return (; problem, state)
end
function subset_world(map, agents)
    source = load_world(map)
    state = Current.remove_agents(source.state, DOMAIN, [k for k in 1:8 if k ∉ agents])
    return (; source.problem, state, initial_state=source.state)
end

# Independent target oracle parses source text, never calling the production
# goal/finish target extraction. Named finish maps use finishN; all others use
# the agent coordinates in the problem goal, not the initial coordinates.
function source_targets(map)
    text = read(joinpath(Current.MAPS_DIR, map), String)
    initpart, goalpart = split(text, "(:goal"; limit=2)
    if map in ("no_line_1.pddl", "yes_line_7.pddl")
        part, prefix = initpart, "finish"
    else
        part, prefix = goalpart, "agent"
    end
    values = Tuple{Int,Int}[]
    for k in 1:8
        pair = Int[]
        for axis in ("xloc", "yloc")
            pattern = Regex("\\(=\\s*\\("*axis*" "*prefix*string(k)*"\\)\\s*(\\d+)\\)")
            matches = collect(eachmatch(pattern, part))
            @test length(matches) == 1
            push!(pair, parse(Int, only(matches).captures[1]))
        end
        push!(values, (pair[1], pair[2]))
    end
    return values
end

# Independent geometry includes every static movement restriction from the
# PDDL domain. Finish objects remain passable. Peers are optionally blocked.
function oracle_passable(state; focal=1, block_peers=false)
    passable = .!copy(BitMatrix(state[pddl"(walls)"]))
    for type in (:well, :tank), object in PDDL.get_objects(state, type)
        x = state[Compound(:xloc, Term[object])]
        y = state[Compound(:yloc, Term[object])]
        passable[y,x] = false
    end
    if block_peers
        for k in Current.agents_in_state(state)
            k == focal && continue
            x,y = position(state,k)
            passable[y,x] = false
        end
    end
    return passable
end

# Dijkstra's label-setting scan is deliberately different from the controller's
# BFS and tie order. It returns only optimal distance; the controller chooses
# its own route. No production distance function or context mask is consulted.
function exact_distance(passable, start, goal)
    height,width = size(passable)
    sx,sy = start; gx,gy = goal
    (1 <= sx <= width && 1 <= sy <= height && 1 <= gx <= width && 1 <= gy <= height) || return Inf
    (passable[sy,sx] && passable[gy,gx]) || return Inf
    distances = fill(typemax(Int), height, width)
    seen = falses(height,width)
    distances[sy,sx] = 0
    while true
        best, location = typemax(Int), nothing
        for index in CartesianIndices(passable)
            if passable[index] && !seen[index] && distances[index] < best
                best, location = distances[index], index
            end
        end
        location === nothing && return Inf
        y,x = Tuple(location)
        (x,y) == goal && return Float64(best)
        seen[location] = true
        for (nx,ny) in ((x+1,y),(x-1,y),(x,y+1),(x,y-1))
            if 1 <= nx <= width && 1 <= ny <= height && passable[ny,nx] && !seen[ny,nx]
                distances[ny,nx] = min(distances[ny,nx], best+1)
            end
        end
    end
end

struct NoCallPolicy <: PolicySolution end
SymbolicPlanners.get_action_values(::NoCallPolicy, state::State) =
    error("A deposited actor incorrectly reached its reasoning policy")
struct WaitPolicy <: PolicySolution
    k::Int
end
SymbolicPlanners.get_action_values(policy::WaitPolicy, state::State) = Dict{Term,Float64}(act(:wait,policy.k)=>0.0)
struct FillOncePolicy <: PolicySolution end
function SymbolicPlanners.get_action_values(::FillOncePolicy,state::State)
    state[Current.HAS_FILLED[1]] && error("A newly deposited actor called its old water policy")
    return Dict{Term,Float64}(Compound(:fill,Term[Current.AGENTS[1],Const(:tank1)])=>0.0)
end
nocall_policies() = [BoltzmannPolicy(NoCallPolicy(), 0.0001) for _ in 1:8]

struct CaptureCost
    views::Vector{Any}
end
function SymbolicPlanners.compute(cost::CaptureCost, domain::Domain, state::State, goal)
    push!(cost.views,copy(state))
    return 17.0
end

@testset "deterministic post-deposit parking" begin
    @testset "all 224 assignments and static routes are exact" begin
        @test length(Current.CANONICAL_MAP_FILES) == 28
        for map in Current.CANONICAL_MAP_FILES
            source = load_world(map)
            before = copy(source.state)
            rng = copy(Random.default_rng())
            context = Current.ParkingContext(source.state, source.problem)
            @test source.state == before
            @test Random.default_rng() == rng
            targets = source_targets(map)
            @test context.targets == targets
            @test length(unique(context.targets)) == 8
            passable = oracle_passable(source.state)
            @test context.passable == passable
            for k in 1:8
                target = targets[k]
                @test passable[target[2],target[1]]
                reference = exact_distance(passable, position(source.state,k), target)
                @test isfinite(reference)
                cursor = Current.remove_agents(source.state, DOMAIN, [j for j in 1:8 if j != k])
                mark_filled!(cursor,k)
                @test source.state == before
                count = 0
                while position(cursor,k) != target && count <= reference
                    previous = copy(cursor)
                    mask = copy(context.passable)
                    rng = copy(Random.default_rng())
                    action = Current.parking_action(cursor,k,DOMAIN,context)
                    @test cursor == previous
                    @test context.passable == mask
                    @test Random.default_rng() == rng
                    @test action in collect(PDDL.available(DOMAIN,cursor))
                    @test action.name ∈ (:up,:down,:left,:right)
                    cursor = transition(DOMAIN,cursor,action)
                    @test cursor[Current.HAS_FILLED[k]]
                    count += 1
                end
                @test position(cursor,k) == target
                @test count == reference
                # Parked agents remain present and absorbing; no complete
                # action or additional reasoning is required to stay there.
                parked = copy(cursor)
                for _ in 1:3
                    action = Current.parking_action(cursor,k,DOMAIN,context)
                    @test action == act(:wait,k)
                    cursor = transition(DOMAIN,cursor,action)
                    @test cursor == parked
                    @test k in Current.agents_in_state(cursor)
                end
                push!(ROUTE_RESULTS,(;map,agent=k,reference_distance=reference,parking_distance=count))
            end
        end
    end

    @testset "uniform-cost PDDL planner independently confirms route distances" begin
        for map in ("no_line_1.pddl","yes_line_7.pddl","10esque.pddl","new_maybe_5.pddl"), k in (1,8)
            source = subset_world(map,[k])
            state = mark_filled!(source.state,k)
            target = source_targets(map)[k]
            goal = MinStepsGoal(Term[
                PDDL.parse_pddl("(= (xloc agent$(k)) $(target[1]))"),
                PDDL.parse_pddl("(= (yloc agent$(k)) $(target[2]))")])
            solution = AStarPlanner(NullHeuristic();max_nodes=100_000)(DOMAIN,state,goal)
            @test solution.status == :success
            expected = exact_distance(oracle_passable(state),position(state,k),target)
            @test length(solution) == expected
        end
    end

    @testset "tie order, occupied targets, detours, and replanning" begin
        source = subset_world("no_line_1.pddl",[1,2])
        state = mark_filled!(source.state,1)
        context = Current.ParkingContext(source.initial_state,source.problem)
        move_agent!(state,1,(8,13))
        move_agent!(state,2,(5,10))
        @test context.targets[1] == (9,14)
        @test Current.parking_action(state,1,DOMAIN,context) == act(:down,1)
        move_agent!(state,2,(8,14))
        detour = Current.parking_action(state,1,DOMAIN,context)
        @test detour == act(:right,1)
        @test detour in collect(PDDL.available(DOMAIN,state))
        move_agent!(state,2,context.targets[1])
        blocked = copy(state)
        @test Current.parking_action(state,1,DOMAIN,context) == act(:wait,1)
        @test state == blocked
        move_agent!(state,2,(7,14))
        @test Current.parking_action(state,1,DOMAIN,context) == act(:down,1)
        # Equal left/right detours around a newly blocked direct path prefer
        # left; the context's original mask must not erase current walls.
        move_agent!(state,1,(9,12)); move_agent!(state,2,(5,10))
        walls = copy(state[pddl"(walls)"]); walls[13,9] = true
        state[pddl"(walls)"] = walls
        @test Current.parking_action(state,1,DOMAIN,context) == act(:left,1)
        northern = subset_world("yes_line_F.pddl",[1])
        mark_filled!(northern.state,1); move_agent!(northern.state,1,(9,2))
        northern_context = Current.ParkingContext(northern.initial_state,northern.problem)
        @test Current.parking_action(northern.state,1,DOMAIN,northern_context) == act(:up,1)
        # A target occupied in the supplied source map must be handled just as
        # any temporary occupancy, rather than failing context construction.
        occupied = load_world("no_line_C.pddl")
        mark_filled!(occupied.state,3)
        occupied_context = Current.ParkingContext(occupied.state,occupied.problem)
        @test occupied_context.targets[3] == position(occupied.state,8)
        @test Current.parking_action(occupied.state,3,DOMAIN,occupied_context) == act(:wait,3)
    end

    @testset "finished policies share round-start information across reasoning paths" begin
        source = subset_world("no_line_1.pddl",[1,2])
        state = source.state
        for k in (1,2); mark_filled!(state,k); end
        move_agent!(state,1,(8,14))
        move_agent!(state,2,(8,13))
        context = Current.ParkingContext(source.initial_state,source.problem)
        before = copy(state)
        policies = nocall_policies()
        expected = transition(DOMAIN,state,act(:right,1))
        # Agent 2's target is vacated in the execution prefix. It nevertheless
        # waits this round because that target was occupied in round_start.
        for model in MODULES, level in 0:3
            model_context = model.ParkingContext(source.initial_state,source.problem)
            rng = copy(Random.default_rng())
            predicted = model.predict_step(state,2,DOMAIN,policies,[1,2],2,level;
                                           execution_state=expected,parking=model_context)
            @test predicted == expected
            @test state == before
            @test Random.default_rng() == rng
            imagined = model.simulate_round(state,DOMAIN,policies,[1,2],level;parking=model_context)
            @test imagined == expected
            @test Random.default_rng() == rng
        end
        for model in MODULES
            model_context = model.ParkingContext(source.initial_state,source.problem)
            rng = copy(Random.default_rng())
            actual = model.simulation_step(state,policies,DOMAIN,[1,2],nothing;parking=model_context)
            @test actual == expected
            @test state == before
            @test Random.default_rng() == rng
            action = model.choose_forward_action(state,2,DOMAIN,policies,nothing,[1,2],2,2,1;parking=model_context)
            @test action == act(:wait,2)
            @test Random.default_rng() == rng
        end
        # On the next round the released target really is observed free.
        @test Current.parking_action(expected,2,DOMAIN,context) == act(:down,2)

        # A finished focal actor already has score zero. Even an unfinished
        # predecessor must not be sampled merely to evaluate that terminal
        # objective; NoCallPolicy makes an accidental forecast fail loudly.
        terminal = copy(state)
        terminal[Current.HAS_FILLED[1]] = false
        terminal_before = copy(terminal)
        for model in MODULES
            model_context = model.ParkingContext(source.initial_state,source.problem)
            cost = CaptureCost(Any[])
            rng = copy(Random.default_rng())
            @test model.evaluate_action(terminal,2,act(:left,2),DOMAIN,policies,
                                        [1,2],2,3,2,cost;parking=model_context) == 0.0
            @test isempty(cost.views)
            @test terminal == terminal_before
            @test Random.default_rng() == rng
        end
    end

    @testset "imagined parking participates in focal views and rollout evaluation" begin
        source = subset_world("no_line_1.pddl",[1,2,3])
        state = source.state
        for k in (1,2); mark_filled!(state,k); end
        move_agent!(state,1,(8,14)); move_agent!(state,2,(8,13)); move_agent!(state,3,(5,5))
        context = Current.ParkingContext(source.initial_state,source.problem)
        policies = BoltzmannPolicy[BoltzmannPolicy(k == 3 ? WaitPolicy(k) : NoCallPolicy(),0.0001) for k in 1:8]
        before = copy(state)
        for level in 0:3
            view = Current.build_planning_state_d1(state,3,DOMAIN,policies,[1,2,3],3,level;parking=context)
            @test view[pddl"(walls)"][14,9]
            @test view[pddl"(walls)"][13,8]
            @test !view[pddl"(walls)"][14,8]
            @test state == before
            for order in ([1,2,3],[3,1,2]), rounds in (1,2)
                cost = CaptureCost(Any[])
                score = Current.evaluate_action(state,3,act(:wait,3),DOMAIN,policies,order,
                                                findfirst(==(3),order),rounds,level,cost;parking=context)
                @test score == -17.0
                @test length(cost.views) == 1
                final = only(cost.views)
                @test final[pddl"(walls)"][14,9]
                @test final[pddl"(walls)"][rounds == 1 ? 13 : 14,8]
                @test state == before
            end
        end
    end

    @testset "competing parking intentions resolve by physical priority" begin
        source = subset_world("no_line_1.pddl",[1,2,3])
        state = source.state
        for k in (1,2,3); mark_filled!(state,k); end
        move_agent!(state,1,(7,13))
        move_agent!(state,2,(8,12))
        move_agent!(state,3,(7,14)) # already parked; closes actor1's lower route
        context = Current.ParkingContext(source.initial_state,source.problem)
        @test Current.parking_action(state,1,DOMAIN,context) == act(:right,1)
        @test Current.parking_action(state,2,DOMAIN,context) == act(:down,2)
        policies = nocall_policies()
        before = copy(state)
        for order in ([1,2,3],[2,1,3])
            winner,loser = order[1:2]
            first_action = Current.parking_action(state,winner,DOMAIN,context)
            expected = transition(DOMAIN,state,first_action)
            rng = copy(Random.default_rng())
            actual = Current.simulation_step(state,policies,DOMAIN,order,nothing;parking=context)
            @test actual == expected
            @test position(actual,winner) == (8,13)
            @test position(actual,loser) == position(state,loser)
            @test length(unique(position(actual,k) for k in (1,2,3))) == 3
            @test all(actual[Current.HAS_FILLED[k]] for k in (1,2,3))
            @test state == before
            @test Random.default_rng() == rng
            @test Current.simulate_round(state,DOMAIN,policies,order,3;parking=context) == actual
            @test Random.default_rng() == rng
        end
    end

    @testset "new deposit consumes its round; parking begins on the next snapshot" begin
        source = subset_world("no_line_1.pddl",[1])
        state = source.state
        move_agent!(state,1,(2,5)) # adjacent to tank1 at (1,5)
        state[Current.HAS_WATER1[1]] = false
        state[Current.HAS_WATER2[1]] = false
        state[Current.HAS_WATER3[1]] = true
        state[Current.HAS_FILLED[1]] = false
        context = Current.ParkingContext(source.initial_state,source.problem)
        policies = [BoltzmannPolicy(FillOncePolicy(),0.0001) for _ in 1:8]
        before = copy(state)
        deposited = Current.simulation_step(state,policies,DOMAIN,[1],nothing;parking=context)
        @test position(deposited,1) == (2,5)
        @test deposited[Current.HAS_FILLED[1]]
        @test !deposited[Current.HAS_WATER3[1]]
        @test state == before
        rng = copy(Random.default_rng())
        moved = Current.simulation_step(deposited,policies,DOMAIN,[1],nothing;parking=context)
        @test position(moved,1) == (2,6)
        @test moved[Current.HAS_FILLED[1]]
        @test Random.default_rng() == rng
        for model in MODULES, level in 0:3
            model_context = model.ParkingContext(source.initial_state,source.problem)
            imagined_deposit = model.simulate_round(state,DOMAIN,policies,[1],level;parking=model_context)
            @test imagined_deposit == deposited
            after_fill_rng = copy(Random.default_rng())
            imagined_move = model.simulate_round(imagined_deposit,DOMAIN,policies,[1],level;parking=model_context)
            @test imagined_move == moved
            @test Random.default_rng() == after_fill_rng
            @test state == before
        end
    end

    @testset "invalid map targets fail clearly" begin
        source = load_world("yes_line_F.pddl")
        text = read(joinpath(Current.MAPS_DIR,"yes_line_F.pddl"),String)
        initpart,goalpart = split(text,"(:goal";limit=2)
        # Same initial world, deliberately malformed task goal.
        function changed_goal(x,y)
            result = replace(goalpart,r"\(=\s*\(xloc agent1\)\s*\d+\)" => "(= (xloc agent1) $x)")
            result = replace(result,r"\(=\s*\(yloc agent1\)\s*\d+\)" => "(= (yloc agent1) $y)")
            return PDDL.parse_problem(initpart*"(:goal"*result)
        end
        @test_throws ErrorException Current.ParkingContext(source.state,changed_goal(7,1)) # duplicates agent2
        @test_throws ErrorException Current.ParkingContext(source.state,changed_goal(99,1))
        @test_throws ErrorException Current.ParkingContext(source.state,changed_goal(12,1)) # wall
        @test_throws ErrorException Current.ParkingContext(source.state,changed_goal(11,10)) # well
        enclosed = copy(source.state)
        walls = copy(enclosed[pddl"(walls)"])
        walls[2,:] .= true # targets are all on row 1; starts remain below row 2
        enclosed[pddl"(walls)"] = walls
        @test_throws ErrorException Current.ParkingContext(enclosed,source.problem)
    end
end

println("Parking shortest-path fixtures checked: ",length(ROUTE_RESULTS)," (28 maps x 8 agents)")
