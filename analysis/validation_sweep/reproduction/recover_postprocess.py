#!/usr/bin/env python3
"""Recover diagnostics from a complete saved fit without resampling.

The input fit directory is read only. Outputs go to a new directory; the
original worker/fit failure records are deliberately preserved. This utility
changes neither the likelihood nor the draws and uses a noninteractive plot
backend so detached macOS processes never initialize AppKit.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path

os.environ["MPLBACKEND"] = "Agg"
os.environ.setdefault("MPLCONFIGDIR", "/tmp/lines-analysis-plot-cache")
os.environ.setdefault("XDG_CACHE_HOME", "/tmp/lines-analysis-xdg-cache")


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def write_json(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def recover(fit, output):
    import arviz as az
    import numpy as np
    import xarray as xr
    from line_cutting.models.pipeline import save_population_trace_plot

    output.mkdir(parents=True, exist_ok=False)
    samples = fit / "samples.nc"
    receipt = json.loads((fit / "fit_provenance.json").read_text())
    status = {"phase": "READING_SAVED_POSTERIOR", "input": str(fit.resolve()),
              "started_utc": datetime.now(timezone.utc).isoformat(),
              "resampled": False, "driver_sha256": digest(Path(__file__)),
              "samples_sha256": digest(samples),
              "original_fit_status": json.loads((fit / "fit_status.json").read_text())}
    write_json(output / "recovery_status.json", status)
    tree = xr.open_datatree(samples)
    required = {"/posterior", "/sample_stats", "/log_likelihood"}
    if not required.issubset(tree.groups):
        raise ValueError("Saved NetCDF lacks required complete groups")
    post = tree["posterior"].dataset
    ll = tree["log_likelihood"].dataset["judgment"]
    if tuple(ll.sizes[k] for k in ("chain", "draw")) != (
            receipt["n_chains"], receipt["num_samples"]):
        raise ValueError("NetCDF sample counts differ from provenance")
    mu = post["mu_slopes"].sel(predictor="univ_agg_welfare")
    pooled = mu.mean(dim="country").values.ravel()
    ss = tree["sample_stats"].dataset
    population_rhat = az.rhat(
        tree, var_names=["cutpoints", "sigma_delta", "mu_slopes", "sigma_slopes"])
    population_ess = az.ess(
        tree, var_names=["cutpoints", "sigma_delta", "mu_slopes", "sigma_slopes"])
    summary = {
        "model": receipt["selected_model"], "subset": receipt["subset"],
        "seed": receipt["seed"], "failure_policy": receipt["failure_policy"],
        "scores_sha256": receipt["scores_sha256"],
        "analysis_checkpoint": receipt["analysis_checkpoint"],
        "source_commit": receipt["selected_model_source_commit"],
        "selected_model_provenance": receipt["selected_model_provenance"],
        "n_trials": int(ll.sizes["obs"]), "n_participants": int(post.sizes["individual"]),
        "n_countries": int(post.sizes["country"]),
        "n_stimuli": len(receipt["selected_stimuli"]),
        "divergences": int(ss["diverging"].sum()),
        "max_rhat_population": float(population_rhat.dataset.to_array().max()),
        "min_ess_bulk_population": float(population_ess.dataset.to_array().min()),
        "univ_slope_mean_over_countries": {"mean": float(pooled.mean()),
            "ci95": [float(x) for x in np.percentile(pooled, [2.5, 97.5])]},
        "univ_slope_by_country": {
            str(country): {"mean": float(mu.sel(country=country).mean()),
                "ci95": [float(x) for x in np.percentile(
                    mu.sel(country=country).values.ravel(), [2.5, 97.5])]}
            for country in post.country.values},
        "resampled": False, "recovered_from": str(samples.resolve()),
        "inferential_status": "DIAGNOSTIC_REVIEW_REQUIRED",
    }
    write_json(output / "population_summary.json", summary)
    print(json.dumps({k: v for k, v in summary.items() if k != "univ_slope_by_country"}), flush=True)
    status["phase"] = "PLOTTING"
    write_json(output / "recovery_status.json", status)
    save_population_trace_plot(tree, output / "trace_plots.png")
    status["phase"] = "COMPUTING_LOO"
    write_json(output / "recovery_status.json", status)
    loo = az.loo(tree, var_name="judgment", pointwise=True)
    summary.update(
        elpd_loo=float(loo["elpd"]), elpd_loo_se=float(loo["se"]), p_loo=float(loo["p"]),
        pareto_k_gt_0_7=int((np.asarray(loo.pareto_k) > .7).sum()),
        max_pareto_k=float(np.asarray(loo.pareto_k).max()))
    xr.Dataset({"elpd_i": loo.elpd_i, "pareto_k": loo.pareto_k}).to_netcdf(
        output / "loo_pointwise.nc")
    write_json(output / "summary.json", summary)
    status.update(phase="POSTPROCESS_COMPLETE_DIAGNOSTIC_REVIEW_REQUIRED",
        finished_utc=datetime.now(timezone.utc).isoformat(),
        divergences=summary["divergences"], max_rhat_population=summary["max_rhat_population"])
    write_json(output / "recovery_status.json", status)
    print(json.dumps({k: v for k, v in summary.items() if k != "univ_slope_by_country"}), flush=True)
    tree.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fit", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    recover(args.fit, args.output)


if __name__ == "__main__":
    main()
