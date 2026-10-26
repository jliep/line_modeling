#!/usr/bin/env python3
"""Build immutable, failure-explicit analysis inputs from this campaign's CSVs."""
import argparse,csv,hashlib,json,statistics,sys
from datetime import datetime,timezone
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE/'bundle'))
import campaign as C,experiment as E

def read(path):
    with path.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))

def save(path,rows,fields=None):
    rows=list(rows)
    fields=fields or list(dict.fromkeys(k for r in rows for k in r))
    with path.open('w',newline='') as f:
        w=csv.DictWriter(f,fields);w.writeheader();w.writerows(rows)

def score(times,line,horizon):
    capped=[horizon if t==-1 else min(t,horizon) for t in times]
    return (sum(line)-sum(capped))/max(line)

def run(args):
    E.verify();source=E.manifest();repo=args.repo.resolve()
    if args.out.exists() and any(args.out.iterdir()):raise ValueError('Use a new output directory')
    args.out.mkdir(parents=True,exist_ok=True)
    baseline_path=repo/'data/scenarios/completion_times.csv'
    lookup_path=repo/'data/scenarios/scenario_lookup.csv'
    baseline={r['map']:[int(r['agent_%d'%k]) for k in range(1,9)] for r in read(baseline_path) if r['condition']=='line'}
    if set(C.MAPS)-baseline.keys():raise ValueError('Line baselines missing')
    lookup=read(lookup_path)
    hashes={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in (baseline_path,lookup_path,HERE/'bundle/manifest.json')}
    rows=[];coverage=[];invalid=[];scores=[];score_lookup={}
    for ci,c in enumerate(C.CONDITIONS):
        for mi,map_name in enumerate(C.MAPS):
            available=[];errors=0
            for ri in range(args.runs_per_map):
                identifier=C.cell(ci,mi,ri)
                try:r=E.validate(identifier,args.results_root)
                except (ValueError,KeyError,OSError,csv.Error) as exc:
                    errors+=1;invalid.append(dict(condition=c['id'],map=map_name,run=ri+1,error=str(exc)));continue
                if r is None:continue
                times=[int(r['agent_%d'%k]) for k in range(1,9)]
                horizons={'horizon1000':1000,'horizon500':500,'map_scaled4':min(1000,4*max(baseline[map_name]))}
                record=dict(r,n_unfinished=sum(t==-1 for t in times),all_finished=all(t>0 for t in times))
                for policy,h in horizons.items():record['score_'+policy]=score(times,baseline[map_name],h)
                record['score_complete_case']=record['score_horizon1000'] if record['all_finished'] else ''
                rows.append(record);available.append(record)
                p=C.output_path(identifier,args.results_root);hashes[str(p)]=hashlib.sha256(p.read_bytes()).hexdigest()
            complete=len(available)==args.runs_per_map
            coverage.append(dict(condition=c['id'],map=map_name,valid=len(available),expected=args.runs_per_map,
                invalid=errors,missing=args.runs_per_map-len(available)-errors,complete_map=complete,
                runs_with_unfinished_agents=sum(not r['all_finished'] for r in available)))
            if not complete:continue
            all_times=[int(r['agent_%d'%k]) for r in available for k in range(1,9)]
            finished=[t for t in all_times if t>0]
            common=dict(condition=c['id'],map=map_name,n_runs=len(available),
                unfinished_agent_fraction=sum(t==-1 for t in all_times)/len(all_times),
                unfinished_run_fraction=sum(not r['all_finished'] for r in available)/len(available),
                time_among_finishers_normalised=statistics.mean(finished)/max(baseline[map_name]) if finished else '',
                mean_runtime_seconds=statistics.mean(float(r['run_elapsed_seconds']) for r in available))
            for policy in ('horizon1000','horizon500','map_scaled4','complete_case','median_horizon1000'):
                values=[r['score_'+('horizon1000' if policy=='median_horizon1000' else policy)] for r in available]
                values=[v for v in values if v!='']
                value=(statistics.median(values) if policy=='median_horizon1000' else statistics.mean(values)) if values else ''
                entry=dict(common,policy=policy,score=value,n_scored_runs=len(values));scores.append(entry)
                score_lookup[c['id'],map_name,policy]=value
    save(args.out/'run_outcomes.csv',rows,None if rows else ['condition_id','map','run','seed','n_unfinished','all_finished'])
    save(args.out/'coverage.csv',coverage)
    save(args.out/'invalid_inputs.csv',invalid,['condition','map','run','error'])
    save(args.out/'map_scores.csv',scores,None if scores else ['condition','map','policy','score','n_runs','n_scored_runs'])
    save(args.out/'condition_catalogue.csv',[{**c,'aliases':';'.join(c['aliases'])} for c in C.CONDITIONS])
    for policy in ('horizon1000','horizon500','map_scaled4','complete_case','median_horizon1000'):
        wide=[]
        for item in lookup:
            row=dict(stimulus=item['preferred_label'],map=item['map'],condition=item['condition'],in_d_optimal=item['in_d_optimal'])
            row.update({c['id']:score_lookup.get((c['id'],item['map'],policy),'') for c in C.CONDITIONS})
            wide.append(row)
        save(args.out/('model_scores_'+policy+'.csv'),wide)
    E.atomic(args.out/'manifest.json',dict(source_bundle_id=source['bundle_id'],target_runs_per_map=args.runs_per_map,
        valid_cells=len(rows),expected=len(C.CONDITIONS)*28*args.runs_per_map,invalid_inputs=len(invalid),
        primary_reference='H1_b7',policies=['horizon1000','horizon500','map_scaled4','complete_case','median_horizon1000'],
        complete_maps_only=True,inputs_sha256=hashes,
        warning='Blank model scores are missing coverage, never zero or behavioural failure. Comparisons must use common complete maps and report their counts.',
        historical_references='Keep previous datasets separate; merge by stimulus using their existing provenance.',
        fitting='No human fit, bootstrap, ordinal model or cross-validation is performed by this export.'))
    print('Analysis snapshot:',args.out)
    print('Validated cells: %d/%d; invalid: %d'%(len(rows),len(C.CONDITIONS)*28*args.runs_per_map,len(invalid)))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repo',type=Path,default=HERE.parents[1])
    p.add_argument('--results-root',type=Path)
    p.add_argument('--runs-per-map',type=int,choices=(5,10,20),default=5)
    p.add_argument('--out',type=Path)
    a=p.parse_args();identity=E.manifest()['bundle_id'][:12]
    a.results_root=a.results_root or a.repo/'data/comprehensive_20261026'/identity/'simulations'
    a.out=a.out or a.repo/'analysis/results/comprehensive_20261026'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    run(a)

if __name__=='__main__':main()
