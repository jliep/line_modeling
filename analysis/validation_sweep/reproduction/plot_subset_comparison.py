#!/usr/bin/env python3
"""Plot the full stimulus set and the pre-existing D-optimal subset."""
import argparse
from pathlib import Path
import hashlib
import json
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

MODELS=['new_L0','new_L1h','new_L2h','old_L1h_n50','legacy_fullinfo_original','joe']
LABELS=['New L0','New L1','New L2','Old L1\n50 runs','Full-information\nJoe model','Published\nJoe score']

def select(frame,**keys):
    for key,value in keys.items():
        frame=frame.loc[frame[key].eq(value)]
    if len(frame)!=1:
        raise ValueError(f'Expected exactly one row, got {len(frame)}: {keys}')
    return frame.iloc[0]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--human-results',type=Path,required=True)
    p.add_argument('--crosscultural-results',type=Path,required=True)
    p.add_argument('--three-subset-results',type=Path)
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    if args.out.exists() and any(args.out.iterdir()):
        p.error('Output must be new or empty')
    args.out.mkdir(parents=True,exist_ok=True)
    human=pd.read_csv(args.human_results/'bootstrap_summary.csv')
    cross=pd.read_csv(args.crosscultural_results/'bootstrap_summary.csv')
    if args.three_subset_results:
        human=pd.read_csv(args.three_subset_results/'bootstrap_summary.csv')
        cross=human.copy()
    cross=cross.loc[cross.country.eq('pooled')]
    settings=[(human,'joe_univ','r','Universalizability judgments','Pearson r'),
              (human,'joe_moral','delta_R2','US moral judgments','Incremental R²'),
              (cross,'crosscultural_reconstructed_sessions','delta_R2',
               '20-country moral judgments','Incremental R²')]
    fig,axes=plt.subplots(1,3,figsize=(16,5.5))
    values=[]
    for axis,(data,experiment,metric,title,ylabel) in zip(axes,settings):
        series=[('all','#376f91',-.12),('dopt','#b96c32',.12)]
        if args.three_subset_results:
            series=[('all','#376f91',-.16),('dopt','#b96c32',0),('discarded','#4b8c69',.16)]
        for subset,colour,offset in series:
            for i,model in enumerate(MODELS):
                row=select(data,panel='full_ready_39',subset=subset,experiment=experiment,
                           metric=metric,policy='complete_case',model=model)
                axis.errorbar(i+offset,row.estimate,
                    yerr=[[row.estimate-row.ci_lo],[row.ci_hi-row.estimate]],
                    fmt='o',ms=4,color=colour,capsize=3,lw=1.3)
                values.append(dict(row))
                if model=='new_L0':
                    cap=select(data,panel='full_ready_39',subset=subset,experiment=experiment,
                               metric=metric,policy='horizon_capped',model=model)
                    axis.plot(i+offset,cap.estimate,'x',color=colour,ms=7,mew=1.5)
                    values.append(dict(cap))
        axis.set_title(title,fontsize=13,loc='left')
        axis.set_ylabel(ylabel,fontsize=11)
        axis.set_xticks(range(len(MODELS)),LABELS,rotation=40,ha='right',fontsize=9)
        axis.spines[['top','right']].set_visible(False)
        axis.grid(axis='y',alpha=.2)
        axis.set_ylim(bottom=-.005)
    fig.suptitle('Full set, D-optimal subset and discarded stimuli' if args.three_subset_results
                 else 'Full stimulus set versus the D-optimal subset',fontsize=17,y=.98)
    handles=[Line2D([],[],color='#376f91',marker='o',ls='',label='Full: 39 stimuli / 28 maps'),
             Line2D([],[],color='#b96c32',marker='o',ls='',label='Subset: 20 stimuli / 16 maps'),
             Line2D([],[],color='#555555',marker='x',ls='',label='L0: unfinished times capped at 1,000')]
    if args.three_subset_results:
        handles.insert(2,Line2D([],[],color='#4b8c69',marker='o',ls='',label='Discarded: 19 stimuli / 15 maps'))
    fig.legend(handles=handles,loc='lower center',bbox_to_anchor=(.5,.13),ncol=len(handles),
               frameon=False,fontsize=10)
    fig.text(.5,.035,'Dots: complete-case scores; intervals: 2,000 whole-participant bootstrap draws, conditional on estimated simulation scores.\n'
             'New L0 has 2/140 unfinished runs (14 agents); new L1 and L2 have none. Capped scores are a sensitivity analysis.\n'
             'Moral results are stimulus-level OLS controlling for welfare, harm and inequality; cross-cultural results use the existing reconstructed sessions.',
             ha='center',fontsize=9,color='#444444')
    fig.tight_layout(rect=(.01,.21,.995,.93))
    for ext in ['png','pdf']:
        fig.savefig(args.out/f'full_vs_dopt.{ext}',dpi=180,bbox_inches='tight')
    pd.DataFrame(values).to_csv(args.out/'plotted_values.csv',index=False)
    files=[args.human_results/'bootstrap_summary.csv',args.crosscultural_results/'bootstrap_summary.csv',Path(__file__)]
    if args.three_subset_results:
        files.append(args.three_subset_results/'bootstrap_summary.csv')
    (args.out/'manifest.json').write_text(json.dumps({
        'input_files':{str(f.resolve()):hashlib.sha256(f.read_bytes()).hexdigest() for f in files},
        'full_stimuli':39,'full_maps':28,'subset_stimuli':20,'subset_maps':16,
        'source_commit':'2622435','simulation_changes':False,
        'interval_scope':'Participant only; excludes simulation-seed uncertainty',
        'hierarchical_ordinal_results':False},indent=2)+'\n')
    print(args.out.resolve())

if __name__=='__main__':
    main()
