#!/usr/bin/env python3
"""Fit the existing Logan ordinal model with a validated sweep score column.

Run from Logan's repository with its existing Python environment. The statistical
model, exclusions, covariates, standardization and sampler are unchanged from
analysis/logan_pipeline/fit_judgment_model.py. Only score selection, provenance
checks and output isolation differ. --validate-only needs only Python's stdlib.
"""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys


UNIV_COL = "univ_agg_welfare"
SOURCE_COMMIT = "2622435"
POLICIES = {"complete_case", "horizon_capped"}


def sha256_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def boolean(value):
    text = str(value).strip().lower()
    if text in {"true", "1", "yes"}:
        return True
    if text in {"false", "0", "no"}:
        return False
    raise ValueError("Invalid in_d_optimal flag: {!r}".format(value))


def validate_scores(scores, model, subset="all", readiness_path=None):
    """Validate a full score export and return rows plus its audit receipt.

    The readiness manifest protects against fitting an incomplete live sweep or
    a stale score export. This validation runs before any scientific imports.
    """
    scores = Path(scores).expanduser().resolve()
    manifest_path = (Path(readiness_path).expanduser().resolve()
                     if readiness_path else scores.parent / "fit_readiness.json")
    if subset not in {"all", "dopt"}:
        raise ValueError("subset must be all or dopt")
    if not scores.is_file() or not manifest_path.is_file():
        raise ValueError("Scores and sibling fit_readiness.json must both exist")
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes.decode("utf-8"))
    if manifest.get("schema_version") != 1 or manifest.get("source_commit") != SOURCE_COMMIT:
        raise ValueError("Expected validation-sweep manifest schema 1 at source 2622435")
    table = manifest.get("tables", {}).get(scores.name)
    if not isinstance(table, dict):
        raise ValueError("Score table is not declared fit-ready in the manifest")
    policy = table.get("policy")
    if policy not in POLICIES:
        raise ValueError("Unrecognized failure-scoring policy in readiness manifest")
    if model not in table.get("ready_models", []):
        raise ValueError("Model {!r} is not fit-ready; inspect completion reports".format(model))
    model_provenance = table.get("model_provenance", {}).get(model)
    if not isinstance(model_provenance, dict) or model_provenance.get("family") not in {
            "new", "historical", "reference"}:
        raise ValueError("Selected model needs explicit new/historical/reference provenance")
    selected_commit = model_provenance.get("source_commit")
    if model_provenance["family"] == "new" and selected_commit != SOURCE_COMMIT:
        raise ValueError("A corrected model must declare source 2622435")
    score_bytes = scores.read_bytes()
    actual_sha = hashlib.sha256(score_bytes).hexdigest()
    if actual_sha != table.get("sha256"):
        raise ValueError("Score file changed after its readiness manifest was created")
    reader = csv.DictReader(io.StringIO(score_bytes.decode("utf-8-sig")))
    fields = set(reader.fieldnames or [])
    if not {"stimulus", "in_d_optimal", model}.issubset(fields):
        raise ValueError("Missing stimulus, in_d_optimal or selected model column")
    rows = list(reader)
    if len(rows) != 39:
        raise ValueError("Expected the full 39-stimulus score table before subset restriction")
    names = [row["stimulus"].strip() for row in rows]
    if any(not name for name in names) or len(set(names)) != len(names):
        raise ValueError("Stimulus names must be nonempty and unique")
    selected = []
    for row in rows:
        try:
            value = float(row[model])
        except (ValueError, TypeError):
            raise ValueError("Missing/non-numeric {} score for {}".format(model, row["stimulus"]))
        if not math.isfinite(value):
            raise ValueError("Nonfinite {} score for {}".format(model, row["stimulus"]))
        if boolean(row["in_d_optimal"]):
            selected.append(row["stimulus"])
    if len(selected) != 20:
        raise ValueError("Expected exactly 20 D-optimal stimuli in the full score export")
    selected_names = set(selected if subset == "dopt" else names)
    if len({float(row[model]) for row in rows
            if row["stimulus"] in selected_names}) < 2:
        raise ValueError("Selected predictor is constant and cannot be standardized")
    receipt = {
        "schema_version": 1,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "analysis_checkpoint": SOURCE_COMMIT,
        "source_commit": selected_commit,
        "selected_model_source_commit": selected_commit,
        "selected_model_provenance": model_provenance,
        "scores_path": str(scores),
        "scores_sha256": actual_sha,
        "readiness_path": str(manifest_path),
        "readiness_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "readiness_table": table,
        "selected_model": model,
        "failure_policy": policy,
        "subset": subset,
        "full_stimulus_count": 39,
        "selected_stimuli": selected if subset == "dopt" else names,
        "scientific_model": "Logan hierarchical ordinal judgment model (unchanged)",
    }
    return rows, receipt


def reserve_output(path):
    """Allow an absent or empty output folder; never overwrite a previous fit."""
    path = Path(path)
    if path.exists() and (not path.is_dir() or any(path.iterdir())):
        raise ValueError("Output path is not an empty directory: {}".format(path))
    path.mkdir(parents=True, exist_ok=True)
    return path


def dataset_files(path):
    """Record anonymized-data provenance without loading or modifying it."""
    return {str(p.relative_to(path)): sha256_file(p)
            for p in sorted(path.rglob("*.parquet")) if p.is_file()}


def configure_optional_diagram(pipeline, executable=None):
    """Keep the statistical pipeline runnable without optional Graphviz.

    This is the same fallback already used by the earlier Logan fit driver.
    Only the plate-diagram renderer is replaced; sampling is untouched.
    """
    available = executable if executable is not None else shutil.which("dot")
    if available:
        return True

    class NoDiagram:
        def render(self, *args, **kwargs):
            return None

    pipeline.render_model = lambda *args, **kwargs: NoDiagram()
    return False


def runtime_provenance(module_files):
    """Record the exact readable scientific implementation and environment."""
    from importlib.metadata import PackageNotFoundError, version
    versions = {}
    for package in ("line_cutting", "numpyro", "jax", "jaxlib", "arviz",
                    "polars", "numpy", "xarray", "equinox"):
        try:
            versions[package] = version(package)
        except PackageNotFoundError:
            versions[package] = None
    root = Path(module_files[0]).resolve()
    while root.parent != root and not (root / ".git").exists():
        root = root.parent
    try:
        head = subprocess.check_output(
            ["git", "-C", str(root), "rev-parse", "HEAD"], text=True,
            stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        head = None
    return {"python_executable": sys.executable, "python_version": sys.version,
            "package_versions": versions, "scientific_repo_root": str(root),
            "scientific_repo_head": head,
            "scientific_source_sha256": {str(Path(p).resolve()): sha256_file(p)
                                         for p in module_files}}


def write_status(out_path, phase, **details):
    state = {"phase": phase, "updated_utc": datetime.now(timezone.utc).isoformat(),
             **details}
    temporary = Path(out_path) / "fit_status.tmp"
    temporary.write_text(json.dumps(state, indent=2) + "\n")
    temporary.replace(Path(out_path) / "fit_status.json")


def configure_sampler_target(pipeline, probability):
    """Adjust only NUTS tuning; keep the existing likelihood and priors."""
    if probability == 0.95:
        return
    original = pipeline.NUTS

    def tuned_nuts(*args, **kwargs):
        kwargs["target_accept_prob"] = probability
        return original(*args, **kwargs)

    pipeline.NUTS = tuned_nuts


def checkpoint_draws(path, mcmc, prior, posterior_predictive):
    """Persist numerical draws before any optional conversion or diagnostics."""
    import numpy as np
    arrays = {}
    for group, values in (
            ("posterior", mcmc.get_samples(group_by_chain=True)),
            ("sample_stats", mcmc.get_extra_fields(group_by_chain=True)),
            ("prior", prior), ("posterior_predictive", posterior_predictive)):
        arrays.update({group + "/" + str(key): np.asarray(value)
                       for key, value in values.items()})
    temporary = Path(path).with_suffix(".tmp")
    with temporary.open("xb") as stream:
        np.savez_compressed(stream, **arrays)
    temporary.replace(path)


def fit(args):
    rows, receipt = validate_scores(args.scores, args.model, args.subset, args.readiness)
    if args.validate_only:
        print(json.dumps(receipt, indent=2, sort_keys=True))
        return
    if not args.path.is_dir():
        raise ValueError("path should hold an anonymized judgment dataset")
    # Preserve the existing import ordering required by ArviZ's NumPyro loader.
    import numpyro.infer.initialization  # noqa: F401
    import arviz as az
    import numpy as np
    import polars as pl
    import xarray as xr
    from numpyro.infer import log_likelihood
    from rich.console import Console
    from line_cutting.analysis.anonymize import read_anonymized
    from line_cutting.analysis.io import read_map_data
    from line_cutting.analysis.stimulus_selection import DEFAULT_DESIGN_FACTORS
    from line_cutting.models import util
    from line_cutting.models.inference_data import PolarsInferenceData
    from line_cutting.models.ordinal import build_inputs, hierarchical_judgment_model
    import line_cutting.analysis.anonymize as anonymize_module
    import line_cutting.analysis.io as io_module
    import line_cutting.models.ordinal as ordinal_module
    import line_cutting.models.pipeline as pipeline_module
    from line_cutting.models.pipeline import (
        configure_jax_runtime, run_judgment_mcmc,
        save_population_trace_plot, to_inference_data,
    )
    console = Console()
    # Verify the real conversion API before spending time on sampling.
    import inspect
    inspect.signature(to_inference_data).bind(
        None, None, None, prior={}, posterior_predictive={})
    configure_sampler_target(pipeline_module, args.target_accept)
    diagram_available = configure_optional_diagram(pipeline_module)
    if not diagram_available:
        console.print("Graphviz dot unavailable; skipping the optional plate diagram")
    stimulus_factors = list(DEFAULT_DESIGN_FACTORS)
    map_data = read_map_data().select("stimulus", *stimulus_factors).collect()
    if set(map_data["stimulus"].to_list()) != {row["stimulus"] for row in rows}:
        raise ValueError("Score stimuli do not exactly match Logan's stimulus data")
    # Substitution precedes standardization, matching the original driver.
    # Use the already validated snapshot; a later rebuild of the live score
    # export must not change a fit after its provenance hash was recorded.
    score_table = pl.DataFrame({
        "stimulus": [row["stimulus"] for row in rows],
        args.model: [float(row[args.model]) for row in rows],
    })
    sub = score_table.select("stimulus", pl.col(args.model).alias(UNIV_COL))
    map_data = map_data.drop(UNIV_COL).join(sub, on="stimulus", how="inner")
    if args.model in {"joe", "joe_2023"}:
        original = read_map_data().select("stimulus", UNIV_COL).collect()
        check = original.join(map_data.select("stimulus", UNIV_COL), on="stimulus")
        if not np.allclose(check[UNIV_COL], check[UNIV_COL + "_right"], atol=1e-6):
            raise ValueError("Joe score does not reproduce Logan's original predictor")
    if args.subset == "dopt":
        map_data = map_data.filter(pl.col("stimulus").is_in(receipt["selected_stimuli"]))

    pl.set_random_seed(args.seed)
    n_chains, chain_method = configure_jax_runtime(
        args.device, args.n_chains, args.chain_method, args.debug)
    out_path = reserve_output(args.out_path)
    receipt.update(
        anon_data_path=str(args.path.resolve()),
        anon_data_files_sha256=dataset_files(args.path),
        seed=args.seed, num_samples=args.num_samples, n_chains=n_chains,
        num_warmup=args.num_warmup, target_accept_probability=args.target_accept,
        device=args.device, chain_method=chain_method,
        driver_sha256=sha256_file(__file__),
        default_design_factors=stimulus_factors,
        graphviz_diagram_available=diagram_available,
        runtime=runtime_provenance([ordinal_module.__file__, pipeline_module.__file__,
                                    anonymize_module.__file__, io_module.__file__,
                                    util.__file__]),
    )
    # Exclusive creation also prevents two simultaneous drivers from sharing
    # an output directory after both observed it as initially empty.
    with (out_path / "fit_provenance.json").open("x") as stream:
        stream.write(json.dumps(receipt, indent=2) + "\n")
    console.print("[bold]model={} subset={} policy={}[/bold]: {} stimuli".format(
        args.model, args.subset, receipt["failure_policy"], map_data.height))
    data = read_anonymized(args.path).filter_excluded()
    model_df = (
        data.trials.filter(pl.col("trial_type") == "main", ~pl.col("is_repeat_trial"))
        .join(map_data, on="stimulus", how="inner")
        .with_columns(
            *(util.standardize_values(pl.col(p)) for p in stimulus_factors),
            pl.col("answer") - 1,
        )
    )
    console.print("trials={} participants={} countries={} stimuli={}".format(
        model_df.height, model_df["participant_uid"].n_unique(),
        model_df["country"].n_unique(), model_df["stimulus"].n_unique()))
    inputs, metadata = build_inputs(
        df=model_df, predictor_names=stimulus_factors, judgment_col="answer")
    input_counts = {"trials": int(model_df.height),
                    "participants": int(model_df["participant_uid"].n_unique()),
                    "countries": int(model_df["country"].n_unique()),
                    "stimuli": int(model_df["stimulus"].n_unique())}
    if args.preflight_only:
        write_status(out_path, "PREFLIGHT_COMPLETE", **input_counts)
        return
    write_status(out_path, "SAMPLING", num_warmup=args.num_warmup,
                 num_samples=args.num_samples, n_chains=n_chains, **input_counts)
    mcmc, prior_predictive, posterior_predictive = run_judgment_mcmc(
        hierarchical_judgment_model, inputs, out_path, seed=args.seed,
        num_samples=args.num_samples, n_chains=n_chains,
        chain_method=chain_method, show_progress=not args.no_progress,
        num_warmup=args.num_warmup,
    )
    write_status(out_path, "SAVING_POSTERIOR", **input_counts)
    checkpoint_draws(out_path / "sampling_checkpoint.npz", mcmc,
                     prior_predictive, posterior_predictive)
    az_idata = to_inference_data(
        mcmc, inputs, metadata, prior=prior_predictive,
        posterior_predictive=posterior_predictive)
    ll = log_likelihood(
        hierarchical_judgment_model, mcmc.get_samples(group_by_chain=True),
        inputs, batch_ndims=2)["judgment"]
    az_idata["log_likelihood"] = xr.Dataset(
        {"judgment": (("chain", "draw", "obs"), np.asarray(ll))},
        coords={"chain": az_idata["posterior"].dataset.chain,
                "draw": az_idata["posterior"].dataset.draw,
                "obs": metadata.obs_ids_N.to_numpy()},
    )
    PolarsInferenceData(az_idata).save(out_path / "samples.nc")
    save_population_trace_plot(az_idata, out_path / "trace_plots.png")
    post = az_idata["posterior"].dataset
    mu = post["mu_slopes"].sel(predictor=UNIV_COL)
    pooled = mu.mean(dim="country").values.ravel()
    ss = az_idata["sample_stats"].dataset
    # Pointwise results retain Pareto-k diagnostics, previously often missing.
    write_status(out_path, "COMPUTING_LOO", **input_counts)
    loo = az.loo(az_idata, var_name="judgment", pointwise=True)
    summary = {
        "model": args.model, "subset": args.subset, "seed": args.seed,
        "failure_policy": receipt["failure_policy"],
        "scores_sha256": receipt["scores_sha256"],
        "analysis_checkpoint": receipt["analysis_checkpoint"],
        "source_commit": receipt["selected_model_source_commit"],
        "selected_model_source_commit": receipt["selected_model_source_commit"],
        "selected_model_provenance": receipt["selected_model_provenance"],
        "n_trials": int(model_df.height),
        "n_participants": int(model_df["participant_uid"].n_unique()),
        "n_stimuli": int(model_df["stimulus"].n_unique()),
        "n_countries": int(model_df["country"].n_unique()),
        "divergences": int(ss["diverging"].sum()),
        "max_rhat_population": float(az.rhat(
            az_idata, var_names=["cutpoints", "sigma_delta", "mu_slopes", "sigma_slopes"]
        ).dataset.to_array().max()),
        "univ_slope_mean_over_countries": {
            "mean": float(pooled.mean()),
            "ci95": [float(x) for x in np.percentile(pooled, [2.5, 97.5])]},
        "univ_slope_by_country": {
            str(c): {"mean": float(mu.sel(country=c).mean()),
                     "ci95": [float(x) for x in np.percentile(
                         mu.sel(country=c).values.ravel(), [2.5, 97.5])]}
            for c in post.country.values},
        "elpd_loo": float(loo["elpd"]), "elpd_loo_se": float(loo["se"]),
        "p_loo": float(loo["p"]),
        "pareto_k_gt_0.7": int((np.asarray(loo.pareto_k) > 0.7).sum()),
    }
    (out_path / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    console.print(json.dumps(
        {k: v for k, v in summary.items() if k != "univ_slope_by_country"}, indent=2))
    write_status(out_path, "COMPLETE", divergences=summary["divergences"],
                 max_rhat_population=summary["max_rhat_population"], **input_counts)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="anonymized data directory in Logan's format")
    parser.add_argument("out_path", type=Path, help="new or empty output directory")
    parser.add_argument("--scores", type=Path, required=True)
    parser.add_argument("--model", required=True, help="any fit-ready score-table model column")
    parser.add_argument("--subset", choices=("all", "dopt"), default="all")
    parser.add_argument("--readiness", type=Path, help="default: sibling fit_readiness.json")
    parser.add_argument("--seed", type=int, default=1234)
    parser.add_argument("--num-samples", type=int, default=2000)
    parser.add_argument("--num-warmup", type=int, default=2000)
    parser.add_argument("--target-accept", type=float, default=0.95,
                        help="NUTS tuning only; likelihood and priors unchanged")
    parser.add_argument("--n-chains", type=int, default=4)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--chain-method", choices=("parallel", "sequential"), default="parallel")
    parser.add_argument("--no-progress", action="store_true")
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--preflight-only", action="store_true",
                        help="load actual data and build model inputs, then stop before sampling")
    args = parser.parse_args(argv)
    if min(args.num_samples, args.num_warmup, args.n_chains) < 1:
        parser.error("samples, warmup and chain counts must be positive")
    if not 0 < args.target_accept < 1:
        parser.error("target-accept must be between zero and one")
    try:
        fit(args)
    except (ValueError, OSError, KeyError, json.JSONDecodeError) as exc:
        parser.exit(2, "Fit input error: {}\n".format(exc))


if __name__ == "__main__":
    main()
