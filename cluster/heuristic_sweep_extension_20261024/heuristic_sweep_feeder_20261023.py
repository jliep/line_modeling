#!/usr/bin/env python3
"""Detached, restartable Slurm submission feeder; never runs simulations itself.

All state lives in REPO/logs/feeder_20261023. STOP is a shared-file request,
so stopping also works after reconnecting to a different login node.
"""
import argparse
import csv
from datetime import datetime, timezone
import fcntl
import getpass
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import time


SOURCE = "2622435"
NAME_RE = re.compile(r"^(L0|L[1-7]h)-(pilot|early|midpilot|mid|high|full|auto)$")
CELL_RE = re.compile(r"^(\d+)_(\d+)$")
NONTERMINAL = {"PENDING", "RUNNING", "COMPLETING", "CONFIGURING", "REQUEUED", "RESIZING", "SUSPENDED", "REQUEUE_FED", "REQUEUE_HOLD"}


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path, data):
    """Replace JSON atomically without exposing partially written state."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    with tmp.open("w") as handle:
        json.dump(data, handle, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def read_json(path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    return json.loads(path.read_text())


def model_name(n):
    return "L0" if n == 0 else f"L{n}h"


def name_model(name):
    match = NAME_RE.fullmatch(name.strip())
    return int(match.group(1)[1]) if match else None


def command(args, timeout=90, env=None):
    return subprocess.run(args, text=True, capture_output=True, timeout=timeout, env=env)


def helper_command(args, env, timeout=180):
    """Stop the entire helper process group on timeout; acceptance stays uncertain."""
    process = subprocess.Popen(args, text=True, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, env=env,
                               start_new_session=True)
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate()
        raise ValueError("Submission helper timed out; its process group was stopped. "
                         "Review submission_intent.json and Slurm before restarting.")
    return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)


def attempt_time(row):
    """Use Slurm Submit time or the accepted receipt time when available."""
    value = row.get("submit") or row.get("submitted_at")
    if not value or value in {"Unknown", "None", "N/A"}:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (ValueError, TypeError):
        return None


def newer_attempt(candidate, current):
    a, b = attempt_time(candidate), attempt_time(current)
    if a is not None and b is not None and a != b:
        return a > b
    return int(candidate["jobid"]) > int(current["jobid"])


def canonical_maps(repo):
    source = (repo / "src/main.jl").read_text()
    match = re.search(r"const CANONICAL_MAP_FILES = \[(.*?)\n\]", source, re.S)
    if not match:
        raise ValueError("Cannot locate canonical map list")
    maps = [Path(p).stem for p in re.findall(r'"([^"\n]+\.pddl)"', match.group(1))]
    if len(maps) != 28 or len(set(maps)) != 28:
        raise ValueError("Expected 28 distinct canonical maps")
    return maps


def decode_cell(cell):
    """Stable first-five IDs; block two adds runs5..9 without aliasing IDs."""
    if not 0 <= cell < 280:
        raise ValueError('Cell ID must be from 0 through 279')
    block, within = divmod(cell, 140)
    map_index, run_in_block = divmod(within, 5)
    return map_index, run_in_block + 5 * block


def validate_result(path, n, cell, maps):
    """Return row or None; -1 is a valid model outcome, not a retry request."""
    if not path.is_file():
        return None
    content = path.read_text()
    rows = list(csv.DictReader(io.StringIO(content)))
    if not rows and content.count("\n") < 2:
        return None
    if len(rows) != 1:
        raise ValueError("Expected one complete result row")
    row = rows[0]
    map_index, r = decode_cell(cell)
    m = maps[map_index]
    checks = [
        (row["map"], int(row["run"]), int(row["seed"])) == (m, r + 1, 1234 + 10000 * (map_index + 1) + r + 1),
        (int(row["level"]), int(row["depth"])) == (max(n - 1, 0), 0 if n == 0 else 1),
        int(row["n_agents"]) == 8, int(row["time_max"]) == 1000,
        row["zap"].lower() == "false", float(row["temperature"]) == .0001,
        row["order"].replace(" ", "") == "[1,2,3,4,5,6,7,8]",
        row["stuck_patience"] == "3", row["fallback_penalty"].lower() == "inf",
        row["eval_stepcost"].lower() == "false", row["tiebreak"] == "first",
    ]
    values = [int(row[f"agent_{i}"]) for i in range(1, 9)]
    elapsed = float(row["run_elapsed_seconds"])
    if not all(checks) or not all(v == -1 or v > 0 for v in values) or not math.isfinite(elapsed) or elapsed <= 0:
        raise ValueError("Result metadata or outcomes do not match the frozen experiment")
    return row


def scan_results(repo, maps, runs_per_map=5):
    complete, invalid = {}, {}
    counts = {}
    for n in range(8):
        failed = 0
        for cell in range(28 * runs_per_map):
            map_index, r = decode_cell(cell)
            m = maps[map_index]
            path = repo / "data/simulations" / f"{model_name(n)}_ghost_{SOURCE}_20261023" / f"{m}_run{r}/raw/{m}.csv"
            try:
                row = validate_result(path, n, cell, maps)
                if row is not None:
                    complete[n, cell] = row
                    failed += any(int(row[f"agent_{i}"]) < 0 for i in range(1, 9))
            except (ValueError, KeyError, OSError, csv.Error) as exc:
                invalid[n, cell] = f"{path}: {exc}"
        counts[model_name(n)] = {"complete": sum((n, c) in complete for c in range(28 * runs_per_map)), "expected": 28 * runs_per_map, "failed_runs": failed,
            "first5_complete": sum((n, c) in complete for c in range(140)), "first5_expected": 140,
            "extra5_complete": sum((n, c) in complete for c in range(140, 28 * runs_per_map))}
    return complete, invalid, counts


def parse_queue(text):
    """Parse squeue -r output, retaining foreign jobs in the soft-cap count."""
    rows = []
    for line in text.splitlines():
        if not line.strip():
            continue
        fields = line.strip().split("|")
        if len(fields) != 4:
            raise ValueError(f"Unrecognized squeue row: {line}")
        root, cell, name, state = [x.strip() for x in fields]
        rows.append({"jobid": root, "cell": int(cell) if cell.isdigit() else None, "name": name, "model": name_model(name), "state": state})
    return rows


def parse_accounting(text):
    rows = []
    for line in text.splitlines():
        if not line.strip():
            continue
        fields = [f.strip() for f in line.split("|")]
        if len(fields) == 7 and not fields[-1]:
            fields.pop()
        if len(fields) != 6:
            raise ValueError(f"Unrecognized sacct row: {line}")
        job, name, state, exitcode, submit, end = fields
        match = CELL_RE.fullmatch(job)
        n = name_model(name)
        if match and n is not None:
            rows.append({"jobid": match.group(1), "cell": int(match.group(2)), "model": n, "state": state.split()[0].rstrip("+"), "exitcode": exitcode, "submit": submit, "end": end})
    return rows


class Feeder:
    def __init__(self, args):
        self.args = args
        self.repo = Path(args.repo).expanduser().resolve()
        self.helper = Path(args.helper).expanduser().resolve()
        self.folder = self.repo / "logs/feeder_20261023"
        self.folder.mkdir(parents=True, exist_ok=True)
        self.stop_path = self.folder / "STOP"
        self.saved = read_json(self.folder / "persistent.json", {})
        self.saved.setdefault("cursor", 0)
        self.saved.setdefault("batch_size", args.batch_size)
        self.saved.setdefault("unknown_since", {})
        self.saved.setdefault("accepted_jobs", {})
        previous_target = self.saved.get('runs_per_map', 5)
        if args.action in ('run', 'start') and args.runs_per_map < previous_target:
            raise ValueError(f'Existing target is {previous_target} runs/map; restart with --runs-per-map {previous_target}')
        if args.action in ('run', 'start'):
            self.saved['runs_per_map'] = args.runs_per_map
        self.status = {"phase": "STARTING", "host": socket.gethostname(), "pid": os.getpid(), "source_commit": SOURCE}
        self.interrupted = False

    def log(self, message):
        print(f"{utc_now()} {message}", flush=True)

    def publish(self, phase, **updates):
        self.status.update(updates)
        self.status.update(phase=phase, heartbeat_utc=utc_now())
        atomic_json(self.folder / "state.json", self.status)
        atomic_json(self.folder / "persistent.json", self.saved)

    def stopping(self):
        return self.interrupted or self.stop_path.exists()

    def elapsed_unknown(self, key):
        since = self.saved["unknown_since"].setdefault(key, time.time())
        return time.time() - float(since)

    def check_source(self):
        if not self.helper.is_file():
            raise ValueError(f"Missing submission helper: {self.helper}")
        head = command(["git", "-C", str(self.repo), "rev-parse", "HEAD"])
        expected = command(["git", "-C", str(self.repo), "rev-parse", f"{SOURCE}^{{commit}}"])
        clean = command(["git", "-C", str(self.repo), "diff", "--quiet", "HEAD", "--", "src"])
        if head.returncode or expected.returncode or clean.returncode or head.stdout.strip() != expected.stdout.strip():
            raise ValueError("Frozen source changed or cannot be verified; expected pristine 2622435 src/")

    def queue(self):
        result = command(["squeue", "-r", "-h", "-u", self.args.username, "-o", "%F|%K|%j|%T"])
        if result.returncode:
            raise RuntimeError(f"squeue failed: {result.stderr.strip()}")
        return parse_queue(result.stdout)

    def submission_records(self):
        records = dict(self.saved["accepted_jobs"])
        ledger = self.repo / "logs/submitted_cells.jsonl"
        if ledger.exists():
            content = ledger.read_text()
            for line in content.splitlines():
                if not line.strip():
                    continue
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    if not content.endswith("\n") and line == content.splitlines()[-1]:
                        continue
                    raise
                if str(item.get("jobid", "")).isdigit():
                    records[str(item["jobid"])] = item
        intent = read_json(self.repo / "logs/submission_intent.json", {})
        if intent.get("status") == "accepted" and str(intent.get("jobid", "")).isdigit():
            records[str(intent["jobid"])] = intent
        self.saved["accepted_jobs"] = records
        ids = set(records)
        for ledger in (self.repo / "logs").glob("*_jobids.txt"):
            for line in ledger.read_text().splitlines():
                if line.strip().isdigit():
                    ids.add(line.strip())
        return records, ids, intent

    def uncertain_intent(self, intent, queue):
        if intent.get("status") not in {"prepared", "uncertain"}:
            return None
        n = intent.get("model")
        cells = set(intent.get("cells", []))
        # A recovered receipt remains authoritative after the live array leaves
        # squeue. Keep matching the unique original intent, not a later manual run.
        for record in self.saved["accepted_jobs"].values():
            if (record.get("model") == n and set(record.get("cells", [])) == cells
                    and record.get("submitted_at") == intent.get("submitted_at")
                    and str(record.get("jobid", "")).isdigit()):
                return None
        # A matching name and cell set in squeue may be an older array, so it
        # cannot establish whether this particular submission was accepted.
        key = "intent:" + hashlib.sha256(json.dumps(intent, sort_keys=True).encode()).hexdigest()
        return "fatal" if self.elapsed_unknown(key) >= self.args.accounting_grace else "waiting"

    def accounting(self, ids):
        if not ids:
            return []
        result = command(["sacct", "-X", "--array", "-n", "-P", "-j", ",".join(sorted(ids, key=int)), "--format=JobID%64,JobName%64,State%64,ExitCode,Submit,End"])
        if result.returncode:
            raise RuntimeError(f"sacct failed: {result.stderr.strip()}")
        return parse_accounting(result.stdout)

    def attempt_blocks(self, complete, queue, accounting, records, ids):
        """Block missing failed cells; defer unconfirmed attempts, never retry blind."""
        active_cells = {(r["model"], r["cell"]) for r in queue if r["model"] is not None}
        active_roots = {r["jobid"] for r in queue}
        found_roots = {r["jobid"] for r in accounting}
        blocked, waiting, latest = {}, set(), {}
        for row in accounting:
            key = row["model"], row["cell"]
            if key not in latest or newer_attempt(row, latest[key]):
                latest[key] = row
        for job, record in records.items():
            n = record.get("model")
            if n not in range(8):
                continue
            for cell in record.get("cells", []):
                key = n, cell
                candidate = {"model": n, "cell": cell, "jobid": job, "state": "UNKNOWN", "submitted_at": record.get("submitted_at")}
                if key not in latest or (job != latest[key]["jobid"] and newer_attempt(candidate, latest[key])):
                    latest[key] = candidate
        for key, attempt in latest.items():
            n, cell = key
            if key in complete or key in active_cells:
                continue
            state = attempt["state"]
            message = f"cell {cell}, job {attempt['jobid']}_{cell}: {state}, no valid CSV"
            if state not in NONTERMINAL and state not in {"UNKNOWN", "COMPLETED"}:
                blocked.setdefault(str(n), []).append(message)
            elif self.elapsed_unknown(f"cell:{n}:{cell}:{attempt['jobid']}") >= self.args.accounting_grace:
                blocked.setdefault(str(n), []).append(message + " after accounting grace")
            else:
                waiting.add(n)
        unknown_ids = ids - found_roots - active_roots
        for job in unknown_ids:
            record = records.get(job)
            if record and all((record.get("model"), c) in complete for c in record.get("cells", [])):
                continue
            # Known selected cells were handled above. Legacy unknown IDs cannot
            # safely be mapped to missing cells until accounting catches up.
            if record and record.get("cells"):
                continue
            if self.elapsed_unknown("legacy-job:" + job) >= self.args.accounting_grace:
                raise ValueError(f"No accounting information for recorded job {job}; needs review")
            waiting.update(range(8))
        return blocked, waiting

    def submit(self, n, size):
        receipt = self.folder / f"helper_receipt_{n}_{time.time_ns()}.json"
        env = os.environ.copy()
        env.pop("LINES_SWEEP_SUBMIT_LOCKED", None)
        env.update(SWEEP_MODELS=str(n), SWEEP_BATCH_SIZE=str(size), SWEEP_RECEIPT_PATH=str(receipt), SWEEP_PARTITION="mit_normal", SWEEP_TIME="02:00:00", SWEEP_CONCURRENCY="12", SWEEP_RUNS_PER_MAP=str(self.args.runs_per_map), SWEEP_LAUNCHER=str(self.helper.parent/'run_heuristic_sweep_20261024.sbatch'))
        result = helper_command(["bash", str(self.helper), "auto"], env=env)
        if result.stdout.strip():
            self.log(result.stdout.strip())
        payload = read_json(receipt, None)
        if payload:
            job = str(payload.get("jobid", ""))
            if not job.isdigit() or payload.get("model") != n or not payload.get("cells"):
                raise ValueError(f"Invalid accepted-submission receipt: {receipt}")
            self.saved["accepted_jobs"][job] = payload
            atomic_json(self.folder / "persistent.json", self.saved)
        if result.returncode:
            if any(marker in result.stderr for marker in ("QOSMaxSubmit", "AssocMaxSubmitJobLimit", "MaxSubmitJob")):
                self.saved["batch_size"] = max(1, int(self.saved["batch_size"]) // 2)
                self.log(f"Submission quota full; next-cycle batch size {self.saved['batch_size']}")
                return "quota", payload
            if result.returncode == 75 and "lock busy" in result.stderr.lower():
                self.log("Submission helper busy; deferred to next cycle")
                return "busy", payload
            raise ValueError(f"Submission helper failed; review before retrying: {result.stderr.strip()}")
        return "accepted" if payload else "skipped", payload

    def cycle(self):
        if self.stopping():
            self.publish("STOPPED")
            return True
        self.check_source()
        maps = canonical_maps(self.repo)
        complete, invalid, counts = scan_results(self.repo, maps, self.args.runs_per_map)
        self.status["modelcounts"] = counts
        total_expected = 8 * 28 * self.args.runs_per_map
        first5_complete = sum(counts[model_name(n)]['first5_complete'] for n in range(8))
        extension_released = first5_complete == 1120
        self.status.update(target_runs_per_map=self.args.runs_per_map, total_expected=total_expected,
            first5_complete=first5_complete, first5_expected=1120, extension_released=extension_released)
        if len(complete) == total_expected:
            self.publish("DONE", blocked_models={}, waiting_models=[])
            self.log(f"All {total_expected} valid result CSVs exist; feeder complete")
            return True
        queue = self.queue()
        self.status["outstanding"] = len(queue)
        records, ids, intent = self.submission_records()
        uncertainty = self.uncertain_intent(intent, queue)
        if uncertainty:
            if uncertainty == "fatal":
                raise ValueError("Prepared/uncertain submission could not be reconciled; inspect logs/submission_intent.json")
            self.publish("WAITING_ACCOUNTING", message="Submission acceptance is uncertain; no new submissions")
            return False
        ids.update(r["jobid"] for r in queue if r["model"] is not None and r["jobid"].isdigit())
        try:
            accounting = self.accounting(ids)
        except (RuntimeError, ValueError) as exc:
            if self.elapsed_unknown("accounting-error") >= self.args.accounting_grace:
                raise ValueError(str(exc))
            self.publish("WAITING_ACCOUNTING", message=str(exc))
            return False
        self.saved["unknown_since"].pop("accounting-error", None)
        blocked, waiting = self.attempt_blocks(complete, queue, accounting, records, ids)
        active_models = {r["model"] for r in queue if r["model"] is not None}
        active_cells = {(r["model"], r["cell"]) for r in queue}
        for (n, cell), message in invalid.items():
            if (n, cell) not in active_cells:
                blocked.setdefault(str(n), []).append("Invalid CSV: " + message)
            else:
                waiting.add(n)
        stage_expected = 28 * self.args.runs_per_map if extension_released else 140
        stage_count = {n: counts[model_name(n)]['complete' if extension_released else 'first5_complete'] for n in range(8)}
        remaining = {n for n in range(8) if stage_count[n] < stage_expected}
        self.status.update(blocked_models=blocked, waiting_models=sorted(waiting), active_models=sorted(active_models))
        if remaining and all(str(n) in blocked for n in remaining) and not (remaining & active_models):
            self.publish("NEEDS_ATTENTION", message="Only infrastructure-failed or invalid-result models remain")
            return True
        eligible = [n for n in range(8) if n in remaining and str(n) not in blocked and n not in waiting and n not in active_models]
        if len(queue) >= self.args.max_outstanding or not eligible:
            self.publish("WAITING", message="Waiting for queue room or existing attempts")
            return False
        cursor = int(self.saved["cursor"]) % 8
        # Finish five everywhere, then favor models with fewer completed cells.
        # Rotation resolves ties; Slurm still decides actual execution priority.
        order = sorted(eligible, key=lambda n: (stage_count[n], (n - cursor) % 8))
        provisional = {}
        for n in order:
            if self.stopping():
                self.publish("STOPPED")
                return True
            room = self.args.max_outstanding - len(queue) - sum(len(v["cells"]) for k, v in provisional.items() if k not in {r["jobid"] for r in queue})
            if room <= 0:
                break
            size = min(self.args.batch_size, int(self.saved["batch_size"]), room)
            self.publish("SUBMITTING", next_model=model_name(n), next_batch_size=size)
            outcome, payload = self.submit(n, size)
            self.saved["cursor"] = (n + 1) % 8
            if payload:
                provisional[str(payload["jobid"])] = payload
                self.saved["batch_size"] = min(self.args.batch_size, max(1, int(self.saved["batch_size"])) * 2)
            self.publish("RUNNING")
            if outcome in {"quota", "busy"}:
                break
            if payload:
                queue = self.queue()
                self.status["outstanding"] = len(queue)
        self.publish("WAITING", message="Cycle complete; waiting before the next check")
        return False

    def run(self):
        lock = (self.folder / "daemon.lock").open("a+")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("A feeder already holds this experiment's daemon lock.", file=sys.stderr)
            return 3
        if self.args.clear_stop:
            self.stop_path.unlink(missing_ok=True)
        def interrupted(signum, frame):
            self.interrupted = True
        signal.signal(signal.SIGTERM, interrupted)
        signal.signal(signal.SIGINT, interrupted)
        self.log(f"Feeder starting on {socket.gethostname()}, PID {os.getpid()}")
        self.publish("STARTING")
        try:
            while True:
                done = self.cycle()
                if done or self.args.once:
                    return 2 if self.status.get("phase") == "NEEDS_ATTENTION" else 0
                deadline = time.monotonic() + self.args.interval
                while time.monotonic() < deadline and not self.stopping():
                    time.sleep(min(5, max(0, deadline - time.monotonic())))
        except Exception as exc:
            self.log(f"NEEDS ATTENTION: {exc}")
            self.publish("NEEDS_ATTENTION", message=str(exc))
            return 2
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
            lock.close()


def argument_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("run", "start", "status", "stop"):
        sub = commands.add_parser(action)
        sub.add_argument("--repo", default=str(Path.home() / "line-cutting-heuristic-sweep"))
        sub.add_argument("--helper", default=str(Path.home() / "submit_heuristic_sweep_20261023.sh"))
        sub.add_argument("--username", default=getpass.getuser())
        sub.add_argument("--interval", type=int, default=300)
        sub.add_argument("--batch-size", type=int, default=25)
        sub.add_argument("--max-outstanding", type=int, default=400)
        sub.add_argument("--accounting-grace", type=int, default=600)
        sub.add_argument("--runs-per-map", type=int, choices=(5, 10), default=5)
        sub.add_argument("--once", action="store_true", help=argparse.SUPPRESS)
        sub.add_argument("--clear-stop", action="store_true", help=argparse.SUPPRESS)
    return parser


def main(argv=None):
    if sys.version_info < (3, 8):
        print("This feeder requires Python3.8 or newer; use a newer cluster Python before starting it.", file=sys.stderr)
        return 2
    args = argument_parser().parse_args(argv)
    if args.interval < 60 or not 1 <= args.batch_size <= 140 or args.max_outstanding < 1 or args.accounting_grace < 0:
        raise SystemExit("Require interval >=60s, batch size 1..140, positive outstanding cap, and nonnegative accounting grace")
    try:
        feeder = Feeder(args)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if args.action == "run":
        return feeder.run()
    if args.action == "stop":
        feeder.stop_path.touch()
        print("Stop requested through the shared STOP file; existing Slurm jobs continue.")
        return 0
    if args.action == "status":
        state = read_json(feeder.folder / "state.json", {"phase": "NOT_STARTED"})
        state["stop_requested"] = feeder.stop_path.exists()
        print(json.dumps(state, indent=2, sort_keys=True))
        return 0
    # Probe the same shared lock; the child must acquire it again after detaching.
    with (feeder.folder / "daemon.lock").open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Feeder already running; use the status command.")
            return 0
        fcntl.flock(lock, fcntl.LOCK_UN)
    child = [sys.executable, "-u", str(Path(__file__).resolve()), "run", "--repo", str(feeder.repo), "--helper", str(feeder.helper), "--username", args.username, "--interval", str(args.interval), "--batch-size", str(args.batch_size), "--max-outstanding", str(args.max_outstanding), "--accounting-grace", str(args.accounting_grace), "--runs-per-map", str(args.runs_per_map), "--clear-stop"]
    with (feeder.folder / "feeder.log").open("a") as log:
        process = subprocess.Popen(child, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True, close_fds=True)
    # A short acknowledgement catches immediate source/configuration failures.
    # Slow scheduler queries may still be running when the command returns.
    state = {}
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        state = read_json(feeder.folder / "state.json", {})
        code = process.poll()
        if code is not None:
            print(f"Feeder exited with status {code}; phase {state.get('phase', 'UNKNOWN')}.")
            print(f"Log: {feeder.folder / 'feeder.log'}")
            return code
        if state.get("pid") == process.pid and state.get("phase") not in {"STARTING", "SUBMITTING"}:
            break
        time.sleep(.1)
    if process.poll() is not None:
        print(f"Feeder exited with status {process.returncode}; inspect {feeder.folder / 'feeder.log'}.")
        return process.returncode
    if state.get("pid") != process.pid:
        print(f"Feeder process {process.pid} has not acknowledged startup; inspect {feeder.folder / 'feeder.log'}.")
        return 2
    print(f"Started detached feeder PID {process.pid} on {socket.gethostname()}; phase {state.get('phase', 'STARTING')}.")
    print(f"Log: {feeder.folder / 'feeder.log'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
