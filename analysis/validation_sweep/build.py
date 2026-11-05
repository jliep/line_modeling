#!/usr/bin/env python3
"""Build isolated, reproducible analysis tables without modifying simulations.

Only the Python standard library is required. Output directories are immutable
snapshots. A partially downloaded sweep produces coverage reports and draft
scores, but no fit-ready corrected model until every expected cell is valid.
"""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import re
import statistics
import sys


HERE = Path(__file__).resolve().parent
AGENTS = ["agent_{}".format(i) for i in range(1, 9)]
POLICIES = ("complete_case", "horizon_capped")
SOURCE = "2622435"
INITIAL_RUNS_PER_MAP = 5
SUPPORTED_RUN_COUNTS = (5, 10)


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def csv_rows(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path, fields, rows):
    with Path(path).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def integer(value):
    result = int(value)
    if str(value).strip() not in (str(result), str(result) + ".0"):
        raise ValueError("Invalid integer: {}".format(value))
    return result


def canonical_seed(map_index, run):
    return 1234 + 10000 * (map_index + 1) + run


def load_config(path):
    config = json.loads(Path(path).read_text())
    if (config.get("schema_version") != 1 or config.get("source_commit") != SOURCE
            or type(config.get("new_runs_per_map")) is not int
            or config.get("new_runs_per_map") not in SUPPORTED_RUN_COUNTS):
        raise ValueError("Unexpected sweep configuration: expected source 2622435 and 5 or 10 runs per map")
    return config


def canonical_cell(map_index, run, n_maps=28):
    """Preserve original five-run IDs and append each five-run extension."""
    block, local_run = divmod(run - 1, INITIAL_RUNS_PER_MAP)
    return block * n_maps * INITIAL_RUNS_PER_MAP + map_index * INITIAL_RUNS_PER_MAP + local_run


def default_locations(repo, config):
    suffix = "_n10" if config["new_runs_per_map"] == 10 else ""
    download = Path(repo) / ("data/validation_sweep_2622435" + suffix)
    results = Path(repo) / ("analysis/results/validation_2622435" + suffix)
    return download / "simulations", results


def positive_number(value, label):
    value = float(value)
    if not math.isfinite(value) or value <= 0:
        raise ValueError("{} must be finite and positive".format(label))
    return value


def load_maps(repo):
    text = (repo / "src/main.jl").read_text()
    block = re.search(r"const CANONICAL_MAP_FILES = \[(.*?)\n\]", text, re.S)
    if not block:
        raise ValueError("Cannot locate canonical map list")
    maps = [Path(p).stem for p in re.findall(r'"([^"\n]+\.pddl)"', block.group(1))]
    if len(maps) != 28 or len(set(maps)) != 28:
        raise ValueError("Expected 28 distinct canonical maps")
    return maps


def load_baselines(path, maps):
    result = {}
    for row in csv_rows(path):
        if row["condition"] != "line":
            continue
        name = row["map"]
        if name not in maps:
            continue
        if name in result:
            raise ValueError("Duplicate line baseline: {}".format(name))
        result[name] = [positive_number(row[k], k) for k in AGENTS]
    if set(result) != set(maps):
        raise ValueError("Line baselines do not cover exactly the canonical maps")
    return result


def load_lookup(path, maps):
    rows = csv_rows(path)
    if len(rows) != 39 or len({r["preferred_label"] for r in rows}) != 39:
        raise ValueError("Expected 39 unique stimulus labels")
    if {r["map"] for r in rows} != set(maps):
        raise ValueError("Stimulus lookup does not cover the 28 canonical maps")
    return rows


def validate_row(row, map_name, run, new_level=None, map_index=None):
    if row.get("map") != map_name or integer(row["run"]) != run:
        raise ValueError("Map/run metadata mismatch")
    values = [integer(row[k]) for k in AGENTS]
    if any(v != -1 and v <= 0 for v in values):
        raise ValueError("Deposit rounds must be positive or -1")
    horizon = integer(row["time_max"])
    if horizon <= 0 or any(v > horizon for v in values):
        raise ValueError("Deposit round outside recorded horizon")
    if integer(row["n_agents"]) != 8:
        raise ValueError("Expected 8 agents")
    elapsed = positive_number(row["run_elapsed_seconds"], "run_elapsed_seconds")
    seed = integer(row["seed"])
    if new_level is not None:
        expected = {
            "level": str(max(new_level - 1, 0)),
            "depth": "0" if new_level == 0 else "1",
            "stuck_patience": "3", "tiebreak": "first",
        }
        if any(row.get(k) != v for k, v in expected.items()):
            raise ValueError("Frozen model settings differ")
        if (seed != canonical_seed(map_index, run) or horizon != 1000
                or float(row["temperature"]) != 0.0001
                or row["zap"].lower() != "false"
                or row["fallback_penalty"].lower() != "inf"
                or row["eval_stepcost"].lower() != "false"
                or row["order"].replace(" ", "") != "[1,2,3,4,5,6,7,8]"):
            raise ValueError("Frozen seeds/environment settings differ")
    return values, horizon, elapsed, seed


def welfare(values, line):
    """Same aggregate-welfare definition as analysis/build_utils.py."""
    return (sum(line) - sum(values)) / max(line)


def standard_error(values):
    return statistics.stdev(values) / math.sqrt(len(values)) if len(values) > 1 else None


def run_record(model, family, row, values, horizon, elapsed, seed, line, path):
    unfinished = sum(v == -1 for v in values)
    record = {
        "model": model, "family": family, "map": row["map"],
        "run": integer(row["run"]), "seed": seed,
        "n_agents_finished": 8 - unfinished, "n_agents_unfinished": unfinished,
        "all_finished": unfinished == 0, "agent_completion_fraction": (8 - unfinished) / 8,
        "time_max": horizon, "run_elapsed_seconds": elapsed,
        "score_complete_case": welfare(values, line) if not unfinished else None,
        "score_horizon_capped": welfare([horizon if v == -1 else v for v in values], line),
        "source_path": str(path),
    }
    record.update(dict(zip(AGENTS, values)))
    return record


def summarize(model, family, map_name, records, expected):
    n = len(records)
    incomplete = sum(not r["all_finished"] for r in records)
    base = {
        "model": model, "family": family, "map": map_name,
        "n_runs_observed": n, "n_runs_expected": expected,
        "n_runs_missing_or_invalid": expected - n,
        "n_all_finished_runs": n - incomplete, "n_unfinished_runs": incomplete,
        "n_agents_unfinished": sum(r["n_agents_unfinished"] for r in records),
        "agent_completion_fraction": sum(r["n_agents_finished"] for r in records) / (8 * n) if n else None,
        "coverage_complete": n == expected,
        "mean_runtime_seconds": statistics.mean(r["run_elapsed_seconds"] for r in records) if n else None,
    }
    scores = []
    for policy in POLICIES:
        values = [r["score_" + policy] for r in records if r["score_" + policy] is not None]
        scores.append(dict(base, policy=policy, n_runs_scored=len(values),
                           score=statistics.mean(values) if values else None,
                           score_se=standard_error(values)))
    return base, scores


def build(repo, new_sim_root, output, config_path=None, source_receipt=None, run_comparisons=True):
    repo, new_sim_root, output = Path(repo).resolve(), Path(new_sim_root).resolve(), Path(output).resolve()
    config_path = Path(config_path or HERE / "datasets_20261023.json").resolve()
    config = load_config(config_path)
    new_runs = config["new_runs_per_map"]
    if output.exists() and any(output.iterdir()):
        raise ValueError("Output exists and is nonempty; use a fresh snapshot directory")
    # Never allow output to collide with reference data, even if a folder is empty.
    if output == new_sim_root or new_sim_root in output.parents:
        raise ValueError("Output must be separate from the downloaded sweep data")
    for protected in [repo / "data", repo / "src", repo / "analysis/logan_pipeline"]:
        if output == protected or protected in output.parents:
            raise ValueError("Output must not overwrite data, simulation sources or old analysis")
    maps = load_maps(repo)
    baseline_path = repo / "data/scenarios/completion_times.csv"
    lookup_path = repo / "data/scenarios/scenario_lookup.csv"
    line = load_baselines(baseline_path, maps)
    lookup = load_lookup(lookup_path, maps)
    output.mkdir(parents=True, exist_ok=True)
    input_files = {str(p): sha256(p) for p in (config_path, baseline_path, lookup_path, repo / "src/main.jl")}
    human_path = repo / "data/experimental/joe_univ_agg.csv"
    if human_path.is_file():
        input_files[str(human_path)] = sha256(human_path)
    issues, cells, runs = [], [], []
    models = []
    group = {}

    def remember(path):
        input_files[str(path)] = sha256(path)

    for level in range(8):
        name = "L0" if level == 0 else "L{}h".format(level)
        model = "new_" + name
        models.append((model, "new", new_runs))
        for mi, m in enumerate(maps):
            records = []
            for run in range(1, new_runs + 1):
                p = new_sim_root / config["new_tag_template"].format(name=name) / (m + "_run{}".format(run - 1)) / "raw" / (m + ".csv")
                cell = dict(model=model, map=m, run=run, canonical_cell=canonical_cell(mi, run, len(maps)),
                            status="missing_csv", source_path=str(p), error="")
                if p.is_file():
                    try:
                        data = p.read_bytes()
                        input_files[str(p)] = hashlib.sha256(data).hexdigest()
                        content = data.decode("utf-8-sig")
                        rows = list(csv.DictReader(io.StringIO(content)))
                        if not rows and content.count("\n") < 2:
                            cell["status"] = "incomplete_csv"
                        elif len(rows) != 1:
                            raise ValueError("Expected exactly one result row")
                        else:
                            values, horizon, elapsed, seed = validate_row(rows[0], m, run, level, mi)
                            record = run_record(model, "new", rows[0], values, horizon, elapsed, seed, line[m], p)
                            records.append(record)
                            runs.append(record)
                            cell["status"] = "valid_finished" if record["all_finished"] else "valid_unfinished"
                    except (ValueError, TypeError, AttributeError, KeyError, OSError, csv.Error) as exc:
                        cell.update(status="invalid_csv", error=str(exc))
                        issues.append(dict(model=model, map=m, path=str(p), error=str(exc)))
                cells.append(cell)
            group[model, m] = records

    for item in config["historical"]:
        model, expected = item["model"], integer(item["expected_runs"])
        models.append((model, "historical", expected))
        if item.get("matched_model"):
            models.append((item["matched_model"], "historical", 5))
        for mi, m in enumerate(maps):
            p = repo / item["path"] / (m + ".csv")
            records, seen = [], set()
            if p.is_file():
                try:
                    remember(p)
                    for row in csv_rows(p):
                        run = integer(row["run"])
                        if run not in range(1, expected + 1) or run in seen:
                            raise ValueError("Duplicate or out-of-range historical run")
                        seen.add(run)
                        values, horizon, elapsed, seed = validate_row(row, m, run)
                        if "level" in item:
                            if integer(row["level"]) != item["level"] or integer(row["depth"]) != item["depth"]:
                                raise ValueError("Historical model label/settings differ")
                            if row["zap"].lower() != "false" or float(row["temperature"]) != .0001 or row["order"].replace(" ", "") != "[1,2,3,4,5,6,7,8]":
                                raise ValueError("Historical ghost configuration differs")
                        record = run_record(model, "historical", row, values, horizon, elapsed, seed, line[m], p)
                        records.append(record)
                    runs.extend(records)
                except (ValueError, TypeError, AttributeError, KeyError, OSError, csv.Error) as exc:
                    records = []
                    issues.append(dict(model=model, map=m, path=str(p), error=str(exc)))
            else:
                issues.append(dict(model=model, map=m, path=str(p), error="Historical reference file missing"))
            group[model, m] = records
            if item.get("matched_model"):
                matched = []
                for record in records:
                    if record["run"] <= 5:
                        if record["seed"] != canonical_seed(mi, record["run"]):
                            issues.append(dict(model=item["matched_model"], map=m, path=str(p), error="First-five historical seeds are not canonical; matched panel suppressed"))
                            matched = []
                            break
                        matched.append(dict(record, model=item["matched_model"]))
                group[item["matched_model"], m] = matched

    coverage, map_scores = [], []
    for model, family, expected in models:
        for m in maps:
            cov, score_rows = summarize(model, family, m, group.get((model, m), []), expected)
            coverage.append(cov)
            map_scores.extend(score_rows)

    # Published Joe scores are a fixed reference, separate from full-information simulations.
    ref = config["joe_reference"]
    refpath = repo / ref["path"]
    remember(refpath)
    lookup_by_stim = {r["preferred_label"]: r for r in lookup}
    values_by_map, seen_stim = {}, set()
    for row in csv_rows(refpath):
        stim = row["stimulus"]
        if stim in seen_stim or stim not in lookup_by_stim:
            raise ValueError("Invalid or duplicate published-score stimulus")
        seen_stim.add(stim)
        m = lookup_by_stim[stim]["map"]
        if row["map"] != m:
            raise ValueError("Published-score map/lookup mismatch")
        value = float(row[ref["column"]])
        if not math.isfinite(value):
            raise ValueError("Nonfinite published reference score")
        if m in values_by_map and not math.isclose(values_by_map[m], value, rel_tol=0, abs_tol=1e-10):
            raise ValueError("Published scores vary within map; cannot silently collapse")
        values_by_map[m] = value
    if seen_stim != set(lookup_by_stim):
        raise ValueError("Published reference does not cover all stimuli")
    for policy in POLICIES:
        for m in maps:
            map_scores.append(dict(model=ref["model"], family="reference", policy=policy, map=m,
                                   score=values_by_map[m], score_se=None, coverage_complete=True,
                                   n_runs_observed=None, n_runs_expected=None, n_runs_scored=None,
                                   n_unfinished_runs=None, n_agents_unfinished=None))

    run_fields = ["model", "family", "map", "run", "seed", "all_finished", "n_agents_finished", "n_agents_unfinished", "agent_completion_fraction", "time_max", "run_elapsed_seconds", "score_complete_case", "score_horizon_capped"] + AGENTS + ["source_path"]
    coverage_fields = ["model", "family", "map", "n_runs_observed", "n_runs_expected", "n_runs_missing_or_invalid", "n_all_finished_runs", "n_unfinished_runs", "n_agents_unfinished", "agent_completion_fraction", "coverage_complete", "mean_runtime_seconds"]
    write_csv(output / "run_outcomes.csv", run_fields, runs)
    write_csv(output / "cell_status.csv", ["model", "map", "run", "canonical_cell", "status", "source_path", "error"], cells)
    write_csv(output / "completion_by_map.csv", coverage_fields, coverage)
    totals = []
    for model, family, expected in models:
        rows = [r for r in coverage if r["model"] == model]
        observed = sum(r["n_runs_observed"] for r in rows)
        totals.append(dict(model=model, family=family, n_runs_expected=28 * expected,
                           n_runs_observed=observed, n_runs_missing_or_invalid=28 * expected - observed,
                           n_all_finished_runs=sum(r["n_all_finished_runs"] for r in rows),
                           n_unfinished_runs=sum(r["n_unfinished_runs"] for r in rows),
                           n_agents_unfinished=sum(r["n_agents_unfinished"] for r in rows),
                           agent_completion_fraction=sum(r["n_runs_observed"] * (r["agent_completion_fraction"] or 0) for r in rows) / observed if observed else None,
                           coverage_complete=observed == 28 * expected))
    write_csv(output / "completion_by_model.csv", list(totals[0]), totals)
    score_fields = ["model", "family", "policy", "map", "score", "score_se", "n_runs_scored"] + [f for f in coverage_fields if f not in ("model", "family", "map")]
    write_csv(output / "map_scores.csv", score_fields, map_scores)
    write_csv(output / "issues.csv", ["model", "map", "path", "error"], issues)
    write_csv(output / "stimulus_lookup.csv", list(lookup[0]), lookup)

    receipt_path = Path(source_receipt).resolve() if source_receipt else new_sim_root.parent / "source_commit.txt"
    source_verified = False
    source_value = None
    if receipt_path.is_file():
        remember(receipt_path)
        source_value = receipt_path.read_text().strip()
        source_verified = bool(re.fullmatch(r"[0-9a-f]{7,40}", source_value) and source_value.startswith(SOURCE))
    readiness = dict(schema_version=1, source_commit=SOURCE, source_verified=source_verified, tables={})
    score_index = {(r["model"], r["policy"], r["map"]): r for r in map_scores}
    model_ids = [x[0] for x in models] + [ref["model"]]
    wide_names = {m: "joe" if m == ref["model"] else m for m in model_ids}
    model_provenance = {}
    for level in range(8):
        name = "L0" if level == 0 else "L{}h".format(level)
        model_provenance["new_" + name] = dict(family="new", source_commit=SOURCE,
                                                dataset_tag=config["new_tag_template"].format(name=name), runs_per_map=new_runs)
    for item in config["historical"]:
        for key in (item["model"], item.get("matched_model")):
            if key:
                model_provenance[key] = dict(family="historical", source_commit=None, dataset_path=item["path"],
                                             runs_per_map=5 if key == item.get("matched_model") else item["expected_runs"], note=item.get("note", ""))
    model_provenance["joe"] = dict(family="reference", source_commit=None, dataset_path=ref["path"],
                                     score_column=ref["column"], note=ref["note"])
    for policy in POLICIES:
        wide = []
        for row in lookup:
            item = dict(stimulus=row["preferred_label"], map=row["map"], condition=row["condition"], in_d_optimal=row["in_d_optimal"])
            item.update({wide_names[m]: score_index[m, policy, row["map"]]["score"] for m in model_ids})
            wide.append(item)
        name = "model_scores_{}.csv".format(policy)
        write_csv(output / name, ["stimulus", "map", "condition", "in_d_optimal"] + list(wide_names.values()), wide)
        ready = []
        for model in model_ids:
            eligible = all(score_index[model, policy, m]["coverage_complete"] and score_index[model, policy, m]["score"] is not None for m in maps)
            if model.startswith("new_") and not source_verified:
                eligible = False
            if eligible:
                ready.append(wide_names[model])
        readiness["tables"][name] = dict(ready_models=ready, policy=policy, sha256=sha256(output / name), model_provenance=model_provenance)
    (output / "fit_readiness.json").write_text(json.dumps(readiness, indent=2) + "\n")
    manifest = dict(schema_version=1, built_at_utc=datetime.now(timezone.utc).isoformat(), source_commit=SOURCE,
                    source_receipt=dict(path=str(receipt_path), value=source_value, verified=source_verified),
                    repo=str(repo), new_sim_root=str(new_sim_root), config=config,
                    input_sha256=input_files, script_sha256={p.name: sha256(p) for p in HERE.glob("*.py")},
                    new_completed_cells=sum(c["status"].startswith("valid_") for c in cells),
                    new_expected_cells=8 * len(maps) * new_runs,
                    new_runs_per_map=new_runs,
                    canonical_cell_layout="five-run blocks; block*140 + map_index*5 + local_run_index",
                    warnings=["complete_case conditions on all agents finishing; report failures alongside it",
                              "horizon_capped assigns unfinished agents their recorded horizon; it is a sensitivity, not their true completion time",
                              "Missing/invalid CSVs are not unfinished model outcomes",
                              "Historical first-five panels match seeds, not future RNG draw histories",
                              "Joe2023 fixed scores are distinct from legacy full-information simulations",
                              "Old and new outputs are compared descriptively; no corrected rollout data is included"])
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    if run_comparisons:
        # Optional plotting dependencies are deliberately confined to compare.py.
        sys.path.insert(0, str(HERE))
        import compare
        compare.run(output, lookup_path, human_path if human_path.is_file() else None)
    print("Snapshot: {}".format(output))
    print("Valid corrected cells: {}/{}; invalid inputs: {}".format(
        manifest["new_completed_cells"], manifest["new_expected_cells"], len(issues)))
    print("Source receipt verified: {}".format(source_verified))
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=HERE.parents[1])
    parser.add_argument("--new-sim-root", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--config", type=Path, default=HERE / "datasets_20261023.json")
    parser.add_argument("--source-receipt", type=Path)
    parser.add_argument("--no-comparisons", action="store_true")
    args = parser.parse_args(argv)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    config = load_config(args.config)
    default_root, default_results = default_locations(args.repo, config)
    root = args.new_sim_root or default_root
    out = args.out or default_results / stamp
    build(args.repo, root, out, args.config, args.source_receipt, not args.no_comparisons)


if __name__ == "__main__":
    main()
