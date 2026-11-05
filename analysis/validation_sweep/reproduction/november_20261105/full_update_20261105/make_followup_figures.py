from pathlib import Path
import json,hashlib
import numpy as np
import pandas as pd
source=Path(__file__).resolve().parent/'make_figures.py'
# Reuse reviewed style functions only, without rerunning the complete book.
exec(compile(source.read_text().split('for policy,suffix,cap in')[0],str(source),'exec'))
OUT=HERE/'followup_figures';OUT.mkdir(exist_ok=True);PAGES=[]
cc=pd.read_csv(HERE/'complete_case/human_fits.csv');contrasts=pd.read_csv(HERE/'complete_case/paired_contrasts.csv')
mods=['L0','H1_b1_nearest','H1_b1_queue','H1_b7','H2_b7','H7_b7']
fig,axes=setup('What changes when unfinished runs are excluded?','Cold models, all 39 stimuli and 28 maps. Entire simulations are excluded when any agent remains unfinished.',top=.78,figsize=(18,9))
for j,(en,title,ylabel) in enumerate(METRICS):
    ax=axes[0,j];allbounds=[]
    for i,m in enumerate(mods):
        for dx,mode,c,mk in [(-.17,'horizon1000','#A68062','o'),(0,'map_scaled4','#27669F','D'),(.17,'complete_case','#269477','s')]:
            d=cc if mode=='complete_case' else fit
            q=d[d.model.eq(m)&d.subset.eq('all')&d.experiment.eq(en)]
            if mode!='complete_case':q=q[q.policy.eq(mode)]
            r=q.iloc[0];interval(ax,i+dx,r,c,mk,mode=='complete_case');allbounds.append(dict(estimate=r.estimate,ci_lo=r.ci_lo,ci_hi=r.ci_hi))
    limits(ax,pd.DataFrame(allbounds));axes_style(ax);ax.set_title(title);ax.set_ylabel(ylabel)
    ax.set_xticks(range(len(mods)),[LABELS[m].replace(' nearest ','\nnearest ').replace(' previous ','\nprevious ') for m in mods],fontsize=10);ax.set_xlim(-.5,len(mods)-.5)
fig.legend(handles=[Line2D([],[],marker=mk,color=c,markerfacecolor=c if text=='Successful runs only' else 'white',ls='none',label=text)
    for mk,c,text in [('o','#A68062','All runs, cap 1,000'),('D','#27669F','All runs, map-scaled cap 4'),('s','#269477','Successful runs only')]],
    loc='center',bbox_to_anchor=(.51,.86),ncol=3,frameon=False)
foot(fig,'Complete-case results condition on each model succeeding; L0 retains 481/560 runs, L1 retains 558/560.',
     '95% joint participant/run bootstrap. No maps dropped. Undefined bootstrap draws are counted in the fit tables.')
save(fig,'10_complete_case_fit_sensitivity')

fig,axes=setup('L0 versus L1 when both complete the same simulation','Same map, same canonical seed, same successful-run inclusion for both models.',ncols=3,top=.78)
subsets=['all','dopt','complement']
for j,(en,title,ylabel) in enumerate(METRICS):
    ax=axes[0,j];d=contrasts[contrasts.model.eq('L0')&contrasts.definition.eq('same_both_successful_runs')&contrasts.experiment.eq(en)].set_index('subset').loc[subsets]
    for i,r in enumerate(d.itertuples()):
        mid=(r.ci_lo+r.ci_hi)/2;ax.errorbar(mid,i,xerr=[[mid-r.ci_lo],[r.ci_hi-mid]],fmt='none',color=COLORS['L0'],capsize=4)
        ax.plot(r.difference,i,'o',color=COLORS['L0'])
    ax.axvline(0,color=MUTED,lw=1);ax.set_title(title);ax.set_yticks(range(3),['Full 39 stimuli','Selected 20','Other 19']);ax.invert_yaxis();ax.set_xlabel('Fit difference: L0 minus L1');axes_style(ax)
foot(fig,'Positive values favor L0, conditional on both finishing. All three full-set intervals cross zero.',
     'Whiskers: joint participant and run bootstrap. This comparison does not evaluate worlds where either model fails.')
save(fig,'11_same_successful_runs_L0_vs_L1')

cf=pd.read_csv(HERE/'ordinal_followup/ordinal_coefficients_common_fold.csv')
country=pd.read_csv(HERE/'ordinal_followup/ordinal_coefficients_by_country_common_fold.csv')
folds=pd.read_csv(HERE/'ordinal_followup/ordinal_coefficient_means_each_fold.csv')
fig,axes=setup('Actual universalization coefficients in the ordinal models','One common training split: 1,539 participants, 20,007 responses. Controls unchanged. Cold models; cap 1,000.',ncols=2,figsize=(18,11),top=.78,bottom=.22)
ax=axes[0,0]
for i,r in enumerate(cf.itertuples()):
    c,mk=style(r.model);mid=(r.lo+r.hi)/2
    ax.errorbar(mid,i,xerr=[[mid-r.lo],[r.hi-mid]],fmt='none',color=c,capsize=4);ax.plot(r.mean,i,marker=mk,color=c,ms=8)
    d=folds[folds.model.eq(r.model)&folds.fold.ne(0)]
    ax.scatter(d['mean'],np.full(len(d),i+.18),color=c,marker='.',s=15,alpha=.6)
ax.set_yticks(range(len(cf)),[LABELS[m] for m in cf.model]);ax.invert_yaxis();ax.axvline(0,color=MUTED,lw=1)
ax.set_xlabel('Universalization slope per predictor SD\nEqual-country average on ordinal latent scale')
ax.set_title('Posterior means and 95% credible intervals');axes_style(ax)
models=mods;ax=axes[0,1];wide=country.pivot(index='country',columns='model',values='mean').loc[:,models]
bound=max(abs(wide.min().min()),abs(wide.max().max()));im=ax.imshow(wide,cmap='RdBu_r',vmin=-bound,vmax=bound,aspect='auto')
ax.set_yticks(range(len(wide)),wide.index,fontsize=10);ax.set_xticks(range(len(models)),[LABELS[m].replace(' nearest ','\nnearest ').replace(' previous ','\nprevious ') for m in models],fontsize=10)
ax.set_title('Country-specific slope means');fig.colorbar(im,ax=ax,shrink=.75,pad=.02,label='Latent ordinal coefficient per predictor SD')
fig.subplots_adjust(left=.13,wspace=.5)
fig.text(.05,.85,'PROVISIONAL: short-chain convergence warnings remain. Positive coefficients are not a model-ranking statistic.',color='#9B4D19',fontsize=12,fontweight='bold')
foot(fig,'Bars use fold 0 only; small dots show the other four training-fold means. Overlapping fold posteriors are not pooled.',
     'Country heatmap uses the same fold. All country means and intervals are in the companion tables.')
save(fig,'12_actual_ordinal_universalization_coefficients')

dp=pd.read_csv(HERE/'ordinal_followup/direct_predictive_contrasts.csv')
fig,axes=setup('Which ordinal predictions can we distinguish?','Direct paired comparisons on all five held-out folds: 1,932 participants and 25,116 responses.',ncols=1,figsize=(13,9.5),top=.78)
ax=axes[0,0]
for i,r in enumerate(dp.itertuples()):
    mid=(r.lo+r.hi)/2;ax.errorbar(mid,i,xerr=[[mid-r.lo],[r.hi-mid]],fmt='none',color='#27669F',capsize=4)
    ax.plot(r.delta,i,'o',color='#27669F')
ax.set_yticks(range(len(dp)),[LABELS[r.model]+' minus '+LABELS[r.reference] for r in dp.itertuples()]);ax.invert_yaxis();ax.axvline(0,color=MUTED,lw=1)
ax.set_xlabel('Difference in held-out log predictive score; positive favors the first model');axes_style(ax)
fig.subplots_adjust(left=.27,right=.96)
fig.text(.05,.85,'PROVISIONAL: intervals condition on fitted scores; sampler warnings remain.',color='#9B4D19',fontsize=12,fontweight='bold')
foot(fig,'Whiskers: country-stratified participant bootstrap. Each contrast has its own paired uncertainty.',
     'No fixed raw-score cutoff or BIC threshold applies. Fitting Monte Carlo and simulation-seed uncertainty are excluded.')
save(fig,'13_direct_Logan_predictive_contrasts')

counts=pd.read_csv(HERE/'ordinal_followup/heuristic_reasoning_call_counts.csv')
fig,axes=setup('Why deeper heuristic reasoning stays relatively cheap','Eight-agent task: a finite ordered prediction tree, with cached route values.',ncols=2,figsize=(15,9),top=.78)
axes[0,0].plot(counts.level,counts.maximum_policy_calls_per_round,marker='o',color='#27669F',lw=2)
axes[0,0].set_xlabel('Heuristic reasoning level');axes[0,0].set_ylabel('Maximum policy selections per round');axes[0,0].set_xticks(range(8));axes[0,0].set_title('Structural call count, before parking/early exits')
times=[]
for k in range(8):
    m='L0' if k==0 else f'H{k}_b7';g=raw[raw.model.eq(m)&raw.run.le(4)];assert len(g)==112
    times.append(float(g.run_elapsed_seconds.mean()))
axes[0,1].plot(range(8),times,marker='D',color='#27669F',lw=2);axes[0,1].set_xticks(range(8));axes[0,1].set_xlabel('Heuristic reasoning level')
axes[0,1].set_ylabel('Mean compute seconds per simulation');axes[0,1].set_title('Same first four seeds on all 28 maps')
for ax in axes[0]:axes_style(ax)
foot(fig,'Repeated planning queries can reuse memoized values; these are structural bounds, not measured cache-hit counts.',
     'Runtime also depends on trajectory length, hardware and how long agents remain active. Rollout branches over candidate actions.')
save(fig,'14_heuristic_complexity_and_runtime')
(OUT/'figure_order.json').write_text(json.dumps([dict(name=n,path=str(p)) for n,p in PAGES],indent=2)+'\n')
print('Followup figures:',len(PAGES))
