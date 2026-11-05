#!/usr/bin/env python3
"""Joe-style OLS bootstrap using reconstructed cross-cultural sessions.

This is a separate sensitivity analysis, not Logan's hierarchical ordinal model.
It uses only the reconstructed 13 main non-repeat judgments per session.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import numpy as np
import pandas as pd


def load_engine(path):
    spec = importlib.util.spec_from_file_location("bootstrap_engine", path)
    engine = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(engine)
    return engine


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--session-trials", type=Path, required=True)
    parser.add_argument("--bootstrap-engine", type=Path, required=True)
    parser.add_argument("--input-provenance", type=Path, action="append", default=[],
                        help="optional JSON export/equality/filter receipts to hash and preserve")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--n-boot", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    engine = load_engine(args.bootstrap_engine)
    if args.out.exists() and any(args.out.iterdir()):
        raise ValueError("Output must be new or empty")
    args.out.mkdir(parents=True, exist_ok=True)
    trials = pd.read_csv(args.session_trials)
    assert set(trials.trial_type) == {"main"}
    assert not trials.is_repeat_trial.astype(str).str.lower().eq("true").any()
    assert not trials.excluded.astype(str).str.lower().eq("true").any()
    assert not trials.duplicated(["participant_uid", "stimulus"]).any()
    assert trials.groupby("participant_uid").size().eq(13).all()
    lookup = pd.read_csv(args.repo / "data/scenarios/scenario_lookup.csv")
    outcomes = pd.read_csv(args.repo / "data/scenarios/outcome_metrics.csv")
    dopt = set(lookup.loc[lookup.in_d_optimal.astype(str).str.lower().isin(
        ["true", "1", "yes"]), "preferred_label"])
    readiness = json.loads((args.snapshot / "fit_readiness.json").read_text())
    assert readiness["source_verified"]
    map_scores = pd.read_csv(args.snapshot / "map_scores.csv")
    experiments = [("pooled", trials)] + [
        (country, sub.copy()) for country, sub in trials.groupby("country")]
    summaries, contrasts, panels = [], [], []
    all_contrasts = engine.CONTRASTS + [
        (f"new_L{level}h", "new_L1h") for level in range(3, 8)]
    for policy in engine.POLICIES:
        scorepath = args.snapshot / f"model_scores_{policy}.csv"
        assert engine.sha256(scorepath) == readiness["tables"][scorepath.name]["sha256"]
        scores = pd.read_csv(scorepath)
        for panel, models, maps, provisional in engine.make_panels(map_scores, readiness, policy):
            for subset in ("all", "dopt"):
                frame = scores.merge(outcomes[["stimulus"] + engine.BASELINE],
                                     on="stimulus", validate="one_to_one")
                if maps is not None:
                    frame = frame.loc[frame["map"].isin(maps)]
                if subset == "dopt":
                    frame = frame.loc[frame.stimulus.isin(dopt)]
                frame = frame.dropna(subset=models + engine.BASELINE)
                if len(frame) < 6:
                    continue
                panel_id = f"{policy}__{panel}__{subset}"
                panels.append(dict(panel_id=panel_id, policy=policy, panel=panel,
                                   subset=subset, models=models, provisional=provisional,
                                   n_maps=frame["map"].nunique(), n_stimuli=len(frame),
                                   stimuli=frame.stimulus.tolist()))
                for country, data in experiments:
                    means = data.groupby("stimulus", as_index=False).answer.mean()
                    ep = frame.merge(means, on="stimulus", validate="one_to_one")
                    stimuli = ep.stimulus.tolist()
                    boot, n_people = engine.participant_means(
                        data, stimuli, "participant_uid", "answer", "stimulus",
                        args.n_boot, args.seed)
                    point_y = ep.answer.to_numpy(float)
                    baseline = ep[engine.BASELINE].to_numpy(float)
                    per_model = {}
                    common = dict(panel_id=panel_id, policy=policy, panel=panel,
                                  subset=subset, provisional=provisional,
                                  experiment="crosscultural_reconstructed_sessions",
                                  country=country, n_stimuli=len(ep),
                                  n_maps=int(ep["map"].nunique()), n_participants=n_people)
                    for model in models:
                        point = engine.metrics_many(point_y, ep[model], baseline)
                        draws = engine.metrics_many(boot, ep[model], baseline)
                        per_model[model] = point, draws
                        for metric in ("r", "R2_baseline", "R2_full", "delta_R2", "beta_U_AW"):
                            summaries.append(dict(
                                **common, model=model, metric=metric,
                                estimate=float(point[metric][0]),
                                n_boot=args.n_boot, seed=args.seed,
                                **engine.interval(draws[metric])))
                    for a, b in all_contrasts:
                        if a not in per_model or b not in per_model:
                            continue
                        pa, ba = per_model[a]
                        pb, bb = per_model[b]
                        for metric in ("r", "delta_R2"):
                            differences = ba[metric] - bb[metric]
                            contrasts.append(dict(
                                **common, model_a=a, model_b=b, metric=metric,
                                estimate=float(pa[metric][0] - pb[metric][0]),
                                **engine.interval(differences),
                                **engine.paired_tail(differences)))
                    print(f"{panel_id}: {country}; {n_people} sessions; {len(ep)} stimuli", flush=True)
    pd.DataFrame(summaries).to_csv(args.out / "bootstrap_summary.csv", index=False)
    pd.DataFrame(contrasts).to_csv(args.out / "paired_contrasts.csv", index=False)
    (args.out / "panels.json").write_text(json.dumps(panels, indent=2))
    manifest = dict(
        created_utc=datetime.now(timezone.utc).isoformat(),
        source_commit=readiness["source_commit"], source_verified=True,
        n_boot=args.n_boot, seed=args.seed,
        rows=len(trials), reconstructed_sessions=trials.participant_uid.nunique(),
        countries=trials.country.nunique(),
        input_files=[dict(path=str(p.resolve()), sha256=engine.sha256(p)) for p in (
            args.session_trials, args.bootstrap_engine, Path(__file__),
            args.snapshot / "fit_readiness.json", args.repo / "data/scenarios/outcome_metrics.csv")],
        input_provenance=[dict(path=str(p.resolve()), sha256=engine.sha256(p),
                               receipt=json.loads(p.read_text()))
                          for p in args.input_provenance],
        methods=dict(
            model="Joe-style OLS incremental R2, not Logan hierarchical ordinal model",
            baseline_predictors=engine.BASELINE,
            participant_resampling="Whole reconstructed sessions; pooled globally or separately within country; shared resamples across models in each panel",
            intervals="Percentile 95%; fixed maps and fixed simulation scores; participant uncertainty only",
            judgments="Main non-repeat trials only, 13 per reconstructed session; controls excluded",
            limitations="This may match the existing anonymous export exactly while still inheriting its provisional session reconstruction. All excluded flags in that export are False and do not independently verify raw comprehension/attention exclusions. Source trial-ID ties may make session membership ambiguous.",
            simulation_changes=False))
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")


if __name__ == "__main__":
    main()
