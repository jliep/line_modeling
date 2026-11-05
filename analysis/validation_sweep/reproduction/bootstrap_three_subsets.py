#!/usr/bin/env python3
"""Participant bootstrap on all39, D-optimal20 and discarded19 stimuli.

Reads verified model score tables and actual anonymous-export main trials. Uses
the already audited reproduction engine; it never edits simulations or inputs.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd


def load_engine(path):
    spec = importlib.util.spec_from_file_location("three_subset_engine", path)
    engine = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(engine)
    return engine


def subset_frames(frame, dopt):
    """Partition stimuli, retaining score-table row order and within-map variants."""
    keep = frame.stimulus.isin(dopt)
    parts = {"all": frame.copy(), "dopt": frame.loc[keep].copy(),
             "discarded": frame.loc[~keep].copy()}
    assert set(parts["dopt"].stimulus).isdisjoint(parts["discarded"].stimulus)
    assert set(parts["dopt"].stimulus) | set(parts["discarded"].stimulus) == set(frame.stimulus)
    return parts


def run(args):
    engine = load_engine(args.bootstrap_engine)
    if args.out.exists() and any(args.out.iterdir()):
        raise ValueError("Output must be new or empty")
    args.out.mkdir(parents=True, exist_ok=True)
    readiness = json.loads((args.snapshot / "fit_readiness.json").read_text())
    if not readiness.get("source_verified"):
        raise ValueError("Source receipt is unverified")
    sys.path.insert(0, str(args.repo / "analysis"))
    from new_comparison_utils import load_joe

    lookup_path = args.repo / "data/scenarios/scenario_lookup.csv"
    outcome_path = args.repo / "data/scenarios/outcome_metrics.csv"
    lookup, outcomes = pd.read_csv(lookup_path), pd.read_csv(outcome_path)
    dopt = set(lookup.loc[lookup.in_d_optimal.astype(str).str.lower().isin(
        ["true", "1", "yes"]), "preferred_label"])
    assert len(dopt) == 20
    trials = pd.read_csv(args.session_trials)
    assert set(trials.trial_type) == {"main"}
    assert not trials.is_repeat_trial.astype(str).str.lower().eq("true").any()
    assert not trials.excluded.astype(str).str.lower().eq("true").any()
    assert not trials.duplicated(["participant_uid", "stimulus"]).any()
    assert trials.groupby("participant_uid").size().eq(13).all()
    assert trials.country.nunique() == 20
    xpdir = args.repo / "data/experimental"
    experiments = {}
    files = [Path(__file__), args.bootstrap_engine, args.session_trials,
             args.snapshot / "fit_readiness.json", lookup_path, outcome_path]
    for label in ["univ", "moral"]:
        exp = load_joe(f"joe_{label}_agg.csv", f"joe_{label}_long.csv", label,
                       experimental_dir=xpdir, lookup_csv=lookup_path)
        experiments[f"joe_{label}"] = dict(
            long=exp.long_df, agg=exp.agg_df, pcol=exp.participant_col,
            jcol=exp.judgment_col, scol=exp.stimulus_col, dv=exp.dv_col)
        files.extend([xpdir / f"joe_{label}_agg.csv", xpdir / f"joe_{label}_long.csv"])
    experiments["crosscultural_reconstructed_sessions"] = dict(
        long=trials, agg=trials.groupby("stimulus", as_index=False).answer.mean(),
        pcol="participant_uid", jcol="answer", scol="stimulus", dv="answer")

    summaries, contrasts, panels, participant_audits, draws = [], [], [], [], {}
    for policy in engine.POLICIES:
        scorepath = args.snapshot / f"model_scores_{policy}.csv"
        table = readiness["tables"][scorepath.name]
        if engine.sha256(scorepath) != table["sha256"]:
            raise ValueError(f"Score table hash mismatch: {scorepath}")
        models = [m for m in engine.NEW_MODELS[:3] + engine.REFERENCES
                  if m in table["ready_models"]]
        assert models[:3] == ["new_L0", "new_L1h", "new_L2h"]
        frame = pd.read_csv(scorepath).merge(outcomes[["stimulus"] + engine.BASELINE],
                                             on="stimulus", validate="one_to_one")
        assert len(frame) == 39 and not frame[models + engine.BASELINE].isna().any().any()
        files.append(scorepath)
        for subset, panel in subset_frames(frame, dopt).items():
            assert len(panel) == {"all": 39, "dopt": 20, "discarded": 19}[subset]
            panel_id = f"{policy}__full_ready_39__{subset}"
            panels.append(dict(panel_id=panel_id, policy=policy, panel="full_ready_39",
                               subset=subset, models=models, provisional=False,
                               n_stimuli=len(panel), n_maps=int(panel["map"].nunique()),
                               maps=sorted(panel["map"].unique()),
                               stimuli=panel.stimulus.tolist()))
            for experiment, exp in experiments.items():
                ep = panel.merge(exp["agg"][["stimulus", exp["dv"]]],
                                 on="stimulus", validate="one_to_one")
                assert len(ep) == len(panel) and not ep[exp["dv"]].isna().any()
                stimuli = ep.stimulus.tolist()
                boots, n_people = engine.participant_means(
                    exp["long"], stimuli, exp["pcol"], exp["jcol"], exp["scol"],
                    args.n_boot, args.seed)
                eligible = exp["long"].loc[
                    exp["long"][exp["scol"]].isin(stimuli),
                    [exp["pcol"], exp["jcol"], exp["scol"]]].dropna()
                all_ids = set(exp["long"][exp["pcol"]].dropna())
                included_ids = set(eligible[exp["pcol"]])
                assert n_people == len(included_ids)
                participant_audits.append(dict(
                    panel_id=panel_id, experiment=experiment,
                    participants_all=len(all_ids), participants_in_panel=n_people,
                    participants_without_panel_observations=len(all_ids - included_ids),
                    rows_in_panel=len(eligible),
                    min_people_per_stimulus=int(eligible.groupby(exp["scol"])[exp["pcol"]].nunique().min()),
                    max_people_per_stimulus=int(eligible.groupby(exp["scol"])[exp["pcol"]].nunique().max()),
                    n_boot_draws_missing_any_stimulus=int((~np.isfinite(boots).all(axis=1)).sum())))
                yy, baseline = ep[exp["dv"]].to_numpy(float), ep[engine.BASELINE].to_numpy(float)
                per_model = {}
                common = dict(panel_id=panel_id, policy=policy, panel="full_ready_39",
                              subset=subset, provisional=False, experiment=experiment,
                              country="pooled" if experiment.startswith("crosscultural") else "",
                              n_stimuli=len(ep), n_maps=int(ep["map"].nunique()),
                              n_participants=n_people)
                for model in models:
                    point = engine.metrics_many(yy, ep[model], baseline)
                    boot = engine.metrics_many(boots, ep[model], baseline)
                    per_model[model] = point, boot
                    for metric in ["r", "R2_baseline", "R2_full", "delta_R2", "beta_U_AW"]:
                        summaries.append(dict(
                            **common, model=model, metric=metric,
                            estimate=float(point[metric][0]), n_boot=args.n_boot,
                            seed=args.seed, **engine.interval(boot[metric])))
                        draws[f"{panel_id}__{experiment}__{model}__{metric}"] = boot[metric]
                for a, b in engine.CONTRASTS:
                    if a not in per_model or b not in per_model:
                        continue
                    pa, ba = per_model[a]
                    pb, bb = per_model[b]
                    for metric in ["r", "delta_R2"]:
                        diff = ba[metric] - bb[metric]
                        contrasts.append(dict(
                            **common, model_a=a, model_b=b, metric=metric,
                            estimate=float(pa[metric][0] - pb[metric][0]),
                            **engine.interval(diff), **engine.paired_tail(diff)))
                print(f"{panel_id} {experiment}: {len(ep)} stimuli, {n_people} people", flush=True)

    summary_frame, contrast_frame = pd.DataFrame(summaries), pd.DataFrame(contrasts)
    summary_frame.to_csv(args.out / "bootstrap_summary.csv", index=False)
    contrast_frame.to_csv(args.out / "paired_contrasts.csv", index=False)
    pd.DataFrame(participant_audits).to_csv(args.out / "participant_coverage.csv", index=False)
    np.savez_compressed(args.out / "paired_bootstrap_draws.npz", **draws)
    (args.out / "panels.json").write_text(json.dumps(panels, indent=2) + "\n")

    # Exact reproduction checks protect against silently changing legacy panels.
    checks = []
    for reference, is_crossculture in [(args.joe_reference, False),
                                       (args.crossculture_reference, True)]:
        ref = pd.read_csv(reference / "bootstrap_summary.csv")
        ref = ref.loc[ref.panel.eq("full_ready_39")]
        if is_crossculture:
            ref = ref.loc[ref.country.eq("pooled")]
        else:
            ref = ref.loc[ref.experiment.isin(["joe_univ", "joe_moral"])]
        new = summary_frame.loc[summary_frame.subset.isin(["all", "dopt"])]
        keys = ["panel_id", "experiment", "model", "metric"]
        merged = new.merge(ref, on=keys, validate="one_to_one", suffixes=("_new", "_reference"))
        assert len(merged) == len(ref)
        max_abs = {col: float(np.max(np.abs(merged[col + "_new"] - merged[col + "_reference"])))
                   for col in ["estimate", "mean", "ci_lo", "ci_hi"]}
        assert all(value < 1e-11 for value in max_abs.values()), max_abs
        checks.append(dict(reference=str(reference), matched_rows=len(merged),
                           max_abs_difference=max_abs))
    (args.out / "reference_equivalence.json").write_text(json.dumps(checks, indent=2) + "\n")
    manifest = dict(
        created_utc=datetime.now(timezone.utc).isoformat(), snapshot=str(args.snapshot),
        source_commit=readiness["source_commit"], source_verified=True,
        n_boot=args.n_boot, seed=args.seed, policies=engine.POLICIES,
        scope="Full39, D-optimal20 and complementary discarded19; full-ready models only",
        experiments={k: dict(rows=len(v["long"]),
                             participants=int(v["long"][v["pcol"]].nunique()))
                     for k, v in experiments.items()},
        methods=dict(
            participant_resampling="Whole people/sessions with replacement; panel-specific observed IDs, original input ordering; paired draws across every model in one panel",
            confidence_intervals="Percentile95%, participant uncertainty conditional on fixed observed stimuli and model scores",
            outcome_controls=engine.BASELINE,
            weights="One equal weight per stimulus; shared-map variants retained as separate stimulus conditions",
            interpretation="Descriptive differences across fixed selected stimulus sets. No formal test treating all39 versus Dopt20 or discarded19 as independent samples.",
            limitations="No simulation-seed or new-scenario uncertainty. Cross-cultural anonymous export retains provisional session reconstruction and all-false exclusion flags. OLS fit is in-sample, not the hierarchical ordinal model."),
        input_files=[dict(path=str(p.resolve()), sha256=engine.sha256(p))
                     for p in dict.fromkeys(files)],
        source_simulation_edits=False, installed=False)
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ["repo", "snapshot", "session-trials", "bootstrap-engine", "out",
                "joe-reference", "crossculture-reference"]:
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--n-boot", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if args.n_boot < 2:
        parser.error("At least two bootstrap draws are required")
    run(args)


if __name__ == "__main__":
    main()
