#!/usr/bin/env python3
"""Detached, sequential local queue for the frozen Logan ordinal comparisons.

The controller survives terminal disconnects. Computation only progresses while
this computer is awake. A separate worker lock permits safe controller recovery
without duplicating an already running fit.
"""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

MODELS = ["new_L1h", "new_L2h", "new_L0", "old_L1h_n50", "old_L0_n50",
          "old_L2h_n50", "legacy_fullinfo_original", "joe"]
TERMINAL = {"COMPLETE", "COMPLETE_REVIEW"}
HERE = Path(__file__).resolve().parent
_OWNED_WORKERS = {}
_DETACHED_CONTROLLERS = {}


def now():
    return datetime.now(timezone.utc).isoformat()


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text())


def atomic_json(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


@contextmanager
def exclusive_lock(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def lock_active(path):
    try:
        with exclusive_lock(path):
            return False
    except BlockingIOError:
        return True


def job_specs():
    jobs = [dict(model=model, subset=subset, policy="horizon_capped")
            for subset in ("all", "dopt") for model in MODELS]
    jobs += [dict(model=model, subset=subset, policy="complete_case")
             for subset in ("all", "dopt") for model in ("new_L0", "old_L0_n50")]
    for job in jobs:
        job["id"] = "{policy}__{model}__{subset}".format(**job)
    return jobs


def initialize(args):
    root = args.root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    config_path = root / "queue_config.json"
    if config_path.exists():
        raise ValueError("Queue configuration already exists; use its status/start commands")
    repo, snapshot, anon = args.logan_repo.resolve(), args.snapshot.resolve(), args.anon_data.resolve()
    driver = args.driver.resolve()
    # Preserve the venv executable path: resolving its symlink would silently
    # invoke the system interpreter without the scientific environment.
    python = args.python.absolute() if args.python else repo / ".venv/bin/python"
    readiness = read_json(snapshot / "fit_readiness.json")
    if readiness.get("source_commit") != "2622435" or not readiness.get("source_verified"):
        raise ValueError("Expected a verified source-2622435 score snapshot")
    for job in job_specs():
        table_name = "model_scores_{}.csv".format(job["policy"])
        table = readiness["tables"][table_name]
        if job["model"] not in table["ready_models"]:
            raise ValueError("{} is not fit-ready for {}".format(job["model"], job["policy"]))
        if sha(snapshot / table_name) != table["sha256"]:
            raise ValueError("Score export differs from its readiness receipt")
    paths = [Path(__file__).resolve(), driver, snapshot / "fit_readiness.json",
             snapshot / "model_scores_horizon_capped.csv",
             snapshot / "model_scores_complete_case.csv",
             repo / "uv.lock", repo / "pyproject.toml"]
    paths += list(anon.glob("*.parquet"))
    if len(list(anon.glob("*.parquet"))) != 2:
        raise ValueError("Expected the anonymous participant/trial parquet pair")
    paths += [repo / "data" / name for name in (
        "per-stimulus-measures.csv", "map-features.csv", "starting-positions.csv")]
    paths += sorted((repo / "src/line_cutting").rglob("*.py"))
    if not python.is_file():
        raise ValueError("Python executable is unavailable")
    config = dict(schema_version=1, created_utc=now(), source_commit="2622435",
                  root=str(root), logan_repo=str(repo), snapshot=str(snapshot),
                  anon_data=str(anon), driver=str(driver), python=str(python),
                  num_warmup=2000, num_samples=2000, n_chains=4,
                  target_accept=args.target_accept, seed=1234,
                  minimum_free_bytes=int(args.minimum_free_gb * 1024 ** 3),
                  input_sha256={str(p): sha(p) for p in paths}, jobs=job_specs(),
                  local_execution="Progress requires this computer to remain awake")
    with config_path.open("x") as stream:
        json.dump(config, stream, indent=2)
        stream.write("\n")
    print(json.dumps({"config": str(config_path), "jobs": len(config["jobs"]),
                      "started": False, "local_execution": config["local_execution"]}, indent=2))


def verify_inputs(config):
    for path, expected in config["input_sha256"].items():
        if not Path(path).is_file() or sha(path) != expected:
            raise ValueError("Frozen analysis input changed or disappeared: {}".format(path))


def initial_state(config, config_path):
    return dict(schema_version=1, config_sha256=sha(config_path), created_utc=now(),
                phase="READY", controller_pid=None, current_job=None,
                jobs=[dict(job, status="PENDING", attempts=[], diagnostics=[])
                      for job in config["jobs"]])


def save_state(root, state, phase=None, message=None):
    if phase:
        state["phase"] = phase
    if message is not None:
        state["message"] = message
    state["heartbeat_utc"] = now()
    atomic_json(root / "queue_state.json", state)


def event(root, message):
    with (root / "queue.log").open("a") as stream:
        stream.write("{} {}\n".format(now(), message))


def fit_command(config, job, output):
    return [config["python"], "-u", config["driver"], config["anon_data"], str(output),
            "--scores", str(Path(config["snapshot"]) / ("model_scores_{}.csv".format(job["policy"]))),
            "--model", job["model"], "--subset", job["subset"],
            "--num-warmup", str(config["num_warmup"]),
            "--num-samples", str(config["num_samples"]),
            "--n-chains", str(config["n_chains"]), "--chain-method", "parallel",
            "--target-accept", str(config["target_accept"]), "--seed", str(config["seed"])]


def launch_attempt(root, config, state, job):
    parent = root / "grid" / job["id"]
    parent.mkdir(parents=True, exist_ok=True)
    number = len(job["attempts"]) + 1
    attempt = parent / "attempt_{:02d}".format(number)
    while attempt.exists():
        number += 1
        attempt = parent / "attempt_{:02d}".format(number)
    attempt.mkdir()
    request = dict(created_utc=now(), command=fit_command(config, job, attempt / "fit"),
                   cwd=config["logan_repo"], driver_sha256=sha(config["driver"]),
                   config_sha256=state["config_sha256"], job_id=job["id"])
    atomic_json(attempt / "attempt.json", request)
    job["attempts"].append(str(attempt))
    job["status"] = "STARTING"
    state["current_job"] = job["id"]
    save_state(root, state, "RUNNING", "Launching {}".format(job["id"]))
    with (attempt / "worker.log").open("a") as stream:
        worker = subprocess.Popen(
            [sys.executable, "-u", str(Path(__file__).resolve()), "--root", str(root),
             "_worker", "--attempt", str(attempt)],
            stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
            start_new_session=True)
    job["worker_pid"] = worker.pid
    _OWNED_WORKERS[str(attempt)] = worker
    job["status"] = "RUNNING"
    save_state(root, state)
    event(root, "START {} attempt={} worker_pid={}".format(job["id"], number, worker.pid))
    return attempt


def worker(attempt):
    attempt = Path(attempt)
    with exclusive_lock(attempt / "worker.lock"):
        if (attempt / "run_result.json").exists():
            raise ValueError("This attempt already has a terminal result")
        request = read_json(attempt / "attempt.json")
        result = dict(started_utc=now(), worker_pid=os.getpid())
        try:
            env = dict(os.environ, MPLCONFIGDIR="/tmp/lines-analysis-plot-cache",
                       XDG_CACHE_HOME="/tmp/lines-analysis-xdg-cache")
            with (attempt / "fit.log").open("a") as stream:
                child = subprocess.Popen(request["command"], cwd=request["cwd"], env=env,
                                         stdin=subprocess.DEVNULL, stdout=stream,
                                         stderr=subprocess.STDOUT)
                result["fit_pid"] = child.pid
                atomic_json(attempt / "worker_status.json", result)
                result["exit_code"] = child.wait()
        except Exception as exc:
            result.update(exit_code=99, error="{}: {}".format(type(exc).__name__, exc))
        result["finished_utc"] = now()
        atomic_json(attempt / "run_result.json", result)


def wait_for_attempt(root, state, attempt, startup_grace=15):
    started = time.monotonic()
    while not (attempt / "run_result.json").exists():
        if time.monotonic() - started > startup_grace and not lock_active(attempt / "worker.lock"):
            raise RuntimeError("Fit worker vanished without a terminal receipt: {}".format(attempt))
        save_state(root, state, "RUNNING")
        time.sleep(2)
    owned = _OWNED_WORKERS.pop(str(attempt), None)
    if owned is not None:
        owned.wait(timeout=5)
    return read_json(attempt / "run_result.json")


def diagnostic_flags(summary):
    flags = []
    divergences = summary.get("divergences")
    if divergences is None:
        flags.append("Missing divergence count")
    elif divergences:
        flags.append("{} divergent draws".format(divergences))
    rhat = summary.get("max_rhat_population")
    if rhat is None or not math.isfinite(float(rhat)):
        flags.append("Missing/nonfinite population R-hat")
    elif float(rhat) > 1.01:
        flags.append("Population R-hat exceeds 1.01: {:.4f}".format(float(rhat)))
    if summary.get("pareto_k_gt_0.7", 0):
        flags.append("{} PSIS-LOO observations have Pareto-k>0.7".format(summary["pareto_k_gt_0.7"]))
    return flags


def run_controller(root, retry_failed=False):
    root = Path(root).resolve()
    try:
        lock = exclusive_lock(root / "controller.lock")
        lock.__enter__()
    except BlockingIOError:
        return False
    try:
        config_path = root / "queue_config.json"
        config = read_json(config_path)
        state_path = root / "queue_state.json"
        state = read_json(state_path) if state_path.exists() else initial_state(config, config_path)
        if state["config_sha256"] != sha(config_path):
            raise ValueError("Queue config changed; create a new queue root")
        state["controller_pid"] = os.getpid()
        failed = [j for j in state["jobs"] if j["status"] == "FAILED"]
        if failed and not retry_failed:
            save_state(root, state, "PAUSED_RUNTIME_ERROR", "Inspect the failed attempt; retry requires explicit --retry-failed")
            return False
        if retry_failed:
            for job in failed:
                job["status"] = "PENDING"
            event(root, "Explicit failed-attempt retry requested; prior attempts preserved")
        event(root, "Controller started pid={}".format(os.getpid()))
        for job in state["jobs"]:
            if job["status"] in TERMINAL:
                continue
            state["current_job"] = job["id"]
            try:
                verify_inputs(config)
            except (ValueError, OSError) as exc:
                save_state(root, state, "PAUSED_INPUT_CHANGED", str(exc))
                event(root, str(exc))
                return False
            if job["status"] in {"RUNNING", "STARTING"}:
                attempt = Path(job["attempts"][-1])
                event(root, "Adopting existing attempt {}".format(attempt))
            else:
                if (root / "stop_requested.json").exists():
                    save_state(root, state, "STOPPED", "Stop requested; no new fit launched")
                    return True
                if shutil.disk_usage(root).free < config["minimum_free_bytes"]:
                    save_state(root, state, "PAUSED_DISK", "Free disk space is below the configured guard")
                    return False
                attempt = launch_attempt(root, config, state, job)
            try:
                result = wait_for_attempt(root, state, attempt)
                if result["exit_code"] != 0:
                    raise RuntimeError("Fit exited {}; inspect {}".format(result["exit_code"], attempt / "fit.log"))
                summary_path = attempt / "fit/summary.json"
                if not summary_path.is_file():
                    raise RuntimeError("Fit exited successfully but summary.json is missing")
                summary = read_json(summary_path)
                verify_inputs(config)
                job["diagnostics"] = diagnostic_flags(summary)
                job["status"] = "COMPLETE_REVIEW" if job["diagnostics"] else "COMPLETE"
                job["summary"] = str(summary_path)
                job["finished_utc"] = now()
                save_state(root, state)
                event(root, "{} {} diagnostics={}".format(job["status"], job["id"], job["diagnostics"]))
            except Exception as exc:
                job.update(status="FAILED", error="{}: {}".format(type(exc).__name__, exc))
                save_state(root, state, "PAUSED_RUNTIME_ERROR", job["error"])
                event(root, "PAUSED {} {}".format(job["id"], job["error"]))
                return False
        state["current_job"] = None
        save_state(root, state, "COMPLETE", "All fits completed; review flagged diagnostics before interpreting comparisons")
        event(root, "Queue complete")
        return True
    finally:
        lock.__exit__(None, None, None)


def status(root):
    root = Path(root).resolve()
    config_path, state_path = root / "queue_config.json", root / "queue_state.json"
    if not config_path.exists():
        return {"phase": "NOT_INITIALIZED", "root": str(root)}
    config = read_json(config_path)
    state = read_json(state_path) if state_path.exists() else initial_state(config, config_path)
    active = lock_active(root / "controller.lock")
    current = next((j for j in state["jobs"] if j["id"] == state.get("current_job")), None)
    report = dict(root=str(root), phase=state["phase"], controller_active=active,
                  controller_pid=state.get("controller_pid"), heartbeat_utc=state.get("heartbeat_utc"),
                  message=state.get("message"), stop_requested=(root / "stop_requested.json").exists(),
                  completed=sum(j["status"] in TERMINAL for j in state["jobs"]), expected=len(state["jobs"]),
                  review_required=sum(j["status"] == "COMPLETE_REVIEW" for j in state["jobs"]),
                  current_job=state.get("current_job"),
                  jobs=[{k: j.get(k) for k in ("id", "status", "diagnostics", "summary", "error")} for j in state["jobs"]],
                  local_execution="Progress requires this computer to remain awake")
    if current and current["attempts"]:
        attempt = Path(current["attempts"][-1])
        report["current_attempt"] = str(attempt)
        report["fit_log"] = str(attempt / "fit.log")
        path = attempt / "fit/fit_status.json"
        if path.exists():
            report["fit_status"] = read_json(path)
    return report


def start(root, retry_failed=False):
    root = Path(root).resolve()
    if lock_active(root / "controller.lock"):
        print(json.dumps(status(root), indent=2))
        return
    config = read_json(root / "queue_config.json")
    verify_inputs(config)
    stop = root / "stop_requested.json"
    if stop.exists():
        stop.unlink()
    command = [sys.executable, "-u", str(Path(__file__).resolve()), "--root", str(root), "_run"]
    if retry_failed:
        command.append("--retry-failed")
    with (root / "controller.log").open("a") as stream:
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=stream,
                                 stderr=subprocess.STDOUT, start_new_session=True)
    _DETACHED_CONTROLLERS[child.pid] = child
    print(json.dumps({"controller_pid": child.pid, "detached": True, "root": str(root),
                      "local_execution": "Progress requires this computer to remain awake"}, indent=2))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=HERE)
    actions = parser.add_subparsers(dest="action", required=True)
    init = actions.add_parser("init")
    init.add_argument("--logan-repo", type=Path, required=True)
    init.add_argument("--snapshot", type=Path, required=True)
    init.add_argument("--anon-data", type=Path, required=True)
    init.add_argument("--driver", type=Path, required=True)
    init.add_argument("--python", type=Path)
    init.add_argument("--target-accept", type=float, default=.99)
    init.add_argument("--minimum-free-gb", type=float, default=20)
    for action in ("start", "_run"):
        sub = actions.add_parser(action)
        sub.add_argument("--retry-failed", action="store_true")
    actions.add_parser("status")
    actions.add_parser("stop")
    sub = actions.add_parser("_worker")
    sub.add_argument("--attempt", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "init":
            if not 0 < args.target_accept < 1 or args.minimum_free_gb < 0:
                raise ValueError("Target acceptance must be between 0 and 1; disk guard must be nonnegative")
            initialize(args)
        elif args.action == "start":
            start(args.root, args.retry_failed)
        elif args.action == "status":
            print(json.dumps(status(args.root), indent=2))
        elif args.action == "stop":
            args.root.mkdir(parents=True, exist_ok=True)
            atomic_json(args.root / "stop_requested.json", {"requested_utc": now()})
            print("Stop requested: the current fit will finish; no subsequent fit will launch.")
        elif args.action == "_run":
            run_controller(args.root, args.retry_failed)
        elif args.action == "_worker":
            worker(args.attempt)
    except (ValueError, OSError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(2, "Queue error: {}\n".format(exc))


if __name__ == "__main__":
    main()
