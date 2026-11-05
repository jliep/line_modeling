#!/usr/bin/env python3
"""Bounded, restartable queue of sequential participant-grouped ordinal CV fits."""
import argparse
import csv
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
FOCAL = ["H1_b7", "L0", "H1_b1_nearest", "H1_b1_queue", "H2_b7", "H7_b7", "R1_b7", "R2_b7"]


def now():
    return datetime.now(timezone.utc).isoformat()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def atomic(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".{}.tmp".format(os.getpid()))
    with temp.open("w") as stream:
        json.dump(value, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def read(path, default=None):
    path = Path(path)
    return json.loads(path.read_text()) if path.exists() else default


def write_csv(path, rows, fields):
    path = Path(path)
    temp = path.with_name(path.name + ".tmp")
    with temp.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    os.replace(temp, path)


def validate_config(config):
    for path, digest in config["hashes"].items():
        if sha(path) != digest:
            raise ValueError("Frozen input/code changed: " + path)


def scientific_python(path, cwd):
    """Probe the exact executable path without dereferencing a venv symlink."""
    executable = os.path.abspath(os.path.expanduser(path))
    result = subprocess.run([executable, "-c",
        "import json,sys,numpyro,jax,scipy,polars; "
        "print(json.dumps(dict(executable=sys.executable,prefix=sys.prefix,"
        "numpyro=numpyro.__version__,jax=jax.__version__)))"],
        cwd=cwd, capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise ValueError("Scientific Python subprocess probe failed: " + result.stderr.strip())
    return executable, json.loads(result.stdout)


def prepare(args):
    from cv_core import assemble_design, read_csv
    from validate_inputs import validate as validate_snapshot
    inputs = args.inputs.resolve()
    manifest = read(inputs / "manifest.json")
    if not manifest:
        raise ValueError("Immutable inputs manifest missing")
    root = args.queue.resolve()
    root.mkdir(parents=True, exist_ok=True)
    if (root / "queue_config.json").exists():
        raise ValueError("Queue already prepared; use run/status or a new queue folder")
    models = args.models.split(",") if args.models else FOCAL
    protocol = read(inputs / "analysis_protocol.json")
    if len(set(models)) != len(models):
        raise ValueError("Duplicate model in queue")
    if protocol["ordinal"]["target"] != "Predict all held-out responses of new participants within represented countries on the same stimuli":
        raise ValueError("Frozen ordinal target changed")
    scores = inputs / ("model_scores_" + args.policy + ".csv")
    files = [inputs / name for name in (
        "manifest.json", "analysis_protocol.json", "participant_folds.csv",
        "actual_main_nonrepeat_trials.csv", "original_covariates.csv", "fit_readiness.json")]
    files += [scores, HERE / "cv_core.py", HERE / "cv_queue.py", HERE / "stable_ordinal.py", HERE / "validate_inputs.py", HERE / "summarize_cv.py"]
    logan = args.logan_repo.resolve()
    executable, interpreter_probe = scientific_python(args.python, logan)
    files += [logan / p for p in ("uv.lock", "pyproject.toml", "src/line_cutting/models/ordinal.py", "src/line_cutting/models/util.py")]
    hashes = {str(p): sha(p) for p in files}
    trials = read_csv(inputs / "actual_main_nonrepeat_trials.csv")
    score_rows = read_csv(scores)
    covariates = read_csv(inputs / "original_covariates.csv")
    folds = read_csv(inputs / "participant_folds.csv")
    for model in models:
        validate_snapshot(scores, model, args.subset, inputs / "fit_readiness.json")
    jobs, designs = [], []
    for fold in range(5):
        for model in models:
            design = assemble_design(trials, score_rows, covariates, folds, model, args.subset, fold)
            job_id = model + "__" + args.subset + "__fold" + str(fold)
            jobs.append(dict(id=job_id, model=model, subset=args.subset, fold=fold))
            designs.append(dict(job=job_id, n_training_trials=design["n_training_trials"],
                n_test_trials=design["n_test_trials"], n_training_participants=design["n_training_participants"],
                n_test_participants=design["n_test_participants"], countries=len(design["countries"])))
    config = dict(schema_version="grouped_ordinal_cv_v1", created_utc=now(),
        # Preserve the venv executable path: resolving its symlink selects the
        # base interpreter and silently drops the scientific environment.
        inputs=str(inputs), queue=str(root), logan_repo=str(logan), python=executable,
        scientific_interpreter_probe=interpreter_probe,
        policy=args.policy, subset=args.subset, models=models, jobs=jobs, hashes=hashes,
        num_warmup=args.warmup, num_samples=args.draws, n_chains=args.chains,
        chain_method="sequential", target_accept=.99, seed=1234,
        integration_particles=args.particles, integration_blocks=2, integration_seed=20261103,
        model_priors="unchanged Logan country-specific model; Normal intercept, Student-t14 individual slopes",
        statistical_target=protocol["ordinal"]["target"],
        score="joint per-participant log predictive density integrated over posterior and new-person effects",
        preprocessing="Training-trial mean and sample SD(ddof=1), applied unchanged to held-out trials",
        simulation_prefixes=manifest.get("balanced_prefix_per_model"),
        short_fit=True, interpretation="Exploratory fixed-fold new-participant CV; inspect sampler and integration diagnostics")
    atomic(root / "queue_config.json", config)
    atomic(root / "design_checks.json", dict(created_utc=now(), designs=designs,
        no_participant_leakage=True, all_country_individual_indices_explicitly_checked=True))
    atomic(root / "queue_state.json", dict(phase="PREPARED_NOT_STARTED", updated_utc=now(), jobs=len(jobs)))
    print(json.dumps(dict(phase="PREPARED_NOT_STARTED", queue=str(root), jobs=len(jobs)), indent=2))


def population_summary(population, countries, predictors):
    import numpy as np
    rows = []
    mu = population["mu_slopes"]
    for c, country in enumerate(countries):
        for p, predictor in enumerate(predictors):
            draws = mu[..., c, p].reshape(-1)
            rows.append(dict(country=country, predictor=predictor, mean=float(np.mean(draws)),
                q025=float(np.quantile(draws, .025)), q975=float(np.quantile(draws, .975))))
    return rows


def worker(args):
    config = read(args.queue / "queue_config.json")
    validate_config(config)
    job = next(j for j in config["jobs"] if j["id"] == args.job)
    out = args.queue / "fits" / job["id"]
    out.mkdir(parents=True, exist_ok=True)
    checkpoint = out / "population_checkpoint.npz"
    status = dict(phase="VALIDATING", updated_utc=now(), job=job, pid=os.getpid())
    atomic(out / "status.json", status)
    # Set runtime controls before importing JAX. The controller runs one worker.
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("MPLCONFIGDIR", "/tmp/lines-cv-mpl")
    import numpyro.infer.initialization
    import numpy as np
    import numpyro as npr
    import jax
    import jax.numpy as jnp
    from numpyro.infer import MCMC, NUTS
    from numpyro.diagnostics import summary as sampler_summary
    from cv_core import assemble_design, input_data, read_csv, POPULATION, score_new_participants
    from stable_ordinal import StableOrderedLogistic
    import line_cutting.models.ordinal as ordinal
    jax.config.update("jax_enable_x64", True)
    ordinal.dist.OrderedLogistic = StableOrderedLogistic
    inputs = Path(config["inputs"])
    design = assemble_design(read_csv(inputs / "actual_main_nonrepeat_trials.csv"),
        read_csv(inputs / ("model_scores_" + config["policy"] + ".csv")),
        read_csv(inputs / "original_covariates.csv"), read_csv(inputs / "participant_folds.csv"),
        job["model"], job["subset"], job["fold"])
    config_digest = sha(args.queue / "queue_config.json")
    old_receipt = read(out / "fit_provenance.json")
    if old_receipt and old_receipt["queue_config_sha256"] != config_digest:
        raise ValueError("Existing fit checkpoint belongs to another queue configuration")
    receipt = dict(created_utc=now(), job=job, queue_config_sha256=config_digest,
        python_executable=sys.executable, python_prefix=sys.prefix, python_version=sys.version,
        input_hashes=config["hashes"], countries=design["countries"], predictors=design["predictors"],
        training_center=design["center"].tolist(), training_sample_sd=design["scale"].tolist(),
        n_training_trials=design["n_training_trials"], n_training_participants=design["n_training_participants"],
        n_test_trials=design["n_test_trials"], n_test_participants=design["n_test_participants"],
        stable_ordered_logistic=True, chain_method=config["chain_method"],
        num_warmup=config["num_warmup"], num_samples=config["num_samples"],
        n_chains=config["n_chains"], target_accept=config["target_accept"],
        private_outputs="Only salted-free SHA256 participant keys in private held-out scores; public reports aggregate participants")
    if not old_receipt:
        atomic(out / "fit_provenance.json", receipt)
    if checkpoint.exists():
        data = np.load(checkpoint)
        population = {name: data[name] for name in POPULATION}
        metrics = read(out / "sampler_diagnostics.json")
        if metrics is None:
            raise ValueError("Population checkpoint exists without sampler diagnostics; inspect interrupted fit")
    else:
        atomic(out / "status.json", dict(status, phase="SAMPLING", updated_utc=now()))
        start = time.monotonic()
        data = input_data(design)
        kernel = NUTS(ordinal.hierarchical_judgment_model, target_accept_prob=config["target_accept"],
            init_strategy=npr.infer.init_to_median())
        mcmc = MCMC(kernel, num_warmup=config["num_warmup"], num_samples=config["num_samples"],
            num_chains=config["n_chains"], chain_method=config["chain_method"], progress_bar=False)
        mcmc.run(jax.random.PRNGKey(config["seed"] + job["fold"]), data,
            extra_fields=("energy", "potential_energy", "num_steps", "accept_prob"))
        samples = mcmc.get_samples(group_by_chain=True)
        population = {name: np.asarray(samples[name]) for name in POPULATION}
        extras = {name: np.asarray(value) for name, value in mcmc.get_extra_fields(group_by_chain=True).items()}
        diagnostics = sampler_summary({name: samples[name] for name in POPULATION}, group_by_chain=True)
        max_rhat = max(float(np.nanmax(row["r_hat"])) for row in diagnostics.values())
        min_ess = min(float(np.nanmin(row["n_eff"])) for row in diagnostics.values())
        flags = []
        divergences = int(extras["diverging"].sum())
        if divergences:
            flags.append("divergences")
        if not np.isfinite(max_rhat) or max_rhat > 1.05:
            flags.append("population_rhat_above_1.05")
        if not np.isfinite(min_ess) or min_ess < 100:
            flags.append("population_ess_below_100")
        metrics = dict(updated_utc=now(), elapsed_sampling_seconds=time.monotonic() - start,
            divergences=divergences, total_posterior_draws=config["n_chains"] * config["num_samples"],
            population_max_rhat=max_rhat if np.isfinite(max_rhat) else None,
            population_min_ess=min_ess if np.isfinite(min_ess) else None, quality_flags=flags,
            max_num_steps=int(extras["num_steps"].max()), mean_accept_prob=float(extras["accept_prob"].mean()),
            short_fit=True)
        import arviz as az
        def arr(value):
            value = value.dataset if hasattr(value, "dataset") else value
            return np.asarray(value["x"])
        rank_rhats = np.concatenate([arr(az.rhat({"x": a}, method="rank")).reshape(-1) for a in population.values()])
        bulk_ess = np.concatenate([arr(az.ess({"x": a}, method="bulk")).reshape(-1) for a in population.values()])
        tail_ess = np.concatenate([arr(az.ess({"x": a}, method="tail")).reshape(-1) for a in population.values()])
        bfmi = [float(np.mean(np.diff(e) ** 2) / np.var(e)) for e in extras["energy"]]
        metrics.update(population_max_rank_rhat=float(np.nanmax(rank_rhats)),
            population_min_bulk_ess=float(np.nanmin(bulk_ess)),
            population_min_tail_ess=float(np.nanmin(tail_ess)), bfmi_by_chain=bfmi,
            population_n_rank_rhat_above_1_01=int((rank_rhats > 1.01).sum()),
            population_n_bulk_ess_below_400=int((bulk_ess < 400).sum()),
            population_n_tail_ess_below_400=int((tail_ess < 400).sum()),
            draws_at_default_depth10_bound=int((extras["num_steps"] >= 1023).sum()))
        if metrics["population_max_rank_rhat"] > 1.05:
            flags.append("population_rank_rhat_above_1.05")
        if metrics["population_min_bulk_ess"] < 100 or metrics["population_min_tail_ess"] < 100:
            flags.append("population_bulk_or_tail_ess_below_100")
        if min(bfmi) < .3:
            flags.append("bfmi_below_0.3")
        atomic(out / "sampler_diagnostics.json", metrics)
        with checkpoint.with_suffix(".tmp").open("wb") as stream:
            np.savez_compressed(stream, **population, **{"sampler_" + k: v for k, v in extras.items()})
        os.replace(checkpoint.with_suffix(".tmp"), checkpoint)
        write_csv(out / "country_associations.csv", population_summary(population, design["countries"], design["predictors"]),
            ["country", "predictor", "mean", "q025", "q975"])
    atomic(out / "status.json", dict(status, phase="SCORING_NEW_PARTICIPANTS", updated_utc=now()))
    flat = {name: value.reshape((-1,) + value.shape[2:]) for name, value in population.items()}
    scoring_start = time.monotonic()
    scores = score_new_participants(flat, design, job["fold"], job["subset"],
        particles=config["integration_particles"], blocks=config["integration_blocks"], seed=config["integration_seed"])
    private = out / "private"
    private.mkdir(exist_ok=True)
    atomic(private / "heldout_participant_scores.json", scores)
    gaps = [r["integration_block_gap"] for r in scores]
    summary = dict(job=job, n_participants=len(scores), n_trials=sum(r["n_trials"] for r in scores),
        total_joint_log_predictive_density=float(sum(r["log_predictive_density"] for r in scores)),
        integration_total_lpd_by_block=[float(sum(r["integration_block_lpd"][b] for r in scores)) for b in range(config["integration_blocks"])],
        integration_particles_per_posterior_draw=config["integration_particles"],
        independent_integration_blocks=config["integration_blocks"],
        integration_max_block_gap=float(max(gaps)), integration_median_block_gap=float(np.median(gaps)),
        integration_n_block_gap_above_0_1=sum(gap > .1 for gap in gaps),
        integration_min_weights_ess=float(min(r["min_integration_weights_ess"] for r in scores)),
        integration_diagnostic_scope="Block gap measures new-person latent integration only, conditional on the same posterior draws. Weights ESS measures weight concentration, not posterior MCMC ESS.",
        elapsed_scoring_seconds=time.monotonic() - scoring_start, sampler=metrics,
        participant_joint_scoring=True, training_only_standardization=True)
    atomic(out / "fold_summary.json", summary)
    atomic(out / "status.json", dict(status, phase="COMPLETE", updated_utc=now(),
        sampler_quality_flags=metrics["quality_flags"], summary=str(out / "fold_summary.json")))
    print(json.dumps(summary, indent=2), flush=True)


def run(args):
    config = read(args.queue / "queue_config.json")
    validate_config(config)
    lock = (args.queue / "controller.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise ValueError("A controller already owns this queue")
    completed = 0
    if args.clear_stop:
        (args.queue / "STOP").unlink(missing_ok=True)
    try:
        for job in config["jobs"]:
            if (args.queue / "STOP").exists():
                atomic(args.queue / "queue_state.json", dict(phase="STOPPED", updated_utc=now()))
                return
            out = args.queue / "fits" / job["id"]
            status = read(out / "status.json", {})
            if status.get("phase") == "COMPLETE":
                continue
            if completed >= args.max_jobs:
                break
            if status.get("phase") == "FAILED" and not args.retry_failed:
                raise ValueError("Failed job needs explicit --retry-failed: " + job["id"])
            out.mkdir(parents=True, exist_ok=True)
            atomic(args.queue / "queue_state.json", dict(phase="RUNNING", updated_utc=now(),
                job=job, controller_pid=os.getpid(), max_jobs_this_invocation=args.max_jobs))
            with (out / "worker.log").open("a") as log:
                print(now(), "Starting", job["id"], flush=True)
                result = subprocess.run([config["python"], "-u", str(HERE / "cv_queue.py"), "worker",
                    "--queue", str(args.queue), "--job", job["id"]], cwd=config["logan_repo"],
                    stdout=log, stderr=subprocess.STDOUT)
            if result.returncode:
                atomic(out / "status.json", dict(phase="FAILED", updated_utc=now(), exitcode=result.returncode, job=job))
                raise ValueError("Worker failed; inspect " + str(out / "worker.log"))
            subprocess.run([config["python"], str(HERE / "summarize_cv.py"), "--queue", str(args.queue)],
                cwd=config["logan_repo"], check=True)
            completed += 1
            print(now(), "Completed", job["id"], flush=True)
        all_done = all(read(args.queue / "fits" / j["id"] / "status.json", {}).get("phase") == "COMPLETE" for j in config["jobs"])
        atomic(args.queue / "queue_state.json", dict(phase="COMPLETE" if all_done else "BOUNDED_STOP",
            updated_utc=now(), completed_this_invocation=completed, controller_pid=os.getpid()))
    except Exception as exc:
        atomic(args.queue / "queue_state.json", dict(phase="NEEDS_ATTENTION", updated_utc=now(), error=str(exc)))
        raise
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    prep = subs.add_parser("prepare")
    prep.add_argument("--inputs", type=Path, required=True)
    prep.add_argument("--queue", type=Path, required=True)
    prep.add_argument("--python", required=True)
    prep.add_argument("--logan-repo", type=Path, required=True)
    prep.add_argument("--policy", choices=["horizon1000", "map_scaled4"], default="horizon1000")
    prep.add_argument("--subset", choices=["all", "dopt"], default="all")
    prep.add_argument("--models")
    prep.add_argument("--warmup", type=int, default=500)
    prep.add_argument("--draws", type=int, default=500)
    prep.add_argument("--chains", type=int, default=2)
    prep.add_argument("--particles", type=int, default=128)
    for action in ("run", "start", "status", "stop", "worker"):
        sub = subs.add_parser(action)
        sub.add_argument("--queue", type=Path, required=True)
        if action in {"run", "start"}:
            sub.add_argument("--max-jobs", type=int, default=1)
            sub.add_argument("--retry-failed", action="store_true")
            sub.add_argument("--clear-stop", action="store_true")
        if action == "worker":
            sub.add_argument("--job", required=True)
    args = parser.parse_args(argv)
    args.queue = args.queue.resolve()
    if args.action == "prepare":
        prepare(args)
    elif args.action == "worker":
        worker(args)
    elif args.action == "run":
        run(args)
    elif args.action == "stop":
        (args.queue / "STOP").touch()
        print("Stop requested; current fit finishes and no further fit starts.")
    elif args.action == "status":
        config = read(args.queue / "queue_config.json")
        rows = [dict(read(args.queue / "fits" / j["id"] / "status.json", {"phase": "PENDING"}), job_id=j["id"]) for j in config["jobs"]]
        print(json.dumps(dict(state=read(args.queue / "queue_state.json"), jobs=rows), indent=2))
    elif args.action == "start":
        config = read(args.queue / "queue_config.json")
        validate_config(config)
        child = [config["python"], "-u", str(HERE / "cv_queue.py"), "run", "--queue", str(args.queue), "--max-jobs", str(args.max_jobs)]
        if args.retry_failed:
            child.append("--retry-failed")
        if args.clear_stop:
            child.append("--clear-stop")
        with (args.queue / "controller.log").open("a") as log:
            process = subprocess.Popen(child, stdin=subprocess.DEVNULL, stdout=log,
                stderr=subprocess.STDOUT, start_new_session=True)
        print(json.dumps(dict(started_controller_pid=process.pid, max_jobs=args.max_jobs, queue=str(args.queue)), indent=2))


if __name__ == "__main__":
    main()
