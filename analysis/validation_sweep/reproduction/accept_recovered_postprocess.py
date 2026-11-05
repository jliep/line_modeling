#!/usr/bin/env python3
"""Certify saved-draw recovery and advance only its failed queue job for review.

Requires stopped workers/controller, frozen input hashes, completed postprocess,
and a hash-identified original NetCDF. Never rewrites the failed run receipt.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import shutil


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--recovery", type=Path, required=True)
    args = parser.parse_args()
    root, recovery = args.root.resolve(), args.recovery.resolve()
    spec = importlib.util.spec_from_file_location("frozen_queue", root / "analysis_queue.py")
    queue = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(queue)
    config_path = root / "queue_config.json"
    config = queue.read_json(config_path)
    with queue.exclusive_lock(root / "controller.lock"):
        state_path = root / "queue_state.json"
        state = queue.read_json(state_path)
        if state["config_sha256"] != queue.sha(config_path):
            raise ValueError("Queue configuration no longer matches its frozen state")
        queue.verify_inputs(config)
        status = queue.read_json(recovery / "recovery_status.json")
        if status["phase"] != "POSTPROCESS_COMPLETE_DIAGNOSTIC_REVIEW_REQUIRED":
            raise ValueError("Recovery has not genuinely completed")
        if status["resampled"] is not False:
            raise ValueError("Expected original saved draws without resampling")
        original_fit = Path(status["input"])
        attempt = original_fit.parent
        if queue.lock_active(attempt / "worker.lock"):
            raise ValueError("Original worker is still active")
        request = queue.read_json(attempt / "attempt.json")
        result = queue.read_json(attempt / "run_result.json")
        if result["exit_code"] != -6:
            raise ValueError("This guarded certificate only accepts the diagnosed SIGABRT attempt")
        job = next(job for job in state["jobs"] if job["id"] == request["job_id"])
        if job["status"] != "FAILED" or Path(job["attempts"][-1]) != attempt:
            raise ValueError("Queue no longer points to this failed attempt")
        if request["config_sha256"] != state["config_sha256"]:
            raise ValueError("Attempt belongs to a different queue configuration")
        if digest(original_fit / "samples.nc") != status["samples_sha256"]:
            raise ValueError("Original saved NetCDF changed during recovery")
        summary = queue.read_json(recovery / "summary.json")
        for key in ("model", "subset", "failure_policy"):
            expected = job["policy" if key == "failure_policy" else key]
            if summary[key] != expected:
                raise ValueError("Recovered {} differs from queued job".format(key))
        score_file = Path(config["snapshot"]) / ("model_scores_{}.csv".format(job["policy"]))
        if summary["scores_sha256"] != queue.sha(score_file):
            raise ValueError("Recovered model score hash differs from frozen queue")
        if summary["resampled"] is not False:
            raise ValueError("Recovered summary does not certify saved original draws")
        for key in ("elpd_loo", "elpd_loo_se", "p_loo", "max_rhat_population"):
            if not math.isfinite(summary[key]):
                raise ValueError("Nonfinite recovered diagnostic: {}".format(key))
        if not (recovery / "loo_pointwise.nc").is_file():
            raise ValueError("Recovered pointwise diagnostics missing")
        # Accept the recovery utility's first-version spelling without changing
        # the archived output. The queue receives its established schema.
        summary["pareto_k_gt_0.7"] = summary.get("pareto_k_gt_0.7", summary.get("pareto_k_gt_0_7", 0))
        queued_summary = recovery / "queue_summary.json"
        if queued_summary.exists():
            raise ValueError("Recovery has already been submitted to the queue")
        queue.atomic_json(queued_summary, summary)
        certificate = dict(
            created_utc=datetime.now(timezone.utc).isoformat(),
            action="promote_failed_saved_draws_to_complete_review",
            statistical_model_changed=False, resampled=False,
            queue_config_sha256=state["config_sha256"],
            request_sha256=digest(attempt / "attempt.json"),
            preserved_failed_result_sha256=digest(attempt / "run_result.json"),
            preserved_failed_fit_status_sha256=digest(original_fit / "fit_status.json"),
            samples_sha256=status["samples_sha256"],
            recovered_summary_sha256=digest(recovery / "summary.json"),
            queue_summary_sha256=digest(queued_summary),
            recovery_script_sha256=status["driver_sha256"],
            certificate_script_sha256=digest(Path(__file__)),
            recovered_summary=str(queued_summary),
            diagnosed_cause="macOS AppKit initialization from interactive Matplotlib backend; use Agg",
        )
        queue.atomic_json(recovery / "recovery_certificate.json", certificate)
        backup = recovery / "queue_state_before_promotion.json"
        shutil.copy2(state_path, backup)
        job.update(status="COMPLETE_REVIEW", summary=str(queued_summary),
            diagnostics=queue.diagnostic_flags(summary) + ["Postprocessing recovered after plotting-runtime failure"],
            finished_utc=queue.now(), recovery_certificate=str(recovery / "recovery_certificate.json"))
        job.pop("error", None)
        state["current_job"] = None
        queue.save_state(root, state, "READY", "Saved-draw recovery certified; diagnostic review required")
        queue.event(root, "COMPLETE_REVIEW recovered {} without resampling; certificate={}".format(
            job["id"], recovery / "recovery_certificate.json"))
        print(json.dumps({"job": job["id"], "status": job["status"],
            "diagnostics": job["diagnostics"], "certificate": str(recovery / "recovery_certificate.json")}, indent=2))


if __name__ == "__main__":
    main()
