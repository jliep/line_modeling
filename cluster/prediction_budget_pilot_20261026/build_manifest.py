from pathlib import Path
import hashlib,json
HERE=Path(__file__).resolve().parent
bundle=HERE/'bundle'
files={str(p.relative_to(bundle)):hashlib.sha256(p.read_bytes()).hexdigest()
       for p in sorted(bundle.rglob('*')) if p.is_file() and p.name!='manifest.json'
       and '__pycache__' not in p.parts and not {'data','logs'}.intersection(p.relative_to(bundle).parts)}
identity=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
data={'bundle_id':identity,'sha256':files,'expected_simulations':16,'expected_slurm_tasks':16,
      'uncommitted_source':True,'comparison':'L1 heuristic parking; nearest versus queue; budgets 0,1,2,4,7',
      'shared_endpoint_aliases':{'queue_n0':'nearest_n0','queue_n7':'nearest_n7'},
      'cases':[{'map':'no_line_2','run':1,'seed':21235},{'map':'yes_line_8','run':1,'seed':51235}]}
(bundle/'manifest.json').write_text(json.dumps(data,indent=2)+'\n')
print(identity)
