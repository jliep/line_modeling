using Test, CSV, PDDL, PlanningDomains, SymbolicPlanners

const TARGET_SRC = get(ENV,"LINES_TARGET_SRC",normpath(joinpath(@__DIR__,"..","src")))
const OUTPUT_PARENT = get(ENV,"LINES_TEST_OUTPUT",tempdir())
mkpath(OUTPUT_PARENT)
const TEST_OUTPUT = mktempdir(OUTPUT_PARENT;prefix="lines-stop-run-loop-",cleanup=false)

"""
Load the actual canonical driver, then replace only its real-round transition
inside an isolated test module. The driver still performs its own map loading,
parking validation, seed setup, fill bookkeeping, stopping, logging and CSV
export. No model/planner calls are necessary to create a controlled stop case.
"""
function run_fixture(name; patience=0, filled_first_round=Int[])
    label = joinpath(TEST_OUTPUT,name)
    mkpath(label)
    options = Dict("MAPS"=>"no_line_2", "RUNS"=>"1", "RUN_OFFSET"=>"0",
                   "DEPTH"=>"0", "LEVEL"=>"0", "FINISH_BEHAVIOR"=>"park",
                   "ZAP"=>"false", "STUCK_PATIENCE"=>string(patience),
                   "WRITE_SNAPSHOT"=>"false", "TRAJECTORY_LEVEL"=>"summary",
                   "USE_TIMESTAMP"=>"false", "VERBOSE"=>"false",
                   # Absolute RUN_LABEL uses the driver's existing output-path
                   # configuration, directing all writes to this test folder.
                   "RUN_LABEL"=>label)
    for (key,value) in options; ENV[key] = value; end
    loaded = Module(gensym(:StoppingRunLoop))
    Core.eval(loaded, :(include(path) = Base.include(@__MODULE__,path)))
    Core.eval(loaded, :(eval(expression) = Core.eval(@__MODULE__,expression)))
    Base.include(loaded,joinpath(TARGET_SRC,"main.jl"))
    @test loaded.TIME_MAX == 1000
    @test loaded.OUTPUT_DIR == joinpath(label,"raw")
    @test loaded.FINISH_BEHAVIOR == "park"
    @test loaded.STUCK_PATIENCE == patience
    Core.eval(loaded, :(const TEST_REAL_ROUNDS = Ref(0)))
    Core.eval(loaded, :(const TEST_FIRST_DEPOSITS = $(filled_first_round)))
    Core.eval(loaded, quote
        function simulation_step(state::State,
                                 policies::AbstractVector{<:BoltzmannPolicy},
                                 domain::Domain, order::Vector{Int}, steps_to_go;
                                 log_io::Union{IO,Nothing}=nothing, t::Int=0,
                                 parking::Union{ParkingContext,Nothing}=nothing)
            TEST_REAL_ROUNDS[] += 1
            if t == 1 && !isempty(TEST_FIRST_DEPOSITS)
                next_state = copy(state)
                for agent in TEST_FIRST_DEPOSITS
                    next_state[HAS_FILLED[agent]] = true
                end
                return next_state
            end
            return state
        end
    end)
    open(joinpath(label,"stdout.log"),"w") do output
        redirect_stdout(output) do
            Base.invokelatest(loaded.run_simulations)
        end
    end
    result_file = joinpath(loaded.OUTPUT_DIR,"no_line_2.csv")
    trajectory_file = joinpath(loaded.TRAJECTORY_DIR,"trajectory_no_line_2_run1.log")
    rows = collect(CSV.File(result_file))
    @test length(rows) == 1
    row = only(rows)
    trajectory = read(trajectory_file,String)
    return (; loaded,row,trajectory,result_file,trajectory_file)
end

function check_terminal_output(fixture,rounds,reason)
    @test fixture.row.rounds_executed == rounds
    @test String(fixture.row.termination_reason) == reason
    @test fixture.loaded.TEST_REAL_ROUNDS[] == rounds
    @test fixture.row.time_max == 1000
    @test String(fixture.row.finish_behavior) == "park"
    @test String(fixture.row.parking_rule) == "shortest_round_start_v1"
    @test occursin("# t=0\nGenericState(",fixture.trajectory)
    @test occursin("# t=$rounds (final)\nGenericState(",fixture.trajectory)
    @test occursin("[termination] t=$rounds reason=$reason ",fixture.trajectory)
    @test length(collect(eachmatch(r"\[termination\]",fixture.trajectory))) == 1
    @test length(collect(eachmatch(r"# t=\d+ \(final\)",fixture.trajectory))) == 1
end

@testset "actual driver stop bookkeeping and terminal exports" begin
    @testset "unchanged world reaches horizon with stopping disabled" begin
        fixture = run_fixture("horizon")
        check_terminal_output(fixture,1000,"horizon")
        @test fixture.row.stuck_patience == 0
        @test all(getproperty(fixture.row,Symbol("agent_$k")) == -1 for k in 1:8)
        @test occursin("unchanged_transitions=1000",fixture.trajectory)
        @test !occursin("[filled]",fixture.trajectory)
    end

    @testset "explicit legacy inactivity stops after two unchanged transitions" begin
        fixture = run_fixture("legacy";patience=3)
        check_terminal_output(fixture,2,"legacy_inactivity")
        @test fixture.row.stuck_patience == 3
        @test all(getproperty(fixture.row,Symbol("agent_$k")) == -1 for k in 1:8)
        @test occursin("unchanged_transitions=2",fixture.trajectory)
    end

    @testset "successful deposit is retained when others reach horizon" begin
        fixture = run_fixture("partial";filled_first_round=[1])
        check_terminal_output(fixture,1000,"horizon")
        @test fixture.row.agent_1 == 1
        @test all(getproperty(fixture.row,Symbol("agent_$k")) == -1 for k in 2:8)
        @test occursin("[filled] t=1 agents=[1] (finish_behavior=park)",fixture.trajectory)
        @test length(collect(eachmatch(r"\[filled\]",fixture.trajectory))) == 1
        @test occursin("unchanged_transitions=999",fixture.trajectory)
    end

    @testset "all first deposits end the run before parking journeys" begin
        fixture = run_fixture("all_deposited";filled_first_round=collect(1:8))
        check_terminal_output(fixture,1,"all_deposited")
        @test all(getproperty(fixture.row,Symbol("agent_$k")) == 1 for k in 1:8)
        @test length(collect(eachmatch(r"\[filled\]",fixture.trajectory))) == 1
    end
end

println("Actual-driver stopping fixtures saved to: ",TEST_OUTPUT)
