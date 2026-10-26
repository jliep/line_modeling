# Utilities for experiment configuration, logging, and reproducibility.

using InteractiveUtils
using Pkg
using SHA

# Read integer from ENV
function env_int(key::AbstractString, default::Int)
    try
        parse(Int, strip(get(ENV, key, string(default))))
    catch
        default
    end
end

# Read float from ENV #TODO remove if not used anymore
function env_float(key::AbstractString, default::Float64)
    raw = strip(get(ENV, key, string(default)))
    try
        parse(Float64, raw)
    catch
        default
    end
end

# Read boolean flag from ENV
function env_bool(key::AbstractString, default::Bool=false)
    raw = get(ENV, key, "")
    isempty(strip(raw)) && return default
    v = lowercase(strip(raw))
    if v in ("1","true","t","yes","y","on")
        return true
    elseif v in ("0","false","f","no","n","off")
        return false
    else
        return default
    end
end

# Thread-safe println
const PRINT_LOCK = ReentrantLock()
tprintln(msg) = lock(PRINT_LOCK) do
    println(msg)
end

# Write a reproducibility snapshot (git, Julia, dependencies) to output directory
function write_snapshot!(outdir::AbstractString, src_dir::AbstractString)
    mkpath(outdir)

    # git commit
    try
        git_head = readchomp(`git -C $(SRC_DIR) rev-parse HEAD`)
        open(joinpath(outdir, "git_commit.txt"), "w") do io
            println(io, git_head)
        end
    catch
        open(joinpath(outdir, "git_commit.txt"), "w") do io
            println(io, "UNKNOWN (not a git repo or git not available)")
        end
    end

    # Julia version info
    open(joinpath(outdir, "julia_version.txt"), "w") do io
        println(io, "Julia ", VERSION)
        println(io)
        InteractiveUtils.versioninfo(io)
    end

    # dependency status (Project + Manifest)
    open(joinpath(outdir, "pkg_status.txt"), "w") do io
        println(io, "Project dependencies:")
        Pkg.status(; io=io)
        println(io)
        println(io, "Full manifest:")
        Pkg.status(; io=io, mode=Pkg.PKGMODE_MANIFEST)
    end
    
    # copy Project/Manifest used for this run (if present)
    for f in ("Project.toml", "Manifest.toml")
        src = joinpath(SRC_DIR, f)
        if isfile(src)
            cp(src, joinpath(outdir, f); force=true)
        end
    end

    # config receipt
    open(joinpath(outdir, "run_config.txt"), "w") do io
        println(io, "RUN_ID = ", RUN_ID)
        println(io, "RUN_LABEL = ", RUN_LABEL)
        println(io, "N_AGENTS = ", N_AGENTS)
        println(io, "TIME_MAX = ", TIME_MAX)
        println(io, "TEMPERATURE = ", TEMPERATURE)
        println(io, "RUNS = ", RUNS)
        println(io, "SAVE_TRAJECTORIES = ", SAVE_TRAJECTORIES)
        println(io, "VERBOSE = ", VERBOSE)
        println(io, "BASE_SEED = ", BASE_SEED)
        println(io, "MAP_SEED_OFFSET = ", MAP_SEED_OFFSET)
        println(io, "THREADS = ", Threads.nthreads())
        println(io, "MAP_FILES = ", join(MAP_FILES, ", "))
        println(io, "LEVEL = ", LEVEL)
        println(io, "DEPTH = ", DEPTH)
        println(io, "PLAY_ORDER = ", PLAY_ORDER)
        println(io, "RUN_OFFSET = ", RUN_OFFSET)
        println(io, "TRAJECTORY_LEVEL = ", TRAJECTORY_LEVEL)
        println(io, "FINISH_BEHAVIOR = ", FINISH_BEHAVIOR)
        println(io, "ZAP = ", ZAP)
        println(io, "STUCK_PATIENCE = ", STUCK_PATIENCE)
        println(io, "FALLBACK_PENALTY = ", FALLBACK_PENALTY)
        println(io, "EVAL_STEPCOST = ", EVAL_STEPCOST)
        println(io, "TIEBREAK = ", TIEBREAK)
        println(io, "ROLLOUT_CHOICE = ", ROLLOUT_CHOICE)
        println(io, "PREDICTION_BUDGET = ", PREDICTION_BUDGET)
        println(io, "PREDICTION_SELECTION = ", PREDICTION_SELECTION)
        println(io, "CROWD_PLACEMENT = ", CROWD_PLACEMENT)
        println(io, "OCCUPANCY_COST = ", OCCUPANCY_COST)
        println(io, "UNREACHABLE_POLICY = ", UNREACHABLE_POLICY)
        println(io, "NAVIGATION = ", NAVIGATION)
    end

    # Preserve the actual uncommitted implementation, not only Git HEAD.
    # Include every selected map so a later checkout cannot change a rerun.
    source_files = ["main.jl", "parking.jl", "stopping_rules.jl", "rollout_choice.jl", "prediction_budget.jl", "decision_diagnostics.jl",
                    "water_collection_heuristic.jl", "utils.jl", "domain.pddl", "model_knobs.jl", "experimental_domain.pddl",
                    "Project.toml", "Manifest.toml"]
    append!(source_files, [joinpath("maps", map) for map in MAP_FILES])
    open(joinpath(outdir, "source_sha256.tsv"), "w") do io
        println(io, "sha256\tfile")
        for name in source_files
            source = joinpath(src_dir, name)
            target = joinpath(outdir, "source", name)
            mkpath(dirname(target))
            cp(source, target; force=true)
            println(io, bytes2hex(SHA.sha256(read(source))), '\t', name)
        end
    end
end

