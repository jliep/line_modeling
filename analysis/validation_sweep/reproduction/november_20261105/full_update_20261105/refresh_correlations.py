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


print('Refreshed correlations on0-1scale')
