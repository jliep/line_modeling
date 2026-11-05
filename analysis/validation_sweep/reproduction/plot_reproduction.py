#!/usr/bin/env python3
"""Render participant and simulation uncertainty from separate analysis outputs."""
from pathlib import Path
import argparse
import json
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

LABELS = {
    'new_L0':'New L0','new_L1h':'New L1','new_L2h':'New L2',
    'old_L0_n50':'Old L0\n50 runs','old_L1h_n50':'Old L1\n50 runs',
    'old_L2h_n50':'Old L2\n50 runs',
    'legacy_fullinfo_original':'Full-information\nJoe model','joe':'Published\nJoe score',
    **{f'new_L{i}h':f'New L{i}' for i in range(3,8)},
}

def select(frame, **keys):
    selected=frame
    for key,value in keys.items():
        selected=selected.loc[selected[key].eq(value)]
    if len(selected)!=1:
        raise ValueError(f'Expected exactly one row for {keys}, got {len(selected)}')
    return selected.iloc[0]

def render(human, simulation, out, panel, models):
    fig,axes=plt.subplots(2,1,figsize=(12,8),sharex=True)
    details=[]
    settings=[('joe_univ','r','Correlation with universalizability judgments'),
              ('joe_moral','delta_R2','Extra moral-judgment variance explained (ΔR²)')]
    for axis,(experiment,metric,title) in zip(axes,settings):
        for i,model in enumerate(models):
            row=select(human,panel=panel,policy='complete_case',subset='all',
                       experiment=experiment,metric=metric,model=model)
            axis.errorbar(i-.08,row.estimate,
                          yerr=[[row.estimate-row.ci_lo],[row.ci_hi-row.estimate]],
                          fmt='o',color='#b45f22',capsize=3,ms=5,lw=1.6)
            details.append(dict(row))
            if panel=='full_ready_39' and model in ['new_L0','new_L1h','new_L2h']:
                seed=select(simulation,policy='complete_case',subset='all',
                            experiment=experiment,metric=metric,model=model)
                axis.errorbar(i+.08,seed.estimate,
                              yerr=[[seed.estimate-seed.ci_lo],[seed.ci_hi-seed.estimate]],
                              fmt='s',color='#2e6c98',capsize=3,ms=4,lw=1.6)
            if model in {'new_L0','old_L0_n50'}:
                capped=select(human,panel=panel,policy='horizon_capped',subset='all',
                              experiment=experiment,metric=metric,model=model)
                axis.plot(i,capped.estimate,'x',color='#222222',ms=8,mew=1.8)
        axis.set_title(title,loc='left',fontsize=12)
        axis.grid(axis='y',alpha=.2)
        axis.spines[['top','right']].set_visible(False)
        axis.axhline(0,color='#888888',lw=.6)
    n_stimuli=int(row.n_stimuli);n_maps=int(row.n_maps)
    title='Full comparison' if panel=='full_ready_39' else 'Provisional comparison on maps complete for every level'
    fig.suptitle(f'{title}: {n_stimuli} stimulus conditions, {n_maps} maps',fontsize=15,y=.98)
    axes[1].set_xticks(range(len(models)),[LABELS[m] for m in models],fontsize=9)
    handles=[Line2D([],[],color='#b45f22',marker='o',label='95% participant bootstrap interval'),
             Line2D([],[],color='#222222',marker='x',ls='',label='L0 models with unfinished times capped at 1,000')]
    if panel=='full_ready_39':
        handles.insert(1,Line2D([],[],color='#2e6c98',marker='s',label='95% simulation bootstrap interval (new L0–L2)'))
    fig.legend(handles=handles,loc='lower center',bbox_to_anchor=(.5,.055),ncol=1,fontsize=9,frameon=False)
    fig.text(.5,.02,'2,000 draws per analysis. The two interval types are separate, not combined. Fixed scenarios; in-sample fits.\n'
             'Unfinished runs excluded from complete-case scores: new L0 2/140; old L0 21/1,400; new L1 and L2 0/140.',
             ha='center',fontsize=9,color='#444444')
    fig.tight_layout(rect=(.015,.18,.99,.95))
    stem='full_39' if panel=='full_ready_39' else 'common_all8'
    for suffix in ['png','pdf']:
        fig.savefig(out/f'{stem}.{suffix}',dpi=180,bbox_inches='tight')
    plt.close(fig)
    return details

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--participant-results',type=Path,required=True)
    parser.add_argument('--simulation-results',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    if args.out.exists() and any(args.out.iterdir()):
        parser.error('Use a new or empty output directory')
    args.out.mkdir(parents=True,exist_ok=True)
    human=pd.read_csv(args.participant_results/'bootstrap_summary.csv')
    simulation=pd.read_csv(args.simulation_results/'seed_bootstrap_summary.csv')
    full=['new_L0','new_L1h','new_L2h','old_L0_n50','old_L1h_n50',
          'old_L2h_n50','legacy_fullinfo_original','joe']
    common=['new_L0']+[f'new_L{i}h' for i in range(1,8)]+['old_L1h_n50','legacy_fullinfo_original']
    rows=render(human,simulation,args.out,'full_ready_39',full)
    rows+=render(human,simulation,args.out,'common_complete_all8_provisional',common)
    pd.DataFrame(rows).to_csv(args.out/'plotted_values.csv',index=False)
    (args.out/'plot_inputs.json').write_text(json.dumps({
        'participant_results':str(args.participant_results.resolve()),
        'simulation_results':str(args.simulation_results.resolve()),
        'simulation_changes':False,'intervals_combined':False,
        'provisional_higher_levels':True},indent=2)+'\n')
    print(args.out.resolve())

if __name__=='__main__':
    main()
