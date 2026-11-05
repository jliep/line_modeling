"""Freeze analysis choices and participant folds before campaign fitting."""
import argparse
import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

def main():
    p=argparse.ArgumentParser();p.add_argument('--sessions',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    if a.out.exists():raise ValueError('Use a new protocol directory')
    people={}
    with a.sessions.open() as f:
        for r in csv.DictReader(f):
            uid,country=r['participant_uid'],r['country']
            if uid in people and people[uid]!=country:raise ValueError('Session spans countries')
            people[uid]=country
    rows=[]
    for country in sorted(set(people.values())):
        ids=sorted((u for u,c in people.items() if c==country),
                   key=lambda u:hashlib.sha256(('20261102|'+u).encode()).hexdigest())
        rows += [dict(participant_uid=u,country=country,fold=i%5) for i,u in enumerate(ids)]
    a.out.mkdir(parents=True)
    foldfile=a.out/'participant_folds.csv'
    with foldfile.open('w',newline='') as f:
        w=csv.DictWriter(f,['participant_uid','country','fold']);w.writeheader();w.writerows(rows)
    protocol=dict(created_utc=datetime.now(timezone.utc).isoformat(),
        campaign_bundle='b6c464e189ad87fc5a3245882607358bca397f34e66a8c757ff0bd2f7cb68fe6',
        no_campaign_human_fits_inspected=True,initial_runs_per_map=5,bootstrap_draws=2000,bootstrap_seed=42,
        primary_reference='H1_b7',primary_baseline='L0',
        primary_panel='L0, H1_b7, H1 budgets1..6 x nearest/queue on common five-complete-run maps',
        other_panels='H1..H7 full budget; rollout R_b0/R1/R2; H2..H7 budget curves; exploratory pairwise matched panels',
        subset_definitions='Canonical all39, D-optimal20 and complementary19; retain only variants of covered maps',
        primary_scoring='Capped1000 agent times retaining partial successes; explicit unfinished-agent and run fractions',
        sensitivities=['cap500','min(1000,4*line_max)','median intact-run welfare','conditional complete cases','leave out map with every variant'],
        uncertainty='Joint whole-participant and intact within-map run bootstrap; paired canonical seeds across current models. Independent historical dataset draws. Published Joe score fixed.',
        inference_scope='Conditional on observed maps; exploratory multiple model contrasts without selection-adjusted claims',
        ordinal=dict(specification='Existing hierarchical ordinal model; covariates, priors, data inclusion unchanged',
            focal_models=['L0','H1_b7','H1_b1_nearest','H1_b1_queue','H2_b7','H7_b7','R1_b7','R2_b7'],
            subsets=['all','dopt'],predictive_comparison='Five-fold participant-grouped CV stratified within country',
            target='Predict all held-out responses of new participants within represented countries on the same stimuli',
            fold_assignment='Seed20261102 SHA256 ordering within country, round-robin0..4; identical across conditions and subsets',
            score='Sum held-out log predictive density, integrating over held-out participant effects drawn from fitted country/population distributions; paired score differences summarized by participant',
            leakage_checks='No held-out judgments used to infer individual effects or fit preprocessing; training-only scaling; one fold per participant across every trial and subset',
            psis='Posterior full-data fits and PSIS may be descriptive checks; no decisive ranking from unreliable PSIS',
            availability='Only compare focal models on identical covered maps. Missing focal models remain pending, not substituted using fit results.',
            status='Protocol and folds frozen; cross-validation has not been executed'),
        inputs_sha256={str(a.sessions.resolve()):hashlib.sha256(a.sessions.read_bytes()).hexdigest(),
                      str(foldfile.resolve()):hashlib.sha256(foldfile.read_bytes()).hexdigest()})
    (a.out/'analysis_protocol.json').write_text(json.dumps(protocol,indent=2)+'\n')
    print('Frozen protocol and folds:',a.out,'participants:',len(rows))

if __name__=='__main__':main()
