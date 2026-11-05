#!/usr/bin/env python3
"""Present saved Logan ordinal fits; never rerun or modify any fit."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D


MODELS = [("new_L0", "New L0"), *[(f"new_L{i}h", f"New L{i}") for i in range(1, 8)],
          ("old_L0_n50", "Old L0 · 50 runs"),
          ("old_L1h_n50", "Old L1 · 50 runs"),
          ("old_L2h_n50", "Old L2 · 50 runs"),
          ("legacy_fullinfo_original", "Full-information Joe"),
          ("joe", "Published Joe score")]
COLORS = {"new": "#236B88", "old": "#666666", "joe": "#A76821"}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_jobs(jobs):
    """Require exact agreement with every original saved scalar/interval."""
    checks = []
    seen = set()
    for job in jobs:
        key = (job["model"], job["subset"], job["policy"])
        assert key not in seen, key
        seen.add(key)
        path = Path(job["summary"])
        summary = json.loads(path.read_text())
        assert summary["model"] == job["model"]
        assert summary["subset"] == job["subset"]
        assert summary["failure_policy"] == job["policy"]
        slope = summary["univ_slope_mean_over_countries"]
        assert slope["mean"] == job["univ_slope_mean"], key
        assert slope["ci95"] == job["univ_slope_ci95"], key
        for col in ("n_trials", "n_participants", "n_stimuli", "divergences",
                    "max_rhat_population", "pareto_k_gt_0.7", "elpd_loo"):
            assert summary[col] == job[col], (key, col)
        assert job["posterior_draws"] == 8000
        assert job["divergences"] > 0
        assert job["status"] == "COMPLETE_REVIEW"
        checks.append({"model": key[0], "subset": key[1], "policy": key[2],
                       "summary": str(path), "summary_sha256": sha(path)})
    assert len(jobs) == 30
    return checks


def color(model):
    return COLORS["new"] if model.startswith("new_") else (
        COLORS["old"] if model.startswith("old_") else COLORS["joe"])


def style():
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 11,
                         "axes.labelsize": 11, "axes.titlesize": 13,
                         "savefig.facecolor": "white", "pdf.fonttype": 42,
                         "svg.fonttype": "none", "axes.spines.top": False,
                         "axes.spines.right": False, "axes.spines.left": False})


def forest(jobs, out):
    look = {(j["model"], j["subset"], j["policy"]): j for j in jobs}
    fig, axs = plt.subplots(1, 2, figsize=(16.4, 10.0), sharey=True)
    fig.subplots_adjust(left=.17, right=.90, bottom=.18, top=.84, wspace=.56)
    yvals = list(reversed(range(len(MODELS))))
    for ax, subset, title, trials in zip(
            axs, ("all", "dopt"), ("All 39 stimuli", "Selected 20 stimuli"),
            (25116, 12845)):
        ax.axvline(0, color="#999999", lw=1, ls="--", zorder=1)
        ax.axhspan(4.5, 12.5, color="#EEF5F8", zorder=0)
        for y, (model, label) in zip(yvals, MODELS):
            job = look[model, subset, "horizon_capped"]
            mean, (lo, hi) = job["univ_slope_mean"], job["univ_slope_ci95"]
            ax.errorbar(mean, y, xerr=[[mean-lo], [hi-mean]], fmt="o", ms=6,
                        capsize=3, color=color(model), elinewidth=1.8, zorder=3)
            ax.text(1.035, y, f'{job["divergences"]:3d}/8000   {job["max_rhat_population"]:.3f}',
                    transform=ax.get_yaxis_transform(), va="center", fontsize=9.7,
                    family="DejaVu Sans Mono", color="#7C302A", clip_on=False)
        ax.set_title(f"{title}\n{trials:,} trials", loc="left", fontweight="bold", pad=26)
        ax.text(1.035, 1.015, "Divergences   R-hat*", transform=ax.transAxes,
                fontsize=9.7, color="#7C302A", ha="left")
        ax.set_xlim(-.08, .48)
        ax.set_ylim(-.7, 12.7)
        ax.set_xticks([0, .1, .2, .3, .4])
        ax.set_xlabel("Country-averaged universalization coefficient")
        ax.set_yticks(yvals)
        ax.tick_params(axis="y", length=0, pad=12)
        ax.grid(axis="x", alpha=.15)
        ax.set_axisbelow(True)
    axs[0].set_yticklabels([label for _, label in MODELS])
    axs[1].tick_params(labelleft=False)
    fig.suptitle("Logan hierarchical ordinal moral-judgment analysis", x=.17, y=.96,
                 ha="left", fontsize=19, fontweight="bold")
    fig.text(.17, .914, "Posterior means and 95% credible intervals · primary horizon-capped scores",
             fontsize=12.5)
    fig.text(.17, .115, "PROVISIONAL: every fit has divergent draws and flagged PSIS-LOO observations.",
             fontsize=11.5, color="#9B3028", fontweight="bold")
    fig.text(.17, .083, "Four chains × 2,000 retained draws; 2,000 warm-up iterations per chain; target acceptance 0.99.",
             fontsize=10.4)
    fig.text(.17, .056, "Predictors are standardized separately within each panel. Coefficient size is not predictive fit quality.",
             fontsize=10.4)
    fig.text(.17, .029, "*Maximum R-hat over population parameters only. Intervals exclude uncertainty in simulation-derived scores.",
             fontsize=10.4)
    for ext in ("png", "pdf"):
        fig.savefig(out / f"logan_ordinal_coefficients.{ext}", dpi=180, bbox_inches="tight")
    plt.close(fig)


def l0_sensitivity(jobs, out):
    look = {(j["model"], j["subset"], j["policy"]): j for j in jobs}
    fig, axs = plt.subplots(1, 2, figsize=(12.4, 5.4), sharey=True)
    fig.subplots_adjust(left=.18, right=.97, bottom=.30, top=.74, wspace=.2)
    for ax, subset, title in zip(axs, ("all", "dopt"), ("All 39 stimuli", "Selected 20 stimuli")):
        ax.axvline(0, color="#AAAAAA", lw=1, ls="--")
        for y, model in ((1, "new_L0"), (0, "old_L0_n50")):
            for policy, shift, marker in (("horizon_capped", -.08, "x"), ("complete_case", .08, "o")):
                j = look[model, subset, policy]
                mean, (lo, hi) = j["univ_slope_mean"], j["univ_slope_ci95"]
                ax.errorbar(mean, y+shift, xerr=[[mean-lo], [hi-mean]], fmt=marker,
                            color=("#A3483B" if policy == "horizon_capped" else "#236B88"),
                            ms=7, capsize=3, lw=1.8)
        ax.set_title(title, fontweight="bold", loc="left")
        ax.set_yticks([1, 0]); ax.set_yticklabels(["New L0 · 5 runs", "Old L0 · 50 runs"])
        ax.tick_params(axis="y", length=0)
        ax.set_xlim(-.08, .46); ax.set_ylim(-.35, 1.35)
        ax.set_xlabel("Country-averaged universalization coefficient")
        ax.grid(axis="x", alpha=.15)
    handles = [Line2D([], [], color="#236B88", marker="o", ls="none", label="Complete case"),
               Line2D([], [], color="#A3483B", marker="x", ls="none", label="Unfinished completion time → 1,000")]
    fig.legend(handles=handles, loc="lower center", ncol=2, bbox_to_anchor=(.55, .15), frameon=False)
    fig.suptitle("Logan ordinal analysis: L0 noncompletion sensitivity", x=.18, y=.96,
                 ha="left", fontsize=17, fontweight="bold")
    fig.text(.18, .865, "Posterior means and 95% credible intervals; provisional divergent fits", fontsize=11.5)
    fig.text(.18, .085, "All eight fits have divergent draws. L0 simulation scores differ in both failure policy and Monte Carlo sample size.",
             fontsize=9.6, color="#9B3028")
    fig.text(.18, .037, "Predictors are standardized separately in each fit. Coefficient size is not predictive fit quality.", fontsize=9.6)
    for ext in ("png", "pdf"):
        fig.savefig(out / f"logan_ordinal_l0_sensitivity.{ext}", dpi=180, bbox_inches="tight")
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", type=Path, default=Path("work/logan_status_20261025/ordinal_status.json"))
    ap.add_argument("--output", type=Path, default=Path("work/ordinal_presentation_20261025/results"))
    args = ap.parse_args()
    payload = json.loads(args.status.read_text())
    jobs = payload["jobs"]
    verified = verify_jobs(jobs)
    args.output.mkdir(parents=True, exist_ok=True)
    style(); forest(jobs, args.output); l0_sensitivity(jobs, args.output)
    keys = ["model", "subset", "policy", "n_trials", "n_participants", "n_stimuli",
            "univ_slope_mean", "slope_ci95_low", "slope_ci95_high", "divergences",
            "posterior_draws", "max_rhat_population", "min_ess_bulk_population",
            "min_ess_tail_population", "pareto_k_gt_0.7", "elpd_loo", "elpd_loo_se", "summary"]
    with (args.output / "ordinal_coefficients_and_diagnostics.csv").open("w") as stream:
        w = csv.DictWriter(stream, fieldnames=keys); w.writeheader()
        for job in jobs:
            row = {key: job.get(key) for key in keys}
            row["slope_ci95_low"], row["slope_ci95_high"] = job["univ_slope_ci95"]
            row["elpd_loo_se"] = json.loads(Path(job["summary"]).read_text()).get("elpd_loo_se")
            w.writerow(row)
    receipt = {"created_utc": datetime.now(timezone.utc).isoformat(), "status_source": str(args.status.resolve()),
               "status_sha256": sha(args.status), "jobs_verified_exactly": len(verified),
               "verified_summaries": verified, "generator_sha256": sha(Path(__file__)),
               "new_simulation_runs_per_map": 5, "simulation_checkpoint": "2622435",
               "primary_failure_policy": "horizon_capped", "all_fits_require_review": True,
               "elpd_pairwise_difference_se_computed": False,
               "outputs": {p.name: sha(p) for p in args.output.iterdir()
                           if p.is_file() and p.name != "verification_receipt.json"}}
    (args.output / "verification_receipt.json").write_text(json.dumps(receipt, indent=2)+"\n")
    print(json.dumps({"verified_summary_files": len(verified), "output": str(args.output.resolve())}))


if __name__ == "__main__":
    main()
