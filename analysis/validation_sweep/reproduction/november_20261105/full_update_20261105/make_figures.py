"""Refresh meeting figures with complete warm runs and completed cold ordinal CV."""
from pathlib import Path
import hashlib, json, shutil
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.ticker import FixedLocator, FuncFormatter

HERE=Path(__file__).resolve().parent;WORK=HERE.parent
OUT=HERE/'output/pdf';OUT.mkdir(parents=True,exist_ok=True)
F=HERE/'fits';fit=pd.read_csv(F/'human_fits.csv');raw=pd.read_csv(F/'outcomes.csv')
summary=pd.read_csv(F/'absolute_summary.csv').set_index('model')
pairs=pd.read_csv(F/'paired_absolute.csv').set_index('model')
WARM=['L0','H1_b1_nearest','H1_b7','H2_b7','H7_b7']
MAIN=['L0','H1_b1_nearest','H1_b1_queue']+[f'H{i}_b7' for i in range(1,8)]+['R1_b7','R2_b7']
OLD=['old_L0_n50','old_L1h_n50','old_realL1_fixed_n50']
COLORS={'L0':'#BC6720','H1_b1_nearest':'#4E93C1','H1_b1_queue':'#4E93C1',
        **{f'H{i}_b7':c for i,c in enumerate(['#4E93C1','#27669F','#2D76A8','#24658F','#205778','#1B496D','#143A65'],1)},
        'R1_b7':'#A17AC2','R2_b7':'#70418F',**{m:'#919AA3' for m in OLD}}
MARKERS={'L0':'o','H1_b1_nearest':'^','H1_b1_queue':'v',**{f'H{i}_b7':'D' for i in range(1,8)},
         'R1_b7':'s','R2_b7':'P','old_L0_n50':'o','old_L1h_n50':'D','old_realL1_fixed_n50':'s'}
LABELS={'L0':'L0','H1_b1_nearest':'L1 nearest 1','H1_b1_queue':'L1 previous 1',**{f'H{i}_b7':f'L{i}' for i in range(1,8)},
        'R1_b7':'Rollout L1','R2_b7':'Rollout L2','old_L0_n50':'Old L0','old_L1h_n50':'Old L1','old_realL1_fixed_n50':'Old rollout L1',
        'legacy_fullinfo_original':'Full-information Joe','joe_2023':'Published Joe'}
INK='#172B3A';MUTED='#536774';GRID='#DFE5E9'
plt.rcParams.update({'font.family':'Arial','font.size':12,'text.color':INK,'axes.labelcolor':INK,
    'xtick.color':MUTED,'ytick.color':MUTED,'svg.fonttype':'none','axes.unicode_minus':False,
    'axes.spines.top':False,'axes.spines.right':False})
PAGES=[];CHECKS=[]
METRICS=[('joe_univ','Universalizability','Pearson r'),('joe_moral','Joe moral judgments','Incremental R²'),
         ('logan_moral','Logan moral judgments (OLS)','Incremental R²')]
def base(m):return m.removesuffix('_T02')
def style(m):
    b=base(m);return COLORS.get(b,'#89919B'),MARKERS.get(b,'o')
def label(m,arm=False):
    b=base(m);s=LABELS.get(b,b)
    if m in summary.index and summary.loc[m,'runs_per_map']<20:s+='*'
    if arm and b not in OLD:s+=' T=.2' if m.endswith('_T02') else ' T=.0001'
    return s
def handle(m,text=None):
    c,mk=style(m)
    return Line2D([],[],color=c,marker=mk,linestyle='none',markersize=8,
        markerfacecolor=c if m.endswith('_T02') else 'white',markeredgewidth=1.4,label=text or label(m))
def setup(title,subtitle,nrows=1,ncols=3,figsize=None,bottom=.20,top=.73):
    fig,ax=plt.subplots(nrows,ncols,figsize=figsize or (18,9 if nrows==1 else 12),squeeze=False)
    fig.subplots_adjust(left=.075,right=.98,top=top,bottom=bottom,wspace=.31,hspace=.38)
    fig.suptitle(title,x=.05,y=.975,ha='left',fontsize=25,fontweight='bold')
    fig.text(.05,.92,subtitle,color=MUTED,fontsize=13)
    return fig,ax
def foot(fig,line1,line2='Whiskers: 95% joint participant and within-map run bootstrap; maps held fixed.'):
    fig.text(.05,.086,line1,fontsize=11,color=MUTED)
    fig.text(.05,.042,line2,fontsize=10.5,color=MUTED)
def save(fig,name):
    fig.canvas.draw();renderer=fig.canvas.get_renderer()
    for obj in fig.texts+fig.legends:
        b=obj.get_window_extent(renderer)
        assert b.x0>=-1 and b.y0>=-1 and b.x1<=fig.bbox.width+1 and b.y1<=fig.bbox.height+1,(name,obj)
    for ext in ['png','svg','pdf']:fig.savefig(OUT/(name+'.'+ext),dpi=175,facecolor='white')
    PAGES.append((name,OUT/(name+'.pdf')));plt.close(fig)
def axes_style(ax):
    ax.grid(axis='y',color=GRID,zorder=0);ax.set_axisbelow(True)
    ax.spines[['left','bottom']].set_color('#B7C1C9')
def interval(ax,x,row,c,mk,filled):
    mid=(row.ci_lo+row.ci_hi)/2
    ax.errorbar(x,mid,yerr=[[mid-row.ci_lo],[row.ci_hi-mid]],fmt='none',color=c,capsize=3,linewidth=1.1,zorder=2)
    ax.plot(x,row.estimate,marker=mk,markersize=8,color=c,markerfacecolor=c if filled else 'white',markeredgewidth=1.4,zorder=3)
def limits(ax,data):
    low=min(data.ci_lo.min(),data.estimate.min());hi=max(data.ci_hi.max(),data.estimate.max());span=max(hi-low,.015)
    ax.set_ylim(low-.12*span,hi+.12*span)
    CHECKS.append(dict(interval_bounds_visible=True,lo=float(low),hi=float(hi)))
def temp_legends(fig):
    fig.legend(handles=[handle(m+'_T02') for m in WARM],loc='center',bbox_to_anchor=(.51,.85),ncol=5,frameon=False,columnspacing=2.5)
    fig.legend(handles=[Line2D([],[],color=INK,marker='o',markerfacecolor='white',linestyle='none',label='T = 0.0001'),
        Line2D([],[],color=INK,marker='o',markerfacecolor=INK,linestyle='none',label='T = 0.2')],
        loc='center',bbox_to_anchor=(.51,.795),ncol=2,frameon=False,columnspacing=3)

for policy,suffix,cap in [('map_scaled4','map4','4 x line baseline'),('horizon1000','cap1000','1,000 rounds')]:
    for subsets,subname in [(['all'],'full'),(['dopt','complement'],'subsets')]:
        fig,axes=setup('Temperature and fit to human judgments','20 runs per map at both temperatures. Cap: '+cap+'.',nrows=len(subsets))
        temp_legends(fig)
        for ri,subset in enumerate(subsets):
            for j,(en,title,ylabel) in enumerate(METRICS):
                ax=axes[ri,j];d=fit[fit.subset.eq(subset)&fit.policy.eq(policy)&fit.experiment.eq(en)&fit.base_model.isin(WARM)&fit.arm.isin(['cold','warm'])]
                assert len(d)==10
                for i,m in enumerate(WARM):
                    a=d[d.model.eq(m)].iloc[0];b=d[d.model.eq(m+'_T02')].iloc[0];c,mk=style(m)
                    ax.plot([i-.10,i+.10],[a.estimate,b.estimate],color=c,alpha=.65,zorder=1)
                    interval(ax,i-.10,a,c,mk,False);interval(ax,i+.10,b,c,mk,True)
                limits(ax,d);axes_style(ax);ax.set_xticks(range(5),[LABELS[m].replace(' nearest ','\nnearest ') for m in WARM],fontsize=11)
                ax.set_xlim(-.5,4.5);ax.set_ylabel(ylabel)
                prefix={'all':'','dopt':'Selected 20 stimuli: ','complement':'Other 19 stimuli: '}[subset]
                ax.set_title(prefix+title,fontsize=13,pad=12)
        foot(fig,'All 28 maps / 39 stimuli; subset = 20 stimuli on 16 maps, other = 19 on 15 maps (3 maps shared).',
             'Whiskers: 2,000 joint participant and run bootstrap draws. Logan panel is OLS, not the ordinal model.')
        save(fig,f'01_temperature_{subname}_{suffix}')

# Compute panels retain old benchmarks and both available cold rollout models.
models=[m+'_T02' for m in WARM]+['L0','H1_b7','R1_b7','R2_b7']+OLD
for policy,suffix,cap in [('map_scaled4','map4','4 x line baseline'),('horizon1000','cap1000','1,000 rounds')]:
    fig,axes=setup('Fit versus compute time','Full stimulus set: 39 stimuli, 28 maps. Cap: '+cap+'.',top=.67)
    fig.legend(handles=[handle(m,text=label(m,True)) for m in models[:5]],loc='center',bbox_to_anchor=(.51,.85),ncol=5,frameon=False)
    fig.legend(handles=[handle(m,text=label(m,True)) for m in models[5:9]],loc='center',bbox_to_anchor=(.51,.80),ncol=4,frameon=False)
    fig.legend(handles=[handle(m) for m in OLD],loc='center',bbox_to_anchor=(.51,.75),ncol=3,frameon=False)
    for j,(en,title,ylabel) in enumerate(METRICS):
        ax=axes[0,j];d=fit[fit.subset.eq('all')&fit.policy.eq(policy)&fit.experiment.eq(en)&fit.model.isin(models)]
        for row in d.itertuples():
            c,mk=style(row.model);interval(ax,row.runtime_mean_seconds,row,c,mk,row.arm=='warm')
            if row.beta_U_AW<0 and en!='joe_univ':ax.annotate('†',(row.runtime_mean_seconds,row.estimate),xytext=(5,4),textcoords='offset points',color=c)
        ax.set_xscale('log');ax.set_xlim(d.runtime_mean_seconds.min()*.72,d.runtime_mean_seconds.max()*1.25)
        ticks=[x for x in [1,3,10,30,100,300,1000,3000,10000] if ax.get_xlim()[0]<x<ax.get_xlim()[1]]
        ax.xaxis.set_major_locator(FixedLocator(ticks));ax.xaxis.set_major_formatter(FuncFormatter(lambda x,_:f'{x:,.0f}'))
        ax.tick_params(axis='x',which='minor',bottom=False);limits(ax,d);axes_style(ax);ax.set_title(title,fontsize=14);ax.set_ylabel(ylabel)
    fig.supxlabel('Mean compute time per simulation (seconds, log scale)',y=.14,fontsize=13)
    foot(fig,'20 runs/map except new cold rollout models: 4*. Historical hardware and finish behavior differ.',
         'Whiskers: joint participant and run bootstrap. † Negative outcome coefficient. Logan here: OLS.')
    save(fig,'02_compute_'+suffix)

for policy,suffix in [('map_scaled4','map4'),('horizon1000','cap1000')]:
    fig,axes=setup('Fit versus compute time by stimulus set','20 warm runs per map; cold and historical controls retained.',nrows=2,top=.68,figsize=(18,13))
    for y,group in zip([.85,.80,.75],[models[:5],models[5:9],OLD]):
        fig.legend(handles=[handle(m,text=label(m,True)) for m in group],loc='center',bbox_to_anchor=(.51,y),ncol=len(group),frameon=False,fontsize=11)
    for i,subset in enumerate(['dopt','complement']):
        for j,(en,title,ylabel) in enumerate(METRICS):
            ax=axes[i,j];d=fit[fit.subset.eq(subset)&fit.policy.eq(policy)&fit.experiment.eq(en)&fit.model.isin(models)]
            for r in d.itertuples():
                c,mk=style(r.model);interval(ax,r.runtime_mean_seconds,r,c,mk,r.arm=='warm')
            ax.set_xscale('log');ax.set_xlim(d.runtime_mean_seconds.min()*.72,d.runtime_mean_seconds.max()*1.25)
            ticks=[v for v in [1,3,10,30,100,300,1000,3000,10000] if ax.get_xlim()[0]<v<ax.get_xlim()[1]]
            ax.xaxis.set_major_locator(FixedLocator(ticks));ax.xaxis.set_major_formatter(FuncFormatter(lambda x,_:f'{x:,.0f}'))
            ax.tick_params(axis='x',which='minor',bottom=False);limits(ax,d);axes_style(ax)
            ax.set_title(title if i==0 else '',fontsize=13)
            ax.set_ylabel(('Selected 20 stimuli\n' if i==0 else 'Other 19 stimuli\n')+ylabel if j==0 else ylabel)
    fig.supxlabel('Mean compute time per simulation in displayed maps (seconds, log scale)',y=.14,fontsize=13)
    foot(fig,'Stimulus sets share three maps. Cap: '+('4 x line baseline.' if policy=='map_scaled4' else '1,000 rounds.'),
         '* Cold rollouts: 4 runs/map; others: 20. Whiskers: joint participant/run bootstrap. Logan panel: OLS.')
    save(fig,'02_compute_subsets_'+suffix)

# All cold reasoning levels: some remain at four complete seeds per map.
fig,axes=setup('Cold campaign: all reasoning levels and old benchmarks','T = 0.0001. Full stimulus set; cap = 4 x line baseline.',top=.65)
for y,group in zip([.85,.80,.75],[MAIN[:6],MAIN[6:],OLD]):
    fig.legend(handles=[handle(m) for m in group],loc='center',bbox_to_anchor=(.51,y),ncol=len(group),frameon=False,fontsize=11)
for j,(en,title,ylabel) in enumerate(METRICS):
    ax=axes[0,j];d=fit[fit.subset.eq('all')&fit.policy.eq('map_scaled4')&fit.experiment.eq(en)&fit.model.isin(MAIN+OLD)]
    for row in d.itertuples():
        c,mk=style(row.model);interval(ax,row.runtime_mean_seconds,row,c,mk,False)
    ax.set_xscale('log');ax.set_xlim(d.runtime_mean_seconds.min()*.7,d.runtime_mean_seconds.max()*1.3)
    limits(ax,d);axes_style(ax);ax.set_title(title);ax.set_ylabel(ylabel)
fig.supxlabel('Mean compute time per simulation (seconds, log scale)',y=.14,fontsize=13)
foot(fig,'* L3-L6 and new rollouts: 4 runs/map; other models: 20. Historical hardware differs.',
     'Whiskers: joint participant and run bootstrap. Ordinal Logan comparison appears separately.')
save(fig,'03_cold_all_levels_compute')

# Absolute completion, clearly separating observed noncompletion from conditional speed.
for historical in [False,True]:
    mods=['L0','H1_b7','R1_b7','R2_b7']+[m+'_T02' for m in WARM]+(OLD if historical else [])
    mods=sorted(mods,key=lambda m:summary.loc[m,'runtime_mean_seconds'])
    fig,axes=setup('Completion and timing','Warm models: all 560 runs finish. Ordered by observed compute time.',figsize=(20,10),top=.66,bottom=.29)
    axa,axb,axc=axes[0]
    for y,grp in zip([.85,.80,.75],[mods[:4],mods[4:8],mods[8:]]):
        if grp:fig.legend(handles=[handle(m,text=label(m,True)) for m in grp],loc='center',bbox_to_anchor=(.51,y),ncol=len(grp),frameon=False,fontsize=11)
    # Three disjoint map categories avoid counting shared maps twice.
    lu=pd.read_csv('/Users/lie-panis/Library/CloudStorage/Dropbox/1. Research projects/2. Ongoing/Cutting the line/1. Code - worktrees/model-validation/data/scenarios/scenario_lookup.csv')
    lu['selected']=lu.in_d_optimal.astype(str).str.lower().eq('true')
    mem=lu.groupby('map').selected.agg(['any','all'])
    categories={mp:'selected' if rr['all'] else 'both' if rr['any'] else 'other' for mp,rr in mem.iterrows()}
    for i,m in enumerate(mods):
        r=summary.loc[m];c,mk=style(m);g=raw[raw.model.eq(m)];height=0
        for cat,alpha,hatch in [('selected',1,None),('both',.65,'///'),('other',.25,None)]:
            failed=int((~g.all_finished & g['map'].map(categories).eq(cat)).sum());v=100*failed/len(g)
            axa.bar(i,v,bottom=height,color=c,alpha=alpha,edgecolor=c,hatch=hatch,width=.7);height+=v
        axa.text(i,height+.55,f'{int(r.unfinished_runs)}/{int(r.n_runs)}',rotation=45 if len(mods)>10 else 0,ha='center',fontsize=9)
        t=g[[f'agent_{k}' for k in range(1,9)]].to_numpy(int);rat=t/g.map_line_last_round.to_numpy()[:,None]
        x=np.sort(rat[(t>0)&(rat<=4.5)]);y=np.arange(1,len(x)+1)/t.size
        axb.step(np.r_[0,x,4.5],np.r_[0,y,y[-1]],where='post',color=c,ls='-' if m.endswith('_T02') else '--',alpha=.9,lw=1.7)
        p=pairs.loc[m];mid=(p.ci_lo+p.ci_hi)/2
        axc.errorbar(mid,i,xerr=[[mid-p.ci_lo],[p.ci_hi-mid]],fmt='none',color=c,capsize=3)
        axc.plot(p.difference,i,marker=mk,color=c,markerfacecolor=c if m.endswith('_T02') else 'white',ms=7)
    axa.set_title('A  Unfinished runs',loc='left',fontweight='bold');axa.set_ylabel('Percent of runs');axa.set_ylim(0,18)
    axa.set_xticks(range(len(mods)),[label(m,True) for m in mods],rotation=55,ha='right',fontsize=9)
    axa.legend(handles=[Patch(facecolor='#536774',label='Subset only'),Patch(facecolor='#A6B0B8',hatch='///',label='Both'),Patch(facecolor='#DDE3E8',label='Other only')],frameon=False,fontsize=9,loc='upper right')
    axb.set_title('B  Completion over time',loc='left',fontweight='bold');axb.set_xlim(0,4.5);axb.set_ylim(0,1.06)
    axb.axvline(4,color=MUTED,lw=.8,ls=':');axb.text(4,1.02,'4x',ha='center',color=MUTED)
    axb.set_xlabel('Completion round / last line-baseline deposit');axb.set_ylabel('Fraction of agents deposited')
    axc.set_title('C  Extra time vs L1 at the same T',loc='left',fontweight='bold')
    axc.set_yticks(range(len(mods)),[label(m,True) for m in mods],fontsize=9);axc.invert_yaxis();axc.axvline(0,color=MUTED,lw=.8)
    axc.set_xlabel('Extra rounds per agent; positive = slower')
    for ax in axes[0]:axes_style(ax)
    foot(fig,'C: only identical map/seed runs where both finish. Warm reference = warm L1; cold/old reference = cold L1.',
         '* Cold rollouts: 4 runs/map; others: 20. C whiskers: within-map run bootstrap. Solid curves = T=.2.')
    save(fig,'04_completion_with_old' if historical else '04_completion_current')

# Poster-like absolute universalization scores, retaining every observed outcome.
maps_order=raw['map'].drop_duplicates().tolist()
ms=pd.read_csv(F/'map_scores.csv')
fig,axes=setup('Absolute universalization scores by map','20 matched runs/map. Each point is a map mean; every observed outcome is included.',nrows=2,ncols=3,figsize=(19,12),top=.80,bottom=.19)
for i,m in enumerate(WARM):
    ax=axes.flat[i];d=ms[ms.policy.eq('horizon1000')&ms.model.isin([m,m+'_T02'])].pivot(index='map',columns='model',values='score')
    c,mk=style(m);lo=float(d.min().min());hi=float(d.max().max());pad=max(.2,(hi-lo)*.06)
    ax.plot([lo-pad,hi+pad],[lo-pad,hi+pad],color='#AAB5BE',lw=1)
    ax.scatter(d[m],d[m+'_T02'],color=c,marker=mk,s=35,alpha=.8)
    ax.set_xlim(lo-pad,hi+pad);ax.set_ylim(lo-pad,hi+pad);ax.set_title(LABELS[m]);ax.set_xlabel('T = .0001');ax.set_ylabel('T = .2');axes_style(ax)
axes.flat[5].axis('off');axes.flat[5].text(.02,.85,'Higher = better welfare relative to\nthe prescribed-line scenario.\n\nAbove the diagonal: T=.2 improves welfare.\n\nCap: 1,000 rounds. The following\nscoring-sensitivity page also shows map4.',transform=axes.flat[5].transAxes,va='top',fontsize=13,linespacing=1.7)
foot(fig,'Maps can produce multiple human stimuli; this panel plots each of the 28 maps once.',
     'Score = (total line-baseline deposit rounds - total simulated deposit rounds) / last line-baseline deposit.')
save(fig,'05_absolute_universalization')

fig,axes=setup('Scoring sensitivity and seed-count stability','All 39 stimuli. Nested prefixes use the first n canonical runs on every map.',ncols=2,figsize=(15,9),top=.77)
prefix=pd.read_csv(F/'seed_prefix_points.csv')
for ax,pol,title in zip(axes[0],['horizon1000','map_scaled4'],['Cap: 1,000 rounds','Cap: 4 x line baseline']):
    for m in WARM:
        for arm in ['cold','warm']:
            d=prefix[prefix.model.eq(m)&prefix.arm.eq(arm)&prefix.policy.eq(pol)].sort_values('n')
            ax.plot(d.n,d.r,color=style(m)[0],ls='-' if arm=='warm' else '--',lw=2.5 if m=='L0' else 1.2,alpha=1 if m=='L0' else .7)
    ax.set_title(title);ax.set_xlabel('Runs per map');ax.set_ylabel('Universalizability correlation (r)');ax.set_xticks([1,5,10,15,20]);axes_style(ax)
    d=prefix[prefix.policy.eq(pol)];lo,hi=d.r.min(),d.r.max();ax.set_ylim(lo-.08*(hi-lo),hi+.08*(hi-lo))
fig.legend(handles=[handle(m+'_T02') for m in WARM],loc='center',bbox_to_anchor=(.51,.85),ncol=5,frameon=False)
foot(fig,'Solid = T=.2; dashed = T=.0001. L0 emphasized. These are nested estimates, not a learning curve.',
     'No intervals on prefix curves. Main fit panels use all 20 runs and joint participant/run intervals.')
save(fig,'06_seed_count_and_scoring')

fig,axes=setup('How much does the scoring cap change the fit?','All 20 runs per map. Both successful late deposits and unfinished outcomes are capped consistently.',ncols=3,top=.73)
temp_legends(fig)
policies=['map_scaled2','map_scaled3','map_scaled4','map_scaled8','horizon1000']
for j,(en,title,ylabel) in enumerate(METRICS):
    ax=axes[0,j];d=fit[fit.subset.eq('all')&fit.experiment.eq(en)&fit.base_model.isin(WARM)&fit.arm.isin(['cold','warm'])]
    for m in WARM:
        for arm,key in [('cold',m),('warm',m+'_T02')]:
            a=d[d.model.eq(key)].set_index('policy').loc[policies]
            ax.plot(range(5),a.estimate,color=style(m)[0],ls='-' if arm=='warm' else '--',marker=style(m)[1],ms=4,lw=2 if m=='L0' else 1.2)
    limits(ax,d);axes_style(ax);ax.set_title(title);ax.set_ylabel(ylabel);ax.set_xticks(range(5),['2x','3x','4x','8x','1,000'])
    ax.set_xlabel('Scoring cap: line-baseline multiple or fixed rounds')
foot(fig,'T=.2 L0 has 75 observed individual deposits beyond 4 x the line baseline; other warm models have none.',
     'Curves show point estimates. Full bootstrap intervals for every cap are in the accompanying fit table.')
save(fig,'06_scoring_cap_sensitivity')

# Conditional softmax probabilities, not an empirical measured error fraction.
fig,axes=setup('How much action noise does temperature introduce?','Finite action values: a one-unit loss means one extra action in the navigation estimate.',ncols=2,figsize=(15,8.5),top=.78)
ts=np.linspace(.005,.6,350)
for n,c in [(1,'#27669F'),(2,'#BC6720'),(4,'#70418F')]:
    p=1/(1+n*np.exp(-1/ts));axes[0,0].plot(ts,100*p,color=c,lw=2,label=f'{n} alternatives, each 1 action worse')
for gap,c in [(1,'#27669F'),(2,'#BC6720'),(3,'#70418F')]:
    axes[0,1].plot(ts,100/(1+np.exp(gap/ts)),color=c,lw=2,label=f'Alternative {gap} action(s) worse')
for ax in axes[0]:
    ax.axvline(.2,color=MUTED,lw=1,ls='--');ax.set_xlabel('Temperature');axes_style(ax);ax.legend(frameon=False,fontsize=10)
axes[0,0].set_ylabel('Probability of choosing the unique best action (%)');axes[0,0].set_title('Best action vs several alternatives')
axes[0,1].set_ylabel('Probability of choosing the worse of two actions (%)');axes[0,1].set_title('Worse choices are exponentially suppressed')
foot(fig,'At T=.2: a 1-action-worse alternative has 0.00674 times the weight of a best action; a 2-action loss has 0.0000454 times.',
     'Equal best actions share probability. If every score is -infinity, the current policy is uniform at any positive T.')
save(fig,'07_temperature_action_probabilities')

# Actual completed ordinal CV: no warm fit is claimed.
cvsource=WORK/'logan_comparison_20261103/combined_horizon1000_all/public/model_comparison.csv'
cv=pd.read_csv(cvsource);assert cv.n_common_folds.eq(5).all()
cv.to_csv(OUT/'logan_five_fold_model_comparison.csv',index=False)
fig,axes=setup('Logan hierarchical ordinal model comparison','Five held-out participant folds: 1,932 participants, 25,116 responses. Cold models only; cap 1,000.',ncols=2,figsize=(18,10),top=.77,bottom=.22)
cvplot=cv[~cv.model.eq('H1_b7')].copy();ax=axes[0,0]
for i,r in enumerate(cvplot.itertuples()):
    c,mk=style(r.model);mid=(r.bootstrap_q025+r.bootstrap_q975)/2
    ax.errorbar(mid,i,xerr=[[mid-r.bootstrap_q025],[r.bootstrap_q975-mid]],fmt='none',color=c,capsize=3)
    ax.plot(r.delta_joint_log_predictive_density,i,marker=mk,color=c,markerfacecolor='white',ms=7)
ax.set_yticks(range(len(cvplot)),[LABELS.get(m,m) for m in cvplot.model],fontsize=10);ax.invert_yaxis();ax.axvline(0,color=MUTED,lw=1)
ax.set_xlabel('Held-out log predictive score minus L1');ax.set_title('Predictive comparison; higher = better')
ax=axes[0,1]
for r in cv.itertuples():
    if r.model not in summary.index:continue
    c,mk=style(r.model);mid=(r.bootstrap_q025+r.bootstrap_q975)/2;x=summary.loc[r.model,'runtime_mean_seconds']
    ax.errorbar(x,mid,yerr=[[mid-r.bootstrap_q025],[r.bootstrap_q975-mid]],fmt='none',color=c,capsize=3)
    ax.plot(x,r.delta_joint_log_predictive_density,marker=mk,color=c,markerfacecolor='white',ms=8)
ax.set_xscale('log');ax.axhline(0,color=MUTED,lw=1);ax.set_xlabel('Mean simulation compute time (seconds, log scale)');ax.set_ylabel('Predictive score minus L1');ax.set_title('Predictive performance versus compute')
for ax in axes[0]:axes_style(ax)
fig.text(.05,.85,'PROVISIONAL: all five folds are complete, but short-chain convergence warnings remain.',color='#9B4D19',fontweight='bold',fontsize=13)
fig.subplots_adjust(left=.16,wspace=.40)
foot(fig,'Whiskers: country-stratified participant bootstrap, conditional on fitted scores. Seed and fitting uncertainty excluded.',
     'Warm T=.2 predictors have not been fitted in this ordinal comparison. The OLS panels above include them.')
save(fig,'08_logan_five_fold_comparison')

# Correlation matrix between new warm, cold and old reference scores.
mods=['L0','H1_b7','R1_b7','R2_b7']+[m+'_T02' for m in WARM]+OLD
fig,axes=setup('How similar are the model predictions?','Correlations over the 39 stimulus scores; maps repeated according to the stimulus lookup.',ncols=2,figsize=(18,11),top=.82,bottom=.25)
cor=pd.read_csv(F/'model_correlations.csv')
for ax,policy,title in zip(axes[0],['horizon1000','map_scaled4'],['Cap: 1,000 rounds','Cap: 4 x line baseline']):
    mat=cor[cor.policy.eq(policy)].pivot(index='model_a',columns='model_b',values='r_stimuli').loc[mods,mods]
    im=ax.imshow(mat,vmin=0,vmax=1,cmap='RdBu_r')
    ax.set_xticks(range(len(mods)),[label(m,True) for m in mods],rotation=60,ha='right',fontsize=8)
    ax.set_yticks(range(len(mods)),[label(m,True) for m in mods],fontsize=8);ax.set_title(title)
    for i in range(len(mods)):
        for j in range(len(mods)):ax.text(j,i,f'{mat.iloc[i,j]:.2f}',ha='center',va='center',fontsize=6.6,color='white' if mat.iloc[i,j]>.82 or mat.iloc[i,j]<.18 else INK)
fig.colorbar(im,ax=axes.ravel().tolist(),shrink=.65,pad=.02,ticks=[0,.25,.5,.75,1])
foot(fig,'20 runs/map except cold rollout L1/L2: 4. Full correlation tables also include all cold heuristic levels.',
     'High prediction correlation limits how strongly human fits can distinguish the underlying algorithms.')
save(fig,'09_model_prediction_correlations')

# pypdf is supplied by the bundled runtime used for final packaging, not required here.
(OUT/'figure_order.json').write_text(json.dumps([dict(name=n,path=str(p)) for n,p in PAGES],indent=2)+'\n')
manifest=dict(data_manifest_sha256=hashlib.sha256((F/'manifest.json').read_bytes()).hexdigest(),
    figures=[n for n,_ in PAGES],checks=CHECKS,
    ordinal_source_sha256=hashlib.sha256(cvsource.read_bytes()).hexdigest(),
    outputs_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in OUT.iterdir() if p.suffix in ['.png','.svg','.pdf','.csv']})
(OUT/'figure_manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
print('Created',len(PAGES),'figure pages',flush=True)
