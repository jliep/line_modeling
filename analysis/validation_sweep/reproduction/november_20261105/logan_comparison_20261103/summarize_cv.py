#!/usr/bin/env python3
"""Public aggregate model comparison from paired held-out participant scores."""
import argparse
import csv
import json
from pathlib import Path


def load(path):
    return json.loads(Path(path).read_text())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queue", type=Path, required=True)
    parser.add_argument("--reference", default="H1_b7")
    parser.add_argument("--bootstrap", type=int, default=2000)
    args = parser.parse_args(argv)
    import numpy as np
    queue = args.queue.resolve()
    config = load(queue / "queue_config.json")
    collected = {}
    for job in config["jobs"]:
        folder = queue / "fits" / job["id"]
        status = folder / "status.json"
        if not status.exists() or load(status).get("phase") != "COMPLETE":
            continue
        scores = load(folder / "private/heldout_participant_scores.json")
        summary = load(folder / "fold_summary.json")
        collected[job["model"], job["fold"]] = (scores, summary)
    rows, countries = [], []
    for model in config["models"]:
        common = [f for f in range(5) if (model, f) in collected and (args.reference, f) in collected]
        differences, by_country, score_blocks, flags = [], {}, [], []
        total_model = total_ref = 0.0
        n_trials = 0
        observed_participants = set()
        for fold in common:
            model_scores, model_summary = collected[model, fold]
            ref_scores, ref_summary = collected[args.reference, fold]
            left = {r["participant_hash"]: r for r in model_scores}
            right = {r["participant_hash"]: r for r in ref_scores}
            if len(left) != len(model_scores) or len(right) != len(ref_scores):
                raise ValueError("Duplicate participant hash within held-out fold")
            if observed_participants & set(left):
                raise ValueError("Participant appears in multiple held-out folds")
            observed_participants.update(left)
            if set(left) != set(right):
                raise ValueError("Held-out participant sets differ between models")
            flags.extend(model_summary["sampler"]["quality_flags"])
            flags.extend(ref_summary["sampler"]["quality_flags"])
            for uid in sorted(left):
                a, b = left[uid], right[uid]
                if (a["country"], a["n_trials"]) != (b["country"], b["n_trials"]):
                    raise ValueError("Held-out participant trial/country mismatch")
                delta = a["log_predictive_density"] - b["log_predictive_density"]
                differences.append(delta)
                by_country.setdefault(a["country"], []).append(delta)
                score_blocks.append(np.asarray(a["integration_block_lpd"]) - np.asarray(b["integration_block_lpd"]))
                total_model += a["log_predictive_density"]
                total_ref += b["log_predictive_density"]
                n_trials += a["n_trials"]
        row = dict(model=model, reference=args.reference, policy=config["policy"], subset=config["subset"],
            n_common_folds=len(common), common_folds=",".join(map(str, common)),
            all_five_folds_complete=len(common) == 5, n_participants=len(differences), n_trials=n_trials,
            delta_joint_log_predictive_density="", paired_participant_se="", country_stratified_participant_se="", bootstrap_q025="", bootstrap_q975="",
            total_model_lpd="", total_reference_lpd="", delta_per_trial="", integration_delta_block_gap="",
            sampler_quality_flags=";".join(sorted(set(flags))),
            integration_quality_flags="", diagnostics_passed=False,
            interpretation="Exploratory short-fit CV; conditional on observed countries/stimuli; fold-specific fits")
        if differences:
            delta = float(sum(differences))
            se = float(np.sqrt(len(differences) * np.var(differences, ddof=1))) if len(differences) > 1 else 0.0
            stratified_se = float(np.sqrt(sum(len(v) * np.var(v, ddof=1) for v in by_country.values() if len(v) > 1)))
            rng = np.random.default_rng(42)
            bootstrap = np.zeros(args.bootstrap)
            for c, values in sorted(by_country.items()):
                values = np.asarray(values)
                for start in range(0, args.bootstrap, 200):
                    stop = min(start + 200, args.bootstrap)
                    bootstrap[start:stop] += rng.choice(values, (stop - start, len(values))).sum(axis=1)
                countries.append(dict(model=model, reference=args.reference, country=c,
                    n_common_folds=len(common), n_participants=len(values),
                    delta_joint_log_predictive_density=float(values.sum()),
                    mean_delta_per_participant=float(values.mean())))
            blocks = np.asarray(score_blocks).sum(axis=0)
            integration_flags = []
            block_gap = float(blocks.max() - blocks.min())
            if block_gap > max(1.0, .2 * se):
                integration_flags.append("paired_latent_integration_block_gap_needs_review")
            row.update(delta_joint_log_predictive_density=delta, paired_participant_se=se,
                country_stratified_participant_se=stratified_se,
                bootstrap_q025=float(np.quantile(bootstrap, .025)), bootstrap_q975=float(np.quantile(bootstrap, .975)),
                total_model_lpd=total_model, total_reference_lpd=total_ref, delta_per_trial=delta / n_trials,
                integration_delta_block_gap=block_gap,
                integration_quality_flags=";".join(integration_flags),
                diagnostics_passed=not flags and not integration_flags)
        rows.append(row)
    output = queue / "public"
    output.mkdir(exist_ok=True)
    for name, values in [("model_comparison.csv", rows), ("country_predictive_contrasts.csv", countries)]:
        if values:
            with (output / name).open("w", newline="") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(values[0]))
                writer.writeheader()
                writer.writerows(values)
    # A cross-model ranking figure waits for identical complete five-fold panels.
    ready = [r for r in rows if r["all_five_folds_complete"]]
    if len(ready) == len(rows) and len(ready) > 1:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        ordered = [r for r in ready if r["model"] != args.reference]
        fig, ax = plt.subplots(figsize=(8, 5))
        values = np.asarray([r["delta_joint_log_predictive_density"] for r in ordered])
        lower = values - [r["bootstrap_q025"] for r in ordered]
        upper = [r["bootstrap_q975"] for r in ordered] - values
        ax.errorbar(values, np.arange(len(ordered)), xerr=[lower, upper], fmt="o", color="#225f92", capsize=3)
        ax.axvline(0, color="0.5", lw=1)
        ax.set_yticks(np.arange(len(ordered)), [r["model"] for r in ordered])
        ax.invert_yaxis()
        ax.set_xlabel("Held-out joint log predictive density relative to H1_b7")
        warning = any(not r["diagnostics_passed"] for r in ready)
        ax.set_title("Exploratory new-participant ordinal comparison\nFive frozen folds; country-stratified participant bootstrap intervals")
        if warning:
            fig.text(.5, .01, "Provisional: sampler/integration warnings require review", ha="center", color="#a32727", fontsize=9)
        ax.spines[["top", "right"]].set_visible(False)
        fig.tight_layout(rect=(0, .03 if warning else 0, 1, 1))
        fig.savefig(output / "predictive_model_comparison.png", dpi=180)
        fig.savefig(output / "predictive_model_comparison.pdf")
        plt.close(fig)
    print(json.dumps(dict(public_output=str(output), n_fitted_conditions=len(collected),
        models_complete_five_folds=[r["model"] for r in ready],
        figure_ready=len(ready) == len(rows) and len(ready) > 1), indent=2))


if __name__ == "__main__":
    main()
