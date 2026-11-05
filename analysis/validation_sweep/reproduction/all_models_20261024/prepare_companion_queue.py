#!/usr/bin/env python3
"""Pin missing-depth ordinal fits without changing a running comparison queue.

Preparation never starts sampling. Start checks that the predecessor queue has
finished and releases its worker/controller locks. The original queue runner,
model, human data, settings, and shared model scores remain identical.
"""
from __future__ import annotations

import argparse
import csv
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time
from datetime import datetime, timezone


DEFAULT_MODELS = ["new_L{}h".format(n) for n in range(3, 8)]
TERMINAL = {"COMPLETE", "COMPLETE_REVIEW"}


def read_json(path):
    return json.loads(Path(path).read_text())


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def atomic_json(path, value):
    path = Path(path)
    temporary = path.with_name(path.name + ".{}.tmp".format(os.getpid()))
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def rows(path):
    with Path(path).open(newline="") as stream:
        values = list(csv.DictReader(stream))
    ids = [row["stimulus"] for row in values]
    if len(values) != 39 or len(set(ids)) != 39:
        raise ValueError("Expected all 39 unique stimuli in {}".format(path))
    return {row["stimulus"]: row for row in values}


def verify_inputs(config):
    for filename, digest in config["input_sha256"].items():
        if sha(filename) != digest:
            raise ValueError("Pinned input changed: {}".format(filename))


def preflight(pointer_path, runs=5):
    if runs != 5:
        raise ValueError("The ordinal companion extends the frozen five-run grid; use --runs 5")
    pointer = read_json(pointer_path)
    if pointer.get("source_commit") != "2622435":
        raise ValueError("Ordinal queue pointer has the wrong source")
    base = Path(pointer["base_root"])
    if sha(base / "queue_config.json") != pointer["base_config_sha256"]:
        raise ValueError("Ordinal predecessor configuration differs from pointer")
    config = read_json(base / "queue_config.json")
    if config.get("source_commit") != "2622435":
        raise ValueError("Ordinal predecessor has the wrong source")
    verify_inputs(config)
    return dict(base_root=str(base), companion_models=pointer.get("companion_models", DEFAULT_MODELS),
                queue_runner=pointer["queue_runner"], ready=True,
                note="Preflight validates existing pinned inputs; full new score coverage is checked after CSV sync")


def verify_shared_scores(old_path, new_path, shared_models):
    old, new = rows(old_path), rows(new_path)
    if old.keys() != new.keys():
        raise ValueError("The old and new snapshots use different stimuli")
    for stimulus, before in old.items():
        after = new[stimulus]
        for key in ["map", "condition", "in_d_optimal"] + list(shared_models):
            if before[key] != after[key]:
                raise ValueError("Shared score/metadata changed: {} {}. Use a separate full-grid queue for ten-run inputs.".format(stimulus, key))


def prepare(base_root, snapshot, output, models=DEFAULT_MODELS):
    base_root, snapshot, output = [Path(p).resolve() for p in (base_root, snapshot, output)]
    if (output / "queue_config.json").exists():
        raise ValueError("Companion queue already exists; inspect its status")
    base_path = base_root / "queue_config.json"
    base = read_json(base_path)
    verify_inputs(base)
    if not models or len(set(models)) != len(models):
        raise ValueError("Supply distinct models")
    readiness = read_json(snapshot / "fit_readiness.json")
    if readiness.get("source_commit") != "2622435" or not readiness.get("source_verified"):
        raise ValueError("Need verified source-2622435 scores")
    policy = "horizon_capped"
    table_name = "model_scores_{}.csv".format(policy)
    table = readiness["tables"][table_name]
    if sha(snapshot / table_name) != table["sha256"]:
        raise ValueError("Score table differs from readiness receipt")
    data = rows(snapshot / table_name)
    for model in models:
        if model not in table["ready_models"]:
            raise ValueError("{} lacks complete full-panel coverage".format(model))
        if table["model_provenance"][model].get("runs_per_map") != 5:
            raise ValueError("Companion queue requires the same five runs; ten-run models need a separate full grid")
        if any(not math.isfinite(float(row[model])) for row in data.values()):
            raise ValueError("Nonfinite {} score".format(model))
    base_jobs = {job["id"] for job in base["jobs"]}
    shared = sorted({job["model"] for job in base["jobs"] if job["policy"] == policy})
    verify_shared_scores(Path(base["snapshot"]) / table_name, snapshot / table_name, shared)
    jobs = []
    for subset in ("all", "dopt"):
        for model in models:
            job = dict(model=model, subset=subset, policy=policy,
                       id="{}__{}__{}".format(policy, model, subset))
            if job["id"] in base_jobs:
                raise ValueError("Job already exists in predecessor: {}".format(job["id"]))
            jobs.append(job)
    config = dict(base)
    config.update(root=str(output), snapshot=str(snapshot), jobs=jobs,
                  created_utc=datetime.now(timezone.utc).isoformat(),
                  predecessor_root=str(base_root), predecessor_config_sha256=sha(base_path),
                  extension_note="Missing-depth five-run replication only; no changes to the predecessor queue")
    # The original runner remains pinned and unchanged. Replace only snapshot
    # hashes; runtime/model/human-data provenance is inherited exactly.
    old_snapshot = Path(base["snapshot"]).resolve()
    config["input_sha256"] = {p: digest for p, digest in base["input_sha256"].items()
                              if not Path(p).resolve().is_relative_to(old_snapshot)}
    for path in (snapshot / table_name, snapshot / "fit_readiness.json", Path(__file__).resolve(), base_path):
        config["input_sha256"][str(path)] = sha(path)
    output.mkdir(parents=True, exist_ok=True)
    with (output / "queue_config.json").open("x") as stream:
        json.dump(config, stream, indent=2)
        stream.write("\n")
    return dict(root=str(output), jobs=len(jobs), started=False, ready=True)


def locked(path):
    path = Path(path)
    if not path.exists():
        return False
    with path.open("a+") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(stream, fcntl.LOCK_UN)
    return False


def start(output):
    output = Path(output).resolve()
    config = read_json(output / "queue_config.json")
    verify_inputs(config)
    base = Path(config["predecessor_root"])
    if sha(base / "queue_config.json") != config["predecessor_config_sha256"]:
        raise ValueError("Predecessor configuration changed")
    state = read_json(base / "queue_state.json")
    if state.get("phase") != "COMPLETE" or any(j["status"] not in TERMINAL for j in state["jobs"]):
        raise ValueError("Predecessor has pending fits; do not launch a second grid concurrently")
    if locked(base / "controller.lock") or any(locked(p) for p in base.glob("grid/*/attempt_*/worker.lock")):
        raise ValueError("Predecessor still has an active controller/worker")
    runner = next((Path(p) for p in config["input_sha256"] if Path(p).name == "analysis_queue.py"), None)
    if runner is None:
        raise ValueError("Pinned queue runner is missing")
    env = dict(os.environ, MPLBACKEND="Agg")
    return subprocess.call([sys.executable, str(runner), "--root", str(output), "start"], env=env)


def publish_watch(output, phase, message):
    value = dict(phase=phase, message=message, pid=os.getpid(),
                 heartbeat_utc=datetime.now(timezone.utc).isoformat(),
                 local_execution="Progress requires this computer to remain awake")
    atomic_json(Path(output) / "watcher_state.json", value)
    return value


def watch_cycle(output):
    """Run one read/guard/start cycle; True means stop, never retry failures."""
    output = Path(output).resolve()
    if (output / "WATCHER_STOP").exists():
        publish_watch(output, "STOPPED", "Watcher stop requested; no fit launched")
        return True
    config = read_json(output / "queue_config.json")
    verify_inputs(config)
    base = Path(config["predecessor_root"])
    if sha(base / "queue_config.json") != config["predecessor_config_sha256"]:
        raise ValueError("Predecessor configuration changed")
    # The original queue owns runtime errors. Do not restart or retry it here.
    state = read_json(base / "queue_state.json")
    phase = state.get("phase", "UNKNOWN")
    if phase.startswith("PAUSED") or phase in {"STOPPED", "NEEDS_ATTENTION"} or any(j["status"] == "FAILED" for j in state["jobs"]):
        publish_watch(output, "BASE_NEEDS_ATTENTION", "Predecessor phase {}; inspect its error before explicitly restarting a reviewed watcher".format(phase))
        return True
    own_path = output / "queue_state.json"
    if own_path.exists():
        own = read_json(own_path)
        if own.get("phase") == "COMPLETE":
            publish_watch(output, "ALREADY_COMPLETE", "Companion queue already completed")
            return True
        if own.get("phase", "").startswith("PAUSED") or any(j["status"] == "FAILED" for j in own["jobs"]):
            publish_watch(output, "COMPANION_NEEDS_ATTENTION", "Companion has an unresolved failure; no automatic retry")
            return True
    if locked(output / "controller.lock"):
        publish_watch(output, "ALREADY_RUNNING", "Companion controller already owns the queue")
        return True
    if phase == "COMPLETE" and all(j["status"] in TERMINAL for j in state["jobs"]):
        if locked(base / "controller.lock") or any(locked(p) for p in base.glob("grid/*/attempt_*/worker.lock")):
            publish_watch(output, "WAITING", "Predecessor finished; waiting for its controller and worker locks to close")
            return False
        code = start(output)
        if code:
            raise RuntimeError("Companion start exited {}; no retry".format(code))
        publish_watch(output, "LAUNCHED", "Companion queue start accepted after predecessor completion")
        return True
    publish_watch(output, "WAITING", "Waiting for predecessor queue; phase={} current_job={}".format(phase, state.get("current_job")))
    return False


def watch(output, interval=60):
    output = Path(output).resolve()
    with (output / "watcher.lock").open("a+") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        try:
            while not watch_cycle(output):
                time.sleep(interval)
        except Exception as exc:
            publish_watch(output, "FAILED", "{}: {}. No automatic retry.".format(type(exc).__name__, exc))
            return 2
    return 0


def start_when_ready(output, interval=60):
    output = Path(output).resolve()
    verify_inputs(read_json(output / "queue_config.json"))
    if locked(output / "watcher.lock"):
        return dict(started=False, watcher_active=True, root=str(output))
    previous = output / "watcher_state.json"
    if previous.exists():
        phase = read_json(previous)["phase"]
        if phase in {"FAILED", "BASE_NEEDS_ATTENTION", "COMPANION_NEEDS_ATTENTION", "STOPPED"}:
            raise ValueError("Watcher stopped with {}; inspect the preserved state and explicitly reset it after review".format(phase))
    if (output / "WATCHER_STOP").exists():
        raise ValueError("WATCHER_STOP exists; clear only after reviewing the stop request")
    env = dict(os.environ, MPLBACKEND="Agg")
    with (output / "watcher.log").open("a") as stream:
        child = subprocess.Popen([sys.executable, "-u", str(Path(__file__).resolve()),
                                  "_watch", "--output", str(output), "--interval", str(interval)],
                                 stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
                                 start_new_session=True, env=env)
    return dict(started=True, watcher_pid=child.pid, detached=True, root=str(output),
                local_execution="Progress requires this computer to remain awake")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    check = actions.add_parser("preflight")
    check.add_argument("--pointer", type=Path, required=True)
    check.add_argument("--runs", type=int, default=5)
    make = actions.add_parser("prepare")
    make.add_argument("--base-root", type=Path, required=True)
    make.add_argument("--snapshot", type=Path, required=True)
    make.add_argument("--output", type=Path, required=True)
    make.add_argument("--models", nargs="+", default=DEFAULT_MODELS)
    run = actions.add_parser("start")
    run.add_argument("--output", type=Path, required=True)
    for action in ("start-when-ready", "_watch", "watcher-status", "stop-watcher"):
        watch_parser = actions.add_parser(action)
        watch_parser.add_argument("--output", type=Path, required=True)
        if action in ("start-when-ready", "_watch"):
            watch_parser.add_argument("--interval", type=int, default=60)
    args = parser.parse_args()
    try:
        if args.action == "preflight":
            print(json.dumps(preflight(args.pointer, args.runs), indent=2))
        elif args.action == "prepare":
            print(json.dumps(prepare(args.base_root, args.snapshot, args.output, args.models), indent=2))
        elif args.action == "start":
            raise SystemExit(start(args.output))
        elif args.action == "start-when-ready":
            if args.interval < 5:
                raise ValueError("Watcher interval must be at least five seconds")
            print(json.dumps(start_when_ready(args.output, args.interval), indent=2))
        elif args.action == "_watch":
            raise SystemExit(watch(args.output, args.interval))
        elif args.action == "stop-watcher":
            (args.output / "WATCHER_STOP").touch(exist_ok=True)
            print("Watcher stop requested; this does not interrupt a running fit")
        else:
            path = args.output / "watcher_state.json"
            report = read_json(path) if path.exists() else dict(phase="NOT_STARTED")
            report["watcher_active"] = locked(args.output / "watcher.lock")
            print(json.dumps(report, indent=2))
    except (ValueError, KeyError, OSError, RuntimeError) as exc:
        parser.exit(2, "Companion queue: {}\n".format(exc))


if __name__ == "__main__":
    main()
