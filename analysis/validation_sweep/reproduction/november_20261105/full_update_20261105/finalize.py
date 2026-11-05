from pathlib import Path
from datetime import datetime,timezone
import hashlib,json,csv,math,shutil
from pypdf import PdfReader,PdfWriter
from PIL import Image,ImageDraw
HERE=Path(__file__).resolve().parent;OUT=HERE/'output/pdf';TMP=HERE/'tmp/pdfs';TMP.mkdir(parents=True,exist_ok=True)
order=json.loads((OUT/'figure_order.json').read_text());writer=PdfWriter()
for item in order:
 p=Path(item['path']);assert len(PdfReader(p).pages)==1;writer.append(str(p),outline_item=item['name'])
# Existing explanation figures remain valid and are retained separately.
prev=HERE.parent/'meeting_preparation_20261103/output/pdf'
for folder in ['04_logan_coefficients_NOT_model_comparison','05_model_diagrams']:
 dest=OUT/folder;dest.mkdir(exist_ok=True)
 for p in (prev/folder).iterdir():
  if p.suffix in ['.pdf','.png','.svg']:shutil.copy2(p,dest/p.name)
with (OUT/'ALL_UPDATED_FIGURES.pdf').open('wb') as f:writer.write(f)
assert len(PdfReader(OUT/'ALL_UPDATED_FIGURES.pdf').pages)==17
rows=[]
for temp in [.0001,.05,.1,.2,.5]:
 for gap in [1,2,3]:
  weight=math.exp(-gap/temp)
  rows.append(dict(temperature=temp,extra_estimated_actions=gap,relative_weight=weight,
   probability_best_with_one_worse=1/(1+weight),probability_best_with_four_equally_worse=1/(1+4*weight)))
with (OUT/'temperature_probability_examples.csv').open('w',newline='') as f:
 w=csv.DictWriter(f,rows[0]);w.writeheader();w.writerows(rows)
notes='''Updated 5 November 2026: complete T=.2 follow-up

MAIN RESULTS
All five warm models have20runs x28maps=560observed simulations, all agents deposited.
L0 .721; nearest-one L1 .832; full L1 .833; L2 .845; L7 .830:
full39-stimulus universalizability correlations with map-scaled4scoring.
Warm L1-L0 paired r difference .112 [ .059,.184 ]; nearest-one vs fullL1 -.001 [-.017,.017].
Using1000rounds instead, L0 r=.659; others unchanged. This is because75warmL0
individual deposits occurred after4times the line baseline, though all finished.
No completion-time score was imputed from a different-temperature run.
Mean completion rounds/agent: L0 54.43, nearest-one45.48, L1 45.09,L2 44.64,L7 44.80.
For L0 cases finishing at both temperatures, warming increases mean rounds by2.12
(median0); warming also rescues all79observed cold failures. These are different estimands.
Warm L0 is a credible strong baseline but remains below L1 on universalizability
and Joe-style OLS fits in both judgment datasets. Warm L7 has a small positive
Logan OLS improvement over warmL1: deltaDeltaR2=.0084 [.0020,.0151]; no resolved
universalizability improvement. Do not describe every outcome as a flat plateau.

FIGURES
01: temperature comparisons, full stimulus set and subset/complement, bothcaps.
02: compute-time views with cold/old controls, full set and subsets, bothcaps.
03: all cold heuristic levels1-7, bothrollouts, L0and oldbenchmarks.
04: failures by subset-map membership, completion curves, matched extra timevsL1.
05: absolute map universalization scores at coldvswarm temperatures.
06: seedprefix sensitivity and scoring-cap sensitivity.
07: theoretical conditional action probabilities as a function oftemperature.
08: completed fivefold Logan ordinalCV with old/full-information/publishedJoe references.
09: model-prediction correlations, bothcaps.
Existing model diagrams and stable long-vs-short country coefficient diagnostic
are retained in their own subfolders. They require no change from more simulation runs.

UNCERTAINTY AND COVERAGE
Fits use2000joint participant and intact within-map run bootstrap draws.
Identical canonical seed indices are resampled together across matchedmodels/temperatures.
Maps are fixed, not resampled; stimuli on the same map share the same simulated draw.
All previously completed cold fit estimates and interval endpoints reproduced exactly.
Cold L3-L6 and new rollout models still have4complete runs/map, markedwithasterisks.
Cold L0,L1nearest1,L1previous1,L1,L2,L7and oldbenchmarksuse20runs/map.
Historical runtime hardware and post-completion conventions differ.
No missing CSV is treated as failure. Observed unfinished outcomes remain in scoring.

ORDINAL LOGAN ANALYSIS
All65cold/reference fold fits completed. The displayed comparison is no longer
onefold-only. It still has short-chain convergence warnings; ranks remain provisional.
Its intervals resample held-out participants within country conditional on fitted
scores. They exclude fitting MonteCarlo and simulation-seed uncertainty.
The warm five-model ordinal extension was started separately (25new fits), using
identical participant folds, covariates, likelihood and score scaling protocol.
Five unchanged cold L1 reference fits are reused; no duplicate reference fitting.
Warm ordinary-least-squares panels are already complete; warm ordinal predictions
are not yet part of the displayed fivefold comparison.

TEMPERATURE INTERPRETATION
Softmax probabilities are proportional to exp(Q/T). For finite shallow values,
oneunit is oneestimated action. AtT=.2, an alternative1actionworse has.006738
of a best action's weight. With just those2options, best chosen99.33%; with
onebest and4alternatives each1worse, best chosen97.38%. Twoactionsworse gets
.0000454relativeweight. These are conditional examples, not an observed global errorrate.
Ties share probability. When allvaluesare-infinity, the installed positive-T
policy is uniform regardless oftemperature; it has no informative best action.
A locallybest action can still cause collisions or cycles in the actual movingcrowd.
Recommended working noisy baseline:T=.2, with .0001retained as the near-greedy control.
This is a model choice, not an independently calibrated human parameter.
Compare .1/.2/.5 as declared sensitivity or estimate actionnoise from independent
behavior. Do not choose temperature merely to depress L0 or maximize judgmentfit.

NEXT MODELS
Strong L0 warrants testing cheaper navigation: Manhattan and boundedrouteevaluation,
under the same perception/recovery assumptions for every socialreasoninglevel.
Nearest-one L1 is an especially economical anticipatory reference.
Double rollout is a separate policy nestingdepth: H -> R[H] -> R[R[H]].
Each imagined-call depthdecreases to a declared heuristic basecase, avoidinginfinite
recursion. More future rounds alone doesnot implement rollout-aware opponents.
If every actual agentusesR[R[H]] but imaginesR[H], a levelmismatch remains.
It may fix specific documented false-departure predictions; it cannot guarantee
coordination, even with matching stochastic policies. Test the oldjamseeds and
matched successes at fixed horizon, budget andtemperature before a large sweep.
No double-rollout or navigation-model simulation source was changed by this refresh.
'''
(OUT/'START_HERE.txt').write_text(notes)
manifest=json.loads((OUT/'figure_manifest.json').read_text())
manifest.pop('output_hashes',None)
manifest.update(finalized_utc=datetime.now(timezone.utc).isoformat(),combined_pdf_pages=17,
 outputs_sha256={str(p.relative_to(OUT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in OUT.rglob('*') if p.is_file() and p.name!='figure_manifest.json'})
(OUT/'figure_manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
thumbs=[]
for item in order:
 p=OUT/(item['name']+'.png');im=Image.open(p).convert('RGB');im.thumbnail((600,370));tile=Image.new('RGB',(620,410),'white');tile.paste(im,((620-im.width)//2,18));ImageDraw.Draw(tile).text((12,390),p.stem,fill='black');thumbs.append(tile)
contact=Image.new('RGB',(620*3,410*((len(thumbs)+2)//3)),'#dce1e5')
for i,t in enumerate(thumbs):contact.paste(t,((i%3)*620,(i//3)*410))
contact.save(TMP/'final_contact.png')
print('Pack:',len(PdfReader(OUT/'ALL_UPDATED_FIGURES.pdf').pages),'pages')
