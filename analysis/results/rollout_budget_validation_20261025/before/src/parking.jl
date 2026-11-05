"""Per-map parking geometry, separate from the scored deposit goal."""
struct ParkingContext
    targets::Vector{Tuple{Int,Int}}
    passable::BitMatrix
end

# A common deterministic convention for every reasoning level. Coordinates
# increase down the map, matching domain.pddl.
const PARKING_STEPS = ((:up, 0, -1), (:down, 0, 1),
                      (:left, -1, 0), (:right, 1, 0))

function _parking_distances(passable::BitMatrix, target::Tuple{Int,Int})
    height, width = size(passable)
    distances = fill(-1, height, width)
    tx, ty = target
    1 <= tx <= width && 1 <= ty <= height && passable[ty, tx] || return distances
    distances[ty, tx] = 0
    queue = Tuple{Int,Int}[target]
    head = 1
    while head <= length(queue)
        x, y = queue[head]
        head += 1
        for (_, dx, dy) in PARKING_STEPS
            nx, ny = x + dx, y + dy
            if 1 <= nx <= width && 1 <= ny <= height &&
               passable[ny, nx] && distances[ny, nx] < 0
                distances[ny, nx] = distances[y, x] + 1
                push!(queue, (nx, ny))
            end
        end
    end
    return distances
end

"""
Read the agent-specific coordinates in the 26 coordinate-goal maps. For the
two named-finish maps, assign agent N to finish N. Do not alter the map or
replace the deposit goal used by unfinished agents.
"""
function ParkingContext(state::State, problem::PDDL.Problem)
    coordinates = Dict{Tuple{Int,Symbol},Int}()
    goal = PDDL.get_goal(problem)
    terms = goal isa Compound && goal.name == :and ? goal.args : Term[goal]
    for term in terms
        term isa Compound && term.name in (:(=), :(==)) && length(term.args) == 2 || continue
        lhs, rhs = term.args
        lhs isa Compound && lhs.name in (:xloc, :yloc) && length(lhs.args) == 1 || continue
        k = findfirst(==(lhs.args[1]), AGENTS)
        k === nothing && continue
        rhs isa Const && rhs.name isa Integer ||
            error("Parking coordinates must be integer constants: $term")
        key = (k, lhs.name)
        haskey(coordinates, key) && error("Duplicate parking coordinate: $term")
        coordinates[key] = Int(rhs.name)
    end
    finishes = Set(PDDL.get_objects(state, :finish))
    targets = Tuple{Int,Int}[]
    for k in 1:N_AGENTS
        if haskey(coordinates, (k, :xloc)) && haskey(coordinates, (k, :yloc))
            push!(targets, (coordinates[k, :xloc], coordinates[k, :yloc]))
        elseif !haskey(coordinates, (k, :xloc)) && !haskey(coordinates, (k, :yloc))
            finish = Const(Symbol("finish$k"))
            finish in finishes || error("No complete parking target for agent$k")
            push!(targets, (state[Compound(:xloc, Term[finish])],
                            state[Compound(:yloc, Term[finish])]))
        else
            error("Incomplete parking coordinate for agent$k")
        end
    end
    length(unique(targets)) == N_AGENTS || error("Parking targets must be distinct")
    passable = .!BitMatrix(state[pddl"(walls)"])
    height, width = size(passable)
    for kind in (:well, :tank), obj in PDDL.get_objects(state, kind)
        x, y = state[Compound(:xloc, Term[obj])], state[Compound(:yloc, Term[obj])]
        passable[y, x] = false
    end
    for k in 1:N_AGENTS
        tx, ty = targets[k]
        1 <= tx <= width && 1 <= ty <= height && passable[ty, tx] ||
            error("Illegal parking target for agent$k: $(targets[k])")
        distances = _parking_distances(passable, targets[k])
        distances[state[YLOC[k]], state[XLOC[k]]] >= 0 ||
            error("Statically unreachable parking target for agent$k")
    end
    return ParkingContext(targets, passable)
end

"""
Choose one shortest legal parking move from the common round-start snapshot.
Other agents are occupied cells, without private forecasts. Wait if the target
or every route is occupied, replan next round, and remain still at the target.
The controller never samples or calls a water-task policy. Physical execution
still uses the usual priority rule; no actor receives an executed prefix as
new information. This local rule does not promise global deadlock freedom.
"""
function parking_action(round_start::State, k::Int, domain::Domain,
                        context::ParkingContext)
    wait = Compound(:wait, Term[AGENTS[k]])
    x, y = round_start[XLOC[k]], round_start[YLOC[k]]
    (x, y) == context.targets[k] && return wait
    passable = context.passable .& .!BitMatrix(round_start[pddl"(walls)"])
    for n in agents_in_state(round_start)
        n == k && continue
        passable[round_start[YLOC[n]], round_start[XLOC[n]]] = false
    end
    distances = _parking_distances(passable, context.targets[k])
    distance = distances[y, x]
    distance > 0 || return wait
    height, width = size(passable)
    for (name, dx, dy) in PARKING_STEPS
        nx, ny = x + dx, y + dy
        if 1 <= nx <= width && 1 <= ny <= height &&
           passable[ny, nx] && distances[ny, nx] == distance - 1
            return Compound(name, Term[AGENTS[k]])
        end
    end
    error("No descending move in a reachable parking distance table")
end

function parking_action(round_start::State, k::Int, domain::Domain, ::Nothing)
    error("FINISH_BEHAVIOR=park requires the per-map ParkingContext")
end
