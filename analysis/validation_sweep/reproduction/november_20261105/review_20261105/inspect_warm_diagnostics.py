#!/usr/bin/env python3
"""Read existing warm ordinal checkpoints and publish aggregate diagnostics only."""
import argparse
import csv
import hashlib
import json
from pathlib import Path


def array(dataset):
    import numpy as np
    dataset = dataset.dataset if hasattr(dataset, "dataset") else dataset
    return np.asarray(dataset["x"])


def write_csv(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    import arviz as az
    import numpy as np
    args.output.mkdir(parents=True, exist_ok=True)
    fold_rows, parameter_rows, hashes = [], [], {}
    for folder in sorted((args.queue / "fits").glob("*T02__all__fold*")):
        diag_path = folder / "sampler_diagnostics.json"
        summary_path = folder / "fold_summary.json"
        receipt_path = folder / "fit_provenance.json"
        checkpoint_path = folder / "population_checkpoint.npz"
        diag = json.loads(diag_path.read_text())
        summary = json.loads(summary_path.read_text())
        receipt = json.loads(receipt_path.read_text())
        for path in [diag_path, summary_path, receipt_path, checkpoint_path]:
            hashes[str(path.resolve())] = hashlib.sha256(path.read_bytes()).hexdigest()
        row = dict(job=folder.name, model=summary["job"]["model"], fold=summary["job"]["fold"],
                   max_rank_rhat=diag["population_max_rank_rhat"],
                   min_bulk_ess=diag["population_min_bulk_ess"],
                   min_tail_ess=diag["population_min_tail_ess"],
                   min_legacy_ess=diag["population_min_ess"],
                   divergences=diag["divergences"],
                   depth10_bound_hits=diag["draws_at_default_depth10_bound"],
                   minimum_bfmi=min(diag["bfmi_by_chain"]),
                   integration_max_individual_block_gap=summary["integration_max_block_gap"],
                   integration_n_individual_gaps_above_0_1=summary["integration_n_block_gap_above_0_1"],
                   integration_total_block_gap=abs(np.diff(summary["integration_total_lpd_by_block"])[0]),
                   sampler_flags=";".join(diag["quality_flags"]))
        fold_rows.append(row)
        with np.load(checkpoint_path) as checkpoint:
            for name in ["cutpoints", "sigma_delta", "mu_slopes", "sigma_slopes"]:
                values = checkpoint[name]
                rhat = array(az.rhat({"x": values}, method="rank"))
                bulk = array(az.ess({"x": values}, method="bulk"))
                tail = array(az.ess({"x": values}, method="tail"))
                for metric, metric_values, fn in [("max_rank_rhat", rhat, np.nanargmax),
                                                  ("min_bulk_ess", bulk, np.nanargmin),
                                                  ("min_tail_ess", tail, np.nanargmin)]:
                    index = np.unravel_index(fn(metric_values), metric_values.shape)
                    second = (receipt["predictors"][index[1]] if name in {"mu_slopes", "sigma_slopes"}
                              else "cutpoint_" + str(index[1]) if name == "cutpoints" else "")
                    parameter_rows.append(dict(job=folder.name, parameter=name, metric=metric,
                        value=float(metric_values[index]), country=receipt["countries"][index[0]],
                        predictor_or_cutpoint=second))
    write_csv(args.output / "warm_fold_diagnostics.csv", fold_rows)
    write_csv(args.output / "warm_parameter_diagnostics.csv", parameter_rows)
    receipt = dict(source_queue=str(args.queue.resolve()), n_warm_fits=len(fold_rows),
        source_hashes=hashes, no_sampling_performed=True,
        note="Integration block gaps condition on identical posterior draws; they do not diagnose MCMC error.")
    (args.output / "diagnostics_receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(dict(output=str(args.output), n_warm_fits=len(fold_rows),
        divergences=sum(r["divergences"] for r in fold_rows),
        all_flagged=all(bool(r["sampler_flags"]) for r in fold_rows),
        n_rank_rhat_above_1_05=sum(r["max_rank_rhat"] > 1.05 for r in fold_rows))))


if __name__ == "__main__":
    main()
