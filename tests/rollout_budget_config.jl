using Test
const TARGET_SRC = get(ENV,"LINES_TARGET_SRC",normpath(joinpath(@__DIR__,"..","src")))
for key in ("PREDICTION_BUDGET","PREDICTION_SELECTION","ROLLOUT_CHOICE","EVAL_STEPCOST","ZAP","FINISH_BEHAVIOR")
    pop!(ENV,key,nothing)
end
ENV["WRITE_SNAPSHOT"]="false"
module Defaults
    include(joinpath(Main.TARGET_SRC,"main.jl"))
end
ENV["PREDICTION_BUDGET"]="3"
ENV["PREDICTION_SELECTION"]="queue"
ENV["ROLLOUT_CHOICE"]="legacy_argmax"
ENV["EVAL_STEPCOST"]="false"
module Explicit
    include(joinpath(Main.TARGET_SRC,"main.jl"))
end
@testset "rollout and budget configuration" begin
    @test Defaults.PREDICTION_BUDGET == 7
    @test Defaults.PREDICTION_SELECTION == "nearest_predecessors_manhattan_v1"
    @test Defaults.ROLLOUT_CHOICE == "boltzmann"
    @test Defaults.EVAL_STEPCOST
    @test Defaults.FINISH_BEHAVIOR == "park"
    @test Explicit.PREDICTION_BUDGET == 3
    @test Explicit.PREDICTION_SELECTION == "immediate_predecessors_order_v1"
    @test Explicit.ROLLOUT_CHOICE == "legacy_argmax"
    @test !Explicit.EVAL_STEPCOST
end
