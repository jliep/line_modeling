using PDDL, PlanningDomains, SymbolicPlanners, Random, Test
const REPO="/Users/lie-panis/Library/CloudStorage/Dropbox/1. Research projects/2. Ongoing/Cutting the line/1. Code - worktrees/model-validation"
const NEW=joinpath(@__DIR__,"bundle/src/main.jl")
ENV["FINISH_BEHAVIOR"]="park"; ENV["ZAP"]="false"; ENV["STUCK_PATIENCE"]="0"
ENV["PREDICTION_BUDGET"]="7"; ENV["PREDICTION_SELECTION"]="nearest"
ENV["TEMPERATURE"]="0.0001"; ENV["LEVEL"]="0"; ENV["WRITE_SNAPSHOT"]="false"
ENV["DEPTH"]="0"
module Old0; include(joinpath(Main.REPO,"src/main.jl")); end
module New0; include(Main.NEW); end
ENV["DEPTH"]="1"
module Old1; include(joinpath(Main.REPO,"src/main.jl")); end
module New1; include(Main.NEW); end
ENV["DEPTH"]="2"
module OldR; include(joinpath(Main.REPO,"src/main.jl")); end
module NewR; include(Main.NEW); end
ENV["PREDICTION_BUDGET"]="0"
module Roll0; include(Main.NEW); end
ENV["LEVEL"]="1"
module Roll1; include(Main.NEW); end

function make_world(mod,map)
    d=PlanningDomains.load_domain(mod.DOMAIN_FILE)
    p=PlanningDomains.load_problem(joinpath(mod.MAPS_DIR,map))
    s=initstate(d,p);c=mod.build_steps_to_go_estimator()
    return d,s,c,mod.build_agent_policies(d,c),mod.ParkingContext(s,p)
end

@testset "Native sampling and RNG diagnostics" begin
    acts=Term[pddl"(wait agent1)",pddl"(right agent1)",pddl"(down agent1)"]
    d,s,c,p,parking=make_world(New0,"no_line_2.pddl")
    for values in ([-1.,-2.,-3.],[-1.,-1.,-3.],[-Inf,-Inf,-Inf],[-Inf,-1.,-2.]),temp in (0.,.0001,.5),seed in 1:30
        one=BoltzmannPolicy(New0.RolloutActionValues(acts .=> values),temp,MersenneTwister(seed))
        two=BoltzmannPolicy(New0.RolloutActionValues(acts .=> values),temp,MersenneTwister(seed))
        expected=SymbolicPlanners.get_action(one,s)
        actual,stats=New0.shallow_action_diagnostics(two,s)
        @test actual==expected
        @test rand(one.rng)==rand(two.rng)
        @test stats.blind==all(==(-Inf),values)
        @test stats.n_actions==3
    end
end

@testset "Native execution unchanged; actual-view diagnostics" begin
    for (old,new) in ((Old0,New0),(Old1,New1),(OldR,NewR))
        maps=old===OldR ? ["yes_line_8.pddl","new_maybe_5.pddl","new_maybe_6.pddl","no_line_2.pddl"] : old.CANONICAL_MAP_FILES
        for map in maps
            d,s,c,p,parking=make_world(old,map)
            dn,sn,cn,pn,parkn=make_world(new,map)
            for seed in (11,91237)
                Random.seed!(seed)
                a=old.simulation_step(s,p,d,collect(1:8),c;parking=parking)
                nexta=rand()
                Random.seed!(seed);io=IOBuffer()
                b=new.simulation_step(sn,pn,dn,collect(1:8),cn;parking=parkn,log_io=io,t=1)
                nextb=rand()
                @test a==b
                @test nexta==nextb
                log=String(take!(io))
                @test count(contains("[decision]"),split(log,'\n'))==8
                old!==OldR && @test count(contains("policy_best="),split(log,'\n'))==8
                @test !occursin("blind=true",log) || occursin("policy_best=-Inf",log)
            end
        end
    end
end

@testset "Rollout budget-zero levels share an endpoint" begin
    for map in Roll0.CANONICAL_MAP_FILES
        d,s,c,p,parking=make_world(Roll0,map)
        dn,sn,cn,pn,parkn=make_world(Roll1,map)
        Random.seed!(814)
        a=Roll0.simulation_step(s,p,d,collect(1:8),c;parking=parking);ra=rand()
        Random.seed!(814)
        b=Roll1.simulation_step(sn,pn,dn,collect(1:8),cn;parking=parkn);rb=rand()
        @test a==b
        @test ra==rb
    end
end
