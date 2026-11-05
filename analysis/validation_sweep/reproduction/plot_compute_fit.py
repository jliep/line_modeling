#!/usr/bin/env python3
"""Plot recorded computation cost against human-judgment fit.

Simulation runtime is distinct from agent completion rounds. This script reads
an immutable meeting snapshot and never runs or changes simulations or fits.
"""
from pathlib import Path
import argparse
from datetime import datetime, timezone
import hashlib
import json
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import FixedLocator, FuncFormatter

NEW=['new_L0']+[f'new_L{i}h' for i in range(1,8)]
OLD=['old_L0_n50','old_L1h_n50','old_L2h_n50','legacy_fullinfo_original']
LABEL={**{m:f'L{i}' for i,m in enumerate(NEW)},
       'old_L0_n50':'Old L0','old_L1h_n50':'Old L1','old_L2h_n50':'Old L2',
       'legacy_fullinfo_original':'Full-info Joe'}
SETTINGS=[('joe_univ','r','Universalizability judgments','Pearson r'),
          ('joe_moral','delta_R2','US moral judgments','Incremental R²'),
          ('crosscultural_reconstructed_sessions','delta_R2',
           '20-country moral judgments','Incremental R²')]

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def one(frame,**keys):
    for key,value in keys.items():
        frame=frame.loc[frame[key].eq(value)]
    if len(frame)!=1:
        raise ValueError(f'Expected exactly one metric: {keys}, got {len(frame)}')
    return frame.iloc[0]

def timing_table(runs,maps):
    result=[]
    for model,data in runs.loc[runs['map'].isin(maps)].groupby('model',sort=False):
        x=pd.to_numeric(data.run_elapsed_seconds,errors='coerce')
        if not np.isfinite(x).all() or not (x>0).all():
            raise ValueError(f'Missing or invalid runtime: {model}')
        result.append(dict(model=model,n_runs=len(data),n_maps=data['map'].nunique(),
            mean_seconds=x.mean(),median_seconds=x.median(),total_seconds=x.sum(),
            q25_seconds=x.quantile(.25),q75_seconds=x.quantile(.75)))
    return pd.DataFrame(result).set_index('model')

def offsets(metric,model):
    level=NEW.index(model)
    by_metric={
      'r':[(0,14),(0,17),(-15,20),(45,-5),(15,-33),(38,22),(-32,-20),(-25,33)],
      'joe_moral':[(0,15),(0,18),(-15,20),(33,25),(30,-13),(38,0),(-28,-20),(-30,32)],
      'crosscultural_reconstructed_sessions':[(0,15),(0,18),(-15,22),(36,12),(30,-15),(38,-8),(-30,-20),(0,20)]}
    return by_metric[metric][level]

def render(metrics,timings,out,subset,statistic,historical,values):
    fig,axes=plt.subplots(1,3,figsize=(16,6.7))
    models=NEW+(OLD if historical else [])
    colors={m:('#c26621' if i==1 else '#2c6d91') for i,m in enumerate(NEW)}
    xcol=statistic+'_seconds'
    for ax,(experiment,metric,title,ylabel) in zip(axes,SETTINGS):
        for model in models:
            row=one(metrics,panel='full_ready_39',subset=subset,
                    experiment=experiment,metric=metric,policy='complete_case',model=model)
            x=float(timings.loc[model,xcol]);y=float(row.estimate)
            new=model in NEW
            color=colors.get(model,'#777777')
            ax.errorbar(x,y,yerr=[[y-row.ci_lo],[row.ci_hi-y]],
                fmt='o',mfc=color if new else 'white',mec=color,
                ecolor=color,elinewidth=.95,alpha=1 if new else .6,
                capsize=2.5,ms=7 if model=='new_L1h' else 5,zorder=4 if new else 2)
            offset=offsets('r' if metric=='r' else experiment,model) if new else (8,9 if model!='old_L1h_n50' else -18)
            ax.annotate(LABEL[model],(x,y),xytext=offset,textcoords='offset points',
                fontsize=10 if new else 9,color=color,
                fontweight='bold' if model=='new_L1h' else 'normal',
                ha='center' if new else 'left',
                visible=not (historical and model in NEW[3:7]),
                bbox=dict(boxstyle='round,pad=.15',fc='white',ec='none',alpha=.9),
                arrowprops=dict(arrowstyle='-',color=color,lw=.6),zorder=6)
            values.append(dict(subset=subset,statistic=statistic,historical=historical,
                model=model,experiment=experiment,metric=metric,x_seconds=x,
                y_estimate=y,y_ci_lo=float(row.ci_lo),y_ci_hi=float(row.ci_hi),
                policy='complete_case',n_runs=int(timings.loc[model,'n_runs'])))
            if model in {'new_L0','old_L0_n50'}:
                capped=one(metrics,panel='full_ready_39',subset=subset,
                    experiment=experiment,metric=metric,policy='horizon_capped',model=model)
                ax.plot(x,capped.estimate,'x',color='#272727' if new else '#777777',mew=1.7,ms=8,zorder=5)
                values.append(dict(subset=subset,statistic=statistic,historical=historical,
                    model=model,experiment=experiment,metric=metric,x_seconds=x,
                    y_estimate=float(capped.estimate),y_ci_lo=float(capped.ci_lo),
                    y_ci_hi=float(capped.ci_hi),policy='horizon_capped',
                    n_runs=int(timings.loc[model,'n_runs'])))
        ax.set_xscale('log')
        lo=timings.loc[models,xcol].min()*.68
        hi=timings.loc[models,xcol].max()*(1.5 if historical else 1.65)
        ax.set_xlim(lo,hi)
        ticks=[v for v in [20,30,50,75,100,150,200,300,500,750,1000,1500,2000,3000] if lo<=v<=hi]
        if len(ticks)>7:ticks=ticks[::2]
        ax.xaxis.set_major_locator(FixedLocator(ticks))
        ax.xaxis.set_major_formatter(FuncFormatter(lambda value,pos:f'{value:g}'))
        ax.minorticks_off()
        ax.set_xlabel(f'{statistic.capitalize()} recorded seconds / simulation (log scale)',fontsize=10)
        ax.set_title(title,loc='left',fontsize=13)
        ax.set_ylabel(ylabel,fontsize=11)
        ax.set_ylim((.15,.98) if metric=='r' else (-.004,.22 if experiment=='joe_moral' else .115))
        ax.spines[['top','right']].set_visible(False)
        ax.grid(axis='y',alpha=.2)
        ax.axvline(float(timings.loc['new_L1h',xcol]),color='#c26621',lw=.7,alpha=.2)
    nstim=39 if subset=='all' else 20
    nmap=28 if subset=='all' else 16
    fig.suptitle(f'Computation cost versus fit: {nstim} stimuli, {nmap} maps',fontsize=17,y=.98)
    handles=[Line2D([],[],ls='',marker='o',color='#c26621',label='New L1'),
             Line2D([],[],ls='',marker='o',color='#2c6d91',label='Other new models'),
             Line2D([],[],ls='',marker='x',color='#272727',label='L0: unfinished times capped at 1,000')]
    if historical:
        handles.insert(2,Line2D([],[],ls='',marker='o',mfc='white',color='#777777',label='Historical recordings (uncontrolled timing)'))
    fig.legend(handles=handles,ncol=2 if historical else 3,loc='lower center',
               bbox_to_anchor=(.5,.16),frameon=False,fontsize=10)
    note='Timing includes simulation-loop compilation and logging, and excludes process startup and map/policy initialization.\n'
    note+='Historical recordings differ in implementation and unrecorded hardware; they are not a controlled speed comparison.' if historical else 'Each new model has five runs per map; current jobs use one CPU.'
    fig.text(.5,.079,note,ha='center',fontsize=8.5,color='#444444')
    failures='Unfinished runs: new L0 2/140; old L0 21/1,400; new L1–L7 none.' if historical else 'L0 has 2/140 unfinished runs; L1–L7 have none.'
    fig.text(.5,.023,'Dots: complete-case scores; vertical bars: 95% participant-bootstrap intervals, conditional on estimated simulation scores.\n'
             'Moral panels: stimulus-level OLS controlling for welfare, harm and inequality. '+failures,
             ha='center',fontsize=8.5,color='#444444')
    fig.tight_layout(rect=(.01,.26,.99,.93),w_pad=2.5)
    stem=f'compute_vs_fit_{subset}_{statistic}'+('_historical' if historical else '')
    for ext in ['png','pdf']:
        fig.savefig(out/(stem+'.'+ext),dpi=180,bbox_inches='tight')
    plt.close(fig)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot',type=Path,required=True,help='Completed meeting output folder')
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    if args.out.exists() and any(args.out.iterdir()):parser.error('Use a new or empty output directory')
    args.out.mkdir(parents=True,exist_ok=True)
    paths=[args.snapshot/'score_snapshot/run_outcomes.csv',
           args.snapshot/'bootstrap/bootstrap_summary.csv',
           args.snapshot/'score_snapshot/stimulus_lookup.csv']
    runs,metrics,lookup=[pd.read_csv(p) for p in paths]
    metrics=metrics.loc[metrics.country.isna() | metrics.country.eq('pooled')]
    values=[];tables=[]
    for subset in ['all','dopt']:
        lu=lookup if subset=='all' else lookup.loc[lookup.in_d_optimal.astype(str).str.lower().eq('true')]
        maps=set(lu['map'])
        timings=timing_table(runs,maps)
        assert all(timings.loc[m,'n_runs']==len(maps)*5 for m in NEW)
        table=timings.reset_index();table['subset']=subset;tables.append(table)
        for statistic in ['mean','median']:
            for historical in [False,True]:
                render(metrics,timings,args.out,subset,statistic,historical,values)
    pd.concat(tables).to_csv(args.out/'runtime_summaries.csv',index=False)
    pd.DataFrame(values).to_csv(args.out/'plotted_values.csv',index=False)
    (args.out/'manifest.json').write_text(json.dumps(dict(
        created_utc=datetime.now(timezone.utc).isoformat(),snapshot=str(args.snapshot.resolve()),
        files={str(p.resolve()):sha(p) for p in paths+[Path(__file__)]},
        primary='compute_vs_fit_all_mean.pdf',x='Mean recorded simulation-loop elapsed seconds, log scale',
        subset_timing='Recomputed on the 16 distinct maps used by the 20 selected stimulus conditions',
        intervals='Participant-bootstrap only; no simulation-seed or timing-estimation uncertainty',
        historical_timing='Descriptive only: implementation/hardware not controlled',
        simulation_code_changed=False),indent=2)+'\n')
    print(args.out.resolve())

if __name__=='__main__':main()
