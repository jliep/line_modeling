#!/usr/bin/env python3
"""Plot all ready models without concealing negative correlations or missing data."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D


def label(model):
    return {'legacy_fullinfo_original': 'Full-information Joe', 'joe': 'Published Joe',
        'old_L0_n50': 'Old L0 (50 runs)', 'old_L1h_n50': 'Old L1 (50 runs)',
        'old_L2h_n50': 'Old L2 (50 runs)', 'old_L0_matched5': 'Old L0 (matched 5)',
        'old_L1h_matched5': 'Old L1 (matched 5)', 'old_L2h_matched5': 'Old L2 (matched 5)'}.get(
            model, model.replace('new_', 'New ').replace('h', ''))


def validate_policy_alignment(panels):
    for panel in panels:
        peers = [p for p in panels if p['panel'] == panel['panel'] and
                 p['subset'] == panel['subset'] and p['policy'] != panel['policy']]
        if len(peers) != 1 or any(peers[0][key] != panel[key]
                                 for key in ['models', 'stimuli', 'maps']):
            raise ValueError('Cannot overlay failure policies with different models or stimulus/map panels')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--results', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    args = p.parse_args()
    if args.out.exists() and any(args.out.iterdir()):
        p.error('Use a new or empty output')
    args.out.mkdir(parents=True, exist_ok=True)
    data = pd.read_csv(args.results / 'bootstrap_summary.csv', keep_default_na=False)
    panels = json.loads((args.results / 'panels.json').read_text())
    manifest = json.loads((args.results / 'manifest.json').read_text())
    validate_policy_alignment(panels)
    plotted = []
    for panel in panels:
        if panel['policy'] != 'complete_case':
            continue
        models = panel['models']
        height = max(5.5, 0.36 * len(models) + 2.1)
        fig, axes = plt.subplots(1, 3, figsize=(14, height), sharey=True)
        settings = [('joe_univ', '', 'r', 'Universalizability: Pearson r'),
            ('joe_moral', '', 'delta_R2', 'US moral judgments: incremental R²'),
            ('crosscultural_reconstructed_sessions', 'pooled', 'delta_R2',
             '20-country moral judgments: incremental R²')]
        for axis, (experiment, country, metric, title) in zip(axes, settings):
            for i, model in enumerate(models):
                for policy, marker, color, offset in [
                    ('complete_case', 'o', '#376f91', -0.07),
                    ('horizon_capped', 'x', '#b96c32', 0.07)]:
                    row = data.loc[data.panel.eq(panel['panel']) & data.subset.eq(panel['subset']) &
                        data.experiment.eq(experiment) & data.country.eq(country) &
                        data.metric.eq(metric) & data.model.eq(model) & data.policy.eq(policy)]
                    if len(row) != 1:
                        raise ValueError('Expected exactly one plotted model result')
                    row = row.iloc[0]
                    point, lo, hi = [float(row[k]) for k in ['estimate', 'ci_lo', 'ci_hi']]
                    axis.hlines(i + offset, lo, hi, color=color, linewidth=1.4, alpha=.75)
                    axis.plot(point, i + offset, marker, color=color, markersize=5)
                    plotted.append(dict(row))
            axis.set_title(title, loc='left', fontsize=11)
            axis.axvline(0, color='#777777', lw=.8)
            axis.grid(axis='x', alpha=.18)
            axis.spines[['top', 'right']].set_visible(False)
            axis.set_xlabel('Pearson r' if metric == 'r' else 'Incremental R²')
        axes[0].set_yticks(range(len(models)), [label(m) for m in models])
        axes[0].invert_yaxis()
        provisional = ' — provisional common-map panel' if panel['provisional'] else ''
        fig.suptitle(f"{panel['subset']}: {panel['n_stimuli']} stimuli / {panel['n_maps']} maps{provisional}",
                     fontsize=15, y=.99)
        handles = [Line2D([], [], marker='o', ls='-', color='#376f91', label='Complete-case scores'),
                   Line2D([], [], marker='x', ls='-', color='#b96c32', label='Unfinished agents capped at recorded horizon')]
        fig.legend(handles=handles, loc='lower center', bbox_to_anchor=(.5, .075),
                   ncol=2, frameon=False)
        fig.text(.5, .012, f'Intervals: {manifest["n_boot"]:,} participant/session bootstrap draws, conditional on fixed model scores and stimuli.\n'
                 'Moral panels are OLS controlling welfare, harm and inequality; hierarchical ordinal fits are separate.',
                 ha='center', fontsize=9)
        fig.tight_layout(rect=(.01, .15, .99, .94))
        stem = panel['panel'] + '__' + panel['subset']
        for ext in ['png', 'pdf']:
            fig.savefig(args.out / (stem + '.' + ext), dpi=180, bbox_inches='tight')
        plt.close(fig)
    pd.DataFrame(plotted).to_csv(args.out / 'plotted_values.csv', index=False)
    (args.out / 'manifest.json').write_text(json.dumps(dict(
        input_sha256=hashlib.sha256((args.results / 'bootstrap_summary.csv').read_bytes()).hexdigest(),
        negative_correlations_preserved=True, intervals='Participant/session resampling only',
        hierarchical_ordinal_results=False), indent=2) + '\n')


if __name__ == '__main__':
    main()
