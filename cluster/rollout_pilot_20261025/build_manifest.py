from pathlib import Path
import hashlib,json
HERE=Path(__file__).resolve().parent
bundle=HERE/'bundle'
files={str(p.relative_to(bundle)):hashlib.sha256(p.read_bytes()).hexdigest()
       for p in sorted(bundle.rglob('*')) if p.is_file() and p.name!='manifest.json'
       and '__pycache__' not in p.parts and not {'data','logs'}.intersection(p.relative_to(bundle).parts)}
identity=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
data={'bundle_id':identity,'sha256':files,'expected_simulations':6,'expected_slurm_tasks':6,
      'uncommitted_source':True,'comparison':'current L1 rollout; ghost vs park; prediction budget 7',
      'historical_failing_case':{'map':'new_maybe_6','csv_run':50,'run_offset':49,'seed':191284}}
(bundle/'manifest.json').write_text(json.dumps(data,indent=2)+'\n')
print(identity)
