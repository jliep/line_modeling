#!/usr/bin/env python3
"""One-off continuation: audit the first fold, then finish primary/reference CV.

This adds no MCMC model changes. It calls the frozen bounded queue one job at
a time, preserves diagnostic warnings, and stops for serious numerical issues.
"""
import argparse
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


def now():
    return datetime.now(timezone.utc).isoformat()


def load(path, default=None):
    path = Path(path)
    return json.loads(path.read_text()) if path.exists() else default


def save(path, value):
    path = Path(path)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n")
    os.replace(temp, path)


def numeric_checks(summary):
    """Stop for unusable results; ordinary short-fit warnings stay descriptive."""
    import math
    sampler = summary["sampler"]
    reasons = []
    if sampler["total_posterior_draws"] <= 0:
        reasons.append("No posterior draws")
    if sampler["divergences"] >= sampler["total_posterior_draws"]:
        reasons.append("Every posterior transition diverged")
    if not math.isfinite(summary["total_joint_log_predictive_density"]):
        reasons.append("Nonfinite predictive score")
    return reasons


def first_fold_integration_audit(queue, job_id):
    """Country-representative and worst-gap people, fixed before comparing models."""
    import numpy as np
    from cv_core import assemble_design, read_csv, score_new_participants, POPULATION
    from cv_queue import validate_config
    config = load(queue / "queue_config.json")
    validate_config(config)
    job = next(j for j in config["jobs"] if j["id"] == job_id)
    folder = queue / "fits" / job_id
    original = load(folder / "private/heldout_participant_scores.json")
    inputs = Path(config["inputs"])
    design = assemble_design(read_csv(inputs / "actual_main_nonrepeat_trials.csv"),
        read_csv(inputs / ("model_scores_" + config["policy"] + ".csv")),
        read_csv(inputs / "original_covariates.csv"), read_csv(inputs / "participant_folds.csv"),
        job["model"], job["subset"], job["fold"])
    chosen = {r["participant_hash"] for r in sorted(original,
        key=lambda r: (-r["integration_block_gap"], r["participant_hash"]))[:20]}
    for country in sorted({r["country"] for r in original}):
        chosen.add(min((r for r in original if r["country"] == country),
            key=lambda r: r["participant_hash"])["participant_hash"])
    design["test"] = [p for p in design["test"] if p["participant_hash"] in chosen]
    with np.load(folder / "population_checkpoint.npz") as data:
        population = {key: data[key].reshape((-1,) + data[key].shape[2:]) for key in POPULATION}
    refined = score_new_participants(population, design, job["fold"], job["subset"],
        particles=512, blocks=2, seed=config["integration_seed"])
    previous = {r["participant_hash"]: r for r in original}
    differences = np.asarray([r["log_predictive_density"] - previous[r["participant_hash"]]["log_predictive_density"] for r in refined])
    block_totals = [sum(r["integration_block_lpd"][b] for r in refined) for b in range(2)]
    receipt = dict(created_utc=now(), job=job_id, participants=len(refined),
        selection="One SHA-ordered participant per country plus20largest128-particle independent-block gaps",
        base_particles=128, refined_particles=512, independent_blocks=2,
        median_absolute_lpd_change=float(np.median(abs(differences))),
        q95_absolute_lpd_change=float(np.quantile(abs(differences), .95)),
        maximum_absolute_lpd_change=float(max(abs(differences))),
        selected_total_lpd_change=float(differences.sum()),
        refined_total_lpd_by_block=block_totals, refined_total_block_gap=float(abs(block_totals[1] - block_totals[0])),
        refined_min_weights_ess=float(min(r["min_integration_weights_ess"] for r in refined)),
        interpretation="Latent-new-participant integration diagnostic conditional on the same posterior; not an MCMC-convergence test")
    # Tolerances screen numerical precision, not substantive superiority.
    reasons = []
    if receipt["median_absolute_lpd_change"] > .05:
        reasons.append("Median128vs512lpdchange exceeds0.05")
    if receipt["q95_absolute_lpd_change"] > .25 or receipt["maximum_absolute_lpd_change"] > 1.0:
        reasons.append("Large128vs512individual predictive change")
    if abs(receipt["selected_total_lpd_change"]) > 2.0 or receipt["refined_total_block_gap"] > 2.0:
        reasons.append("Selected-person total latent-integration error needs review")
    receipt["continuation_blockers"] = reasons
    save(queue / "first_fold_integration_audit.json", receipt)
    return receipt


def merge_view(queues, out):
    """Link immutable fit outputs for aggregation without copying or refitting."""
    out.mkdir(exist_ok=True)
    fits = out / "fits"
    fits.mkdir(exist_ok=True)
    configs = [load(q / "queue_config.json") for q in queues]
    first = configs[0]
    common_keys = ["policy", "subset", "inputs", "num_samples", "num_warmup", "n_chains"]
    if any(any(c[key] != first[key] for key in common_keys) for c in configs):
        raise ValueError("Cannot merge different CV designs")
    jobs, models = [], []
    for queue, config in zip(queues, configs):
        models.extend(config["models"])
        for job in config["jobs"]:
            jobs.append(job)
            target = queue / "fits" / job["id"]
            link = fits / job["id"]
            if not link.is_symlink():
                link.symlink_to(target, target_is_directory=True)
    if len(set(models)) != len(models):
        raise ValueError("Repeated model across merged CV queues")
    # This is explicitly a read-only postprocessing view, not an executable queue.
    save(out / "queue_config.json", dict(postprocessing_only=True, jobs=jobs, models=models,
        policy=first["policy"], subset=first["subset"],
        source_queue_configs=[str(q / "queue_config.json") for q in queues]))
    subprocess.run([first["python"], str(HERE / "summarize_cv.py"), "--queue", str(out)], check=True)


def run(args):
    from cv_queue import validate_config
    lock = (HERE / "continuation.lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise ValueError("Comparison continuation already running")
    state_path = HERE / "continuation_state.json"
    own_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    def publish(phase, **kwargs):
        save(state_path, dict(phase=phase, updated_utc=now(), pid=os.getpid(),
            implementation_sha256=own_hash, primary=str(args.primary), references=str(args.references), **kwargs))
    def wait(seconds, phase, **kwargs):
        publish(phase, **kwargs)
        time.sleep(seconds)
    try:
        for q in [args.primary, args.references]:
            validate_config(load(q / "queue_config.json"))
        first_id = "H1_b7__all__fold0"
        while True:
            first_status = load(args.primary / "fits" / first_id / "status.json", {})
            if first_status.get("phase") == "COMPLETE":
                break
            if first_status.get("phase") == "FAILED":
                raise ValueError("First H1fold failed; inspect worker log")
            wait(30, "WAITING_FIRST_FOLD", first_fold_phase=first_status.get("phase"))
        publish("AUDITING_FIRST_FOLD")
        first_summary = load(args.primary / "fits" / first_id / "fold_summary.json")
        blockers = numeric_checks(first_summary)
        if blockers:
            raise ValueError("First-fold sampler requires review: " + "; ".join(blockers))
        audit = load(args.primary / "first_fold_integration_audit.json")
        if audit is None:
            audit = first_fold_integration_audit(args.primary, first_id)
        if audit["continuation_blockers"]:
            raise ValueError("First-fold integration requires review: " + "; ".join(audit["continuation_blockers"]))
        # One bounded worker at a time across both queues keeps memory bounded.
        for queue in [args.primary, args.references]:
            config = load(queue / "queue_config.json")
            for job in config["jobs"]:
                if (HERE / "STOP_CONTINUATION").exists():
                    publish("STOPPED")
                    return
                folder = queue / "fits" / job["id"]
                status = load(folder / "status.json", {})
                if status.get("phase") == "COMPLETE":
                    blockers = numeric_checks(load(folder / "fold_summary.json"))
                    if blockers:
                        raise ValueError(job["id"] + ": " + "; ".join(blockers))
                    continue
                # The initial bounded controller may be doing its last aggregate.
                while True:
                    probe = (queue / "controller.lock").open("a")
                    try:
                        fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        fcntl.flock(probe, fcntl.LOCK_UN)
                        probe.close()
                        break
                    except BlockingIOError:
                        probe.close()
                        wait(5, "WAITING_QUEUE_LOCK", job=job["id"])
                publish("RUNNING_PRIMARY" if queue == args.primary else "RUNNING_REFERENCES", job=job["id"])
                with (HERE / "continuation_workers.log").open("a") as log:
                    process = subprocess.Popen([config["python"], "-u", str(HERE / "cv_queue.py"), "run",
                        "--queue", str(queue), "--max-jobs", "1"], stdout=log, stderr=subprocess.STDOUT,
                        cwd=config["logan_repo"])
                    while process.poll() is None:
                        wait(30, "RUNNING_PRIMARY" if queue == args.primary else "RUNNING_REFERENCES",
                            job=job["id"], controller_pid=process.pid,
                            worker_phase=load(folder / "status.json", {}).get("phase"))
                if process.returncode:
                    raise ValueError("Bounded CV worker failed for " + job["id"])
                blockers = numeric_checks(load(folder / "fold_summary.json"))
                if blockers:
                    raise ValueError(job["id"] + ": " + "; ".join(blockers))
                merge_view([args.primary, args.references], HERE / "combined_horizon1000_all")
        merge_view([args.primary, args.references], HERE / "combined_horizon1000_all")
        publish("COMPLETE", public_results=str(HERE / "combined_horizon1000_all/public"))
    except Exception as exc:
        publish("NEEDS_ATTENTION", error=str(exc))
        raise
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["run", "start", "status", "stop"])
    parser.add_argument("--primary", type=Path, default=HERE / "primary_horizon1000_all_v2")
    parser.add_argument("--references", type=Path, default=HERE / "reference_horizon1000_all_v2")
    args = parser.parse_args()
    args.primary, args.references = args.primary.resolve(), args.references.resolve()
    if args.action == "run":
        run(args)
    elif args.action == "status":
        print(json.dumps(load(HERE / "continuation_state.json", {}), indent=2))
    elif args.action == "stop":
        (HERE / "STOP_CONTINUATION").touch()
        print("Continuation will stop after its current bounded job.")
    else:
        config = load(args.primary / "queue_config.json")
        with (HERE / "continuation.log").open("a") as log:
            process = subprocess.Popen([config["python"], "-u", str(Path(__file__).resolve()), "run",
                "--primary", str(args.primary), "--references", str(args.references)],
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        print(json.dumps(dict(continuation_pid=process.pid), indent=2))


if __name__ == "__main__":
    main()
