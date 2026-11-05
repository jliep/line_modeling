#!/usr/bin/env python3
"""Descriptive comparisons of corrected, historical and reference model scores.

Uses only the standard library. Unique-map correlations give every simulated
map one vote. Stimulus-weighted correlations repeat map scores according to
the experimental lookup and must not be read as independent map replications.
No significance tests are computed. Complete coverage is required by default.
"""
import argparse
import csv
import itertools
import json
import math
from pathlib import Path
import statistics


def read_csv(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path, rows, fields):
    with Path(path).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def number(value):
    if value is None or str(value).strip() == "":
        return None
    try:
        result = float(value)
    except (ValueError, TypeError):
        raise ValueError("Expected a number, got {!r}".format(value))
    return result if math.isfinite(result) else None


def truth(value):
    return str(value).strip().lower() in {"true", "1", "yes"}


def ranks(values):
    """Average ranks for ties; zero-based ranks preserve Spearman correlation."""
    output = [0.0] * len(values)
    order = sorted(range(len(values)), key=lambda index: values[index])
    start = 0
    while start < len(order):
        end = start + 1
        while end < len(order) and values[order[end]] == values[order[start]]:
            end += 1
        for index in order[start:end]:
            output[index] = (start + end - 1) / 2
        start = end
    return output


def pearson(x, y):
    if len(x) != len(y):
        raise ValueError("Vectors differ in length")
    if len(x) < 3:
        return None, "insufficient_n"
    mean_x, mean_y = statistics.mean(x), statistics.mean(y)
    dx, dy = [v - mean_x for v in x], [v - mean_y for v in y]
    xx, yy = math.fsum(v * v for v in dx), math.fsum(v * v for v in dy)
    if xx == 0 or yy == 0:
        return None, "constant_score"
    value = math.fsum(a * b for a, b in zip(dx, dy)) / math.sqrt(xx * yy)
    return max(-1.0, min(1.0, value)), "ok"


def correlations(x, y):
    r, status = pearson(x, y)
    rho, _ = pearson(ranks(x), ranks(y)) if status == "ok" else (None, status)
    return {"pearson_r": r, "spearman_rho": rho, "status": status}


def load_scores(path, allow_partial=False):
    rows = read_csv(path)
    scores, raw = {}, {}
    models, policies = set(), set()
    for row in rows:
        model, policy, map_name = row["model"], row["policy"], row["map"]
        key = policy, model, map_name
        if key in raw:
            raise ValueError("Duplicate model/policy/map score: {}".format(key))
        raw[key] = row
        models.add(model)
        policies.add(policy)
        value = number(row.get("score"))
        if value is not None and (allow_partial or truth(row.get("coverage_complete"))):
            scores.setdefault(policy, {}).setdefault(model, {})[map_name] = value
    return scores, raw, sorted(models), sorted(policies)


def load_lookup(path):
    rows = read_csv(path)
    labels = [row["preferred_label"] for row in rows]
    if len(labels) != len(set(labels)):
        raise ValueError("Stimulus lookup contains duplicate preferred labels")
    if any(not row.get("map") or not row.get("preferred_label") for row in rows):
        raise ValueError("Stimulus lookup has blank maps or labels")
    return rows


def common_maps(model_scores, models):
    sets = [set(model_scores.get(model, {})) for model in models]
    return set.intersection(*sets) if sets else set()


def observations(maps, lookup, unit):
    if unit == "map":
        return [(name, name) for name in sorted(maps)]
    return [(row["preferred_label"], row["map"]) for row in lookup if row["map"] in maps]


CORRELATION_FIELDS = ["policy", "panel", "unit", "model_a", "model_b", "n_units", "n_maps",
                      "pearson_r", "spearman_rho", "status", "maps", "units", "allow_partial"]


def model_correlations(scores, models, policies, lookup, allow_partial):
    output = []
    for policy in policies:
        data = scores.get(policy, {})
        all_common = common_maps(data, models)
        for left, right in itertools.combinations(models, 2):
            pair_common = set(data.get(left, {})) & set(data.get(right, {}))
            for panel, maps in [("pairwise", pair_common), ("common_all_models", all_common)]:
                for unit in ("map", "stimulus_weighted"):
                    obs = observations(maps, lookup, unit)
                    x = [data[left][map_name] for _, map_name in obs]
                    y = [data[right][map_name] for _, map_name in obs]
                    stats = correlations(x, y) if len(maps) >= 3 else {
                        "pearson_r": None, "spearman_rho": None, "status": "insufficient_maps"}
                    output.append(dict(policy=policy, panel=panel, unit=unit, model_a=left,
                                       model_b=right, n_units=len(obs), n_maps=len(set(m for _, m in obs)),
                                       maps=json.dumps(sorted(set(m for _, m in obs))),
                                       units=json.dumps([label for label, _ in obs]), allow_partial=allow_partial,
                                       **stats))
    return output


def model_differences(scores, raw, models, policies):
    differences, summaries = [], []
    new_models = [model for model in models if model.startswith("new_")]
    references = [model for model in models if model not in new_models]
    for policy in policies:
        data = scores.get(policy, {})
        for model in new_models:
            previous = "new_L0" if model == "new_L1h" else None
            if model.startswith("new_L") and model.endswith("h"):
                depth = int(model[len("new_L"):-1])
                if depth > 1:
                    previous = "new_L{}h".format(depth - 1)
            for reference in references + ([previous] if previous in models else []):
                maps = sorted(set(data.get(model, {})) & set(data.get(reference, {})))
                deltas = []
                for map_name in maps:
                    left, right = data[model][map_name], data[reference][map_name]
                    delta = left - right
                    deltas.append(delta)
                    row = raw[policy, model, map_name]
                    differences.append(dict(policy=policy, model=model, reference=reference, map=map_name,
                                            model_score=left, reference_score=right, delta=delta,
                                            abs_delta=abs(delta), model_score_se=row.get("score_se", ""),
                                            n_runs_observed=row.get("n_runs_observed", ""),
                                            n_unfinished_runs=row.get("n_unfinished_runs", "")))
                summaries.append(dict(policy=policy, model=model, reference=reference, n_maps=len(maps),
                                      mean_delta=statistics.mean(deltas) if deltas else None,
                                      mean_absolute_delta=statistics.mean(map(abs, deltas)) if deltas else None,
                                      rmse=math.sqrt(statistics.mean(v*v for v in deltas)) if deltas else None,
                                      max_absolute_delta=max(map(abs, deltas)) if deltas else None,
                                      maps=json.dumps(maps)))
    return differences, summaries


HUMAN_FIELDS = ["dataset", "policy", "panel", "unit", "model", "n_units", "n_maps", "pearson_r",
                "spearman_rho", "status", "maps", "units", "allow_partial"]


def human_correlations(scores, models, policies, lookup, path, allow_partial):
    humans = read_csv(path)
    by_context = {}
    for row in humans:
        context = row["context"]
        if context in by_context:
            raise ValueError("Duplicate human universalization context: " + context)
        by_context[context] = number(row["mean"])
    stimulus_values = []
    missing = []
    for row in lookup:
        context = row.get("cogsci 23", "")
        value = by_context.get(context)
        if value is None:
            missing.append(context)
        else:
            stimulus_values.append((row["preferred_label"], row["map"], value))
    if missing:
        raise ValueError("Human universalization table lacks lookup contexts: " + ", ".join(missing))
    map_humans = {}
    for _, map_name, value in stimulus_values:
        map_humans.setdefault(map_name, []).append(value)
    map_humans = {name: statistics.mean(values) for name, values in map_humans.items()}
    result = []
    for policy in policies:
        data = scores.get(policy, {})
        all_common = common_maps(data, models) & set(map_humans)
        for model in models:
            pair_common = set(data.get(model, {})) & set(map_humans)
            for panel, maps in [("pairwise", pair_common), ("common_all_models", all_common)]:
                for unit in ("map", "stimulus_weighted"):
                    obs = ([(m, m, map_humans[m]) for m in sorted(maps)] if unit == "map" else
                           [(s, m, value) for s, m, value in stimulus_values if m in maps])
                    stats = correlations([data[model][m] for _, m, _ in obs], [v for _, _, v in obs]) if len(maps) >= 3 else {
                        "pearson_r": None, "spearman_rho": None, "status": "insufficient_maps"}
                    result.append(dict(dataset="Joe_2023_universalization_aggregate", policy=policy,
                                       panel=panel, unit=unit, model=model, n_units=len(obs),
                                       n_maps=len(set(m for _, m, _ in obs)),
                                       maps=json.dumps(sorted(set(m for _, m, _ in obs))),
                                       units=json.dumps([label for label, _, _ in obs]), allow_partial=allow_partial,
                                       **stats))
    return result


def make_plots(folder, corr_rows, human_rows, models):
    """Optional static plots; all numerical output exists without matplotlib."""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return {"status": "not_generated", "reason": "matplotlib unavailable; CSV results are complete"}
    paths = []
    for policy in sorted(set(row["policy"] for row in corr_rows)):
        selected = [r for r in corr_rows if r["policy"] == policy and r["panel"] == "common_all_models"
                    and r["unit"] == "map" and r["status"] == "ok"]
        if not selected:
            continue
        index = {name: i for i, name in enumerate(models)}
        matrix = [[float("nan") for _ in models] for _ in models]
        for i in range(len(models)):
            matrix[i][i] = 1.0
        for row in selected:
            a, b = index[row["model_a"]], index[row["model_b"]]
            matrix[a][b] = matrix[b][a] = row["pearson_r"]
        fig, axis = plt.subplots(figsize=(max(7, .6*len(models)), max(6, .55*len(models))))
        picture = axis.imshow(matrix, vmin=-1, vmax=1, cmap="RdBu_r")
        axis.set_xticks(range(len(models)), models, rotation=70, ha="right")
        axis.set_yticks(range(len(models)), models)
        axis.set_title("Model score Pearson r — {}\n{} common maps".format(policy, selected[0]["n_maps"]))
        fig.colorbar(picture, ax=axis, label="Pearson r")
        fig.tight_layout()
        path = folder / ("model_correlations_" + policy + ".png")
        fig.savefig(path, dpi=180)
        plt.close(fig)
        paths.append(path.name)
    for policy in sorted(set(row["policy"] for row in human_rows)):
        selected = [r for r in human_rows if r["policy"] == policy and r["panel"] == "common_all_models"
                    and r["unit"] == "stimulus_weighted" and r["model"].startswith("new_") and r["status"] == "ok"]
        if not selected:
            continue
        selected.sort(key=lambda r: 0 if r["model"] == "new_L0" else int(r["model"][5:-1]))
        fig, axis = plt.subplots(figsize=(6, 4))
        axis.plot(range(len(selected)), [r["pearson_r"] for r in selected], marker="o")
        axis.set_xticks(range(len(selected)), [r["model"].replace("new_", "") for r in selected])
        axis.set_ylabel("Pearson r with mean human universalization")
        axis.set_xlabel("Corrected heuristic level")
        axis.set_title("{}; {} stimuli / {} maps".format(policy, selected[0]["n_units"], selected[0]["n_maps"]))
        axis.text(0, -.26, "Descriptive aggregate fit; no simulation-uncertainty intervals.", transform=axis.transAxes, fontsize=8)
        fig.tight_layout()
        path = folder / ("heuristic_human_fit_" + policy + ".png")
        fig.savefig(path, dpi=180, bbox_inches="tight")
        plt.close(fig)
        paths.append(path.name)
    return {"status": "generated" if paths else "not_generated", "files": paths,
            "reason": None if paths else "Fewer than three common eligible maps, or constant scores"}


def run(analysis_dir, lookup, human_univ=None, allow_partial=False):
    folder = Path(analysis_dir)
    scores, raw, models, policies = load_scores(folder / "map_scores.csv", allow_partial)
    lookup_rows = load_lookup(lookup)
    corr_rows = model_correlations(scores, models, policies, lookup_rows, allow_partial)
    write_csv(folder / "model_correlations.csv", corr_rows, CORRELATION_FIELDS)
    differences, summaries = model_differences(scores, raw, models, policies)
    write_csv(folder / "map_score_differences.csv", differences,
              ["policy", "model", "reference", "map", "model_score", "reference_score", "delta", "abs_delta",
               "model_score_se", "n_runs_observed", "n_unfinished_runs"])
    write_csv(folder / "score_difference_summary.csv", summaries,
              ["policy", "model", "reference", "n_maps", "mean_delta", "mean_absolute_delta", "rmse", "max_absolute_delta", "maps"])
    human_rows = human_correlations(scores, models, policies, lookup_rows, human_univ, allow_partial) if human_univ else []
    write_csv(folder / "human_universalization_fit.csv", human_rows, HUMAN_FIELDS)
    report = {
        "models": models, "policies": policies, "allow_partial": allow_partial,
        "correlation_rows": len(corr_rows), "human_fit_rows": len(human_rows),
        "primary_model_correlation_unit": "one equally weighted observation per distinct map",
        "secondary_unit": "experimental stimuli; shared-map scores are repeated, not independent replications",
        "panels": {"pairwise": "Available eligible maps per model pair; inspect n and map lists before comparing coefficients",
                   "common_all_models": "Identical eligible maps for every listed model, including references"},
        "failure_policy": "Separate complete_case and horizon_capped results; neither silently replaces the other",
        "human_fit": "Descriptive aggregate correlations, not trial-level moral judgment model comparisons",
        "inference": "No p-values; simulation-run counts alone do not establish stable fitted rankings",
    }
    report["plots"] = make_plots(folder, corr_rows, human_rows, models)
    (folder / "comparison_report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--analysis-dir", type=Path, required=True)
    parser.add_argument("--lookup", type=Path, required=True)
    parser.add_argument("--human-univ", type=Path)
    parser.add_argument("--allow-partial", action="store_true", help="Exploratory only; include observed scores before expected coverage")
    args = parser.parse_args()
    print(json.dumps(run(args.analysis_dir, args.lookup, args.human_univ, args.allow_partial), indent=2))


if __name__ == "__main__":
    main()
