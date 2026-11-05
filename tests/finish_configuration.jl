using Test

const TARGET_SRC = get(ENV,"LINES_TARGET_SRC",normpath(joinpath(@__DIR__,"..","src")))
ENV["DEPTH"] = "0"
ENV["LEVEL"] = "0"
ENV["WRITE_SNAPSHOT"] = "false"
ENV["USE_TIMESTAMP"] = "false"
ENV["TRAJECTORY_LEVEL"] = "none"

function load_configuration(options)
    for key in ("FINISH_BEHAVIOR","ZAP","STUCK_PATIENCE")
        pop!(ENV,key,nothing)
    end
    for (key,value) in options
        ENV[key] = value
    end
    loaded = Module(gensym(:FinishConfiguration))
    # Module(...) creates an isolated namespace without the convenience
    # include/eval bindings supplied by an ordinary module declaration.
    Core.eval(loaded, :(include(path) = Base.include(@__MODULE__,path)))
    Core.eval(loaded, :(eval(expression) = Core.eval(@__MODULE__,expression)))
    Base.include(loaded,joinpath(TARGET_SRC,"main.jl"))
    return loaded
end

@testset "finish and stopping configuration compatibility" begin
    cases = [
        (options=Dict{String,String}(), finish="park", zap=false, patience=0),
        (options=Dict("ZAP"=>"false"), finish="ghost", zap=false, patience=0),
        (options=Dict("ZAP"=>"true"), finish="zap", zap=true, patience=0),
        (options=Dict("FINISH_BEHAVIOR"=>"park"), finish="park", zap=false, patience=0),
        (options=Dict("FINISH_BEHAVIOR"=>"ghost"), finish="ghost", zap=false, patience=0),
        (options=Dict("FINISH_BEHAVIOR"=>"zap"), finish="zap", zap=true, patience=0),
        (options=Dict("FINISH_BEHAVIOR"=>" PARK ","ZAP"=>"false"), finish="park", zap=false, patience=0),
        (options=Dict("FINISH_BEHAVIOR"=>"ghost","ZAP"=>"false","STUCK_PATIENCE"=>"3"), finish="ghost", zap=false, patience=3),
        (options=Dict("FINISH_BEHAVIOR"=>"zap","ZAP"=>"true","STUCK_PATIENCE"=>"3"), finish="zap", zap=true, patience=3),
    ]
    for case in cases
        loaded = load_configuration(case.options)
        @test loaded.FINISH_BEHAVIOR == case.finish
        @test loaded.ZAP == case.zap
        @test loaded.STUCK_PATIENCE == case.patience
    end
    invalid = [
        (Dict("FINISH_BEHAVIOR"=>"unknown"),"FINISH_BEHAVIOR must be"),
        (Dict("FINISH_BEHAVIOR"=>"park","ZAP"=>"true"),"ZAP contradicts"),
        (Dict("FINISH_BEHAVIOR"=>"ghost","ZAP"=>"true"),"ZAP contradicts"),
        (Dict("FINISH_BEHAVIOR"=>"zap","ZAP"=>"false"),"ZAP contradicts"),
        (Dict("STUCK_PATIENCE"=>"1"),"STUCK_PATIENCE must be"),
        (Dict("STUCK_PATIENCE"=>"-1"),"STUCK_PATIENCE must be"),
    ]
    for (options,message) in invalid
        failure = try
            load_configuration(options)
            nothing
        catch exception
            exception
        end
        @test failure isa LoadError
        @test occursin(message,sprint(showerror,failure))
    end
end
