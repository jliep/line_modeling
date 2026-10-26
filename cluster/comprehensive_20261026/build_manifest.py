from pathlib import Path
import hashlib,json,sys
HERE=Path(__file__).resolve().parent
bundle=HERE/'bundle'
sys.path.insert(0,str(bundle))
import campaign as C
files={str(p.relative_to(bundle)):hashlib.sha256(p.read_bytes()).hexdigest()
    for p in sorted(bundle.rglob('*')) if p.is_file() and p.name!='manifest.json'
    and '__pycache__' not in p.parts and not {'data','logs'}.intersection(p.relative_to(bundle).parts)}
identity=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
data=dict(bundle_id=identity,sha256=files,conditions=C.CONDITIONS,maps=C.MAPS,
    expected_simulations=C.EXPECTED,target_runs_per_map=20,seed_phases=[5,10,20],
    source_is_uncommitted=True,reference='H1_b7',prediction_eligibility='all_present_v1',
    finish='park',temperature=.0001,stuck_patience=0,rollout_choice='boltzmann',
    navigation='exact',crowd_placement='static',occupancy_cost='inf',unreachable_policy='uniform',
    notes=['Only unique simulation conditions are run; aliases share observations and are never extra replicates.',
           'Budget-zero heuristic equals L0; budget-zero rollout is a separate endpoint shared across its two nesting levels.',
           'Missing CSVs and Slurm timeouts are unknown outcomes; horizon CSVs are valid noncompletion outcomes.',
           'All runtime source is copied once here; future development cannot alter this bundle.'])
(bundle/'manifest.json').write_text(json.dumps(data,indent=2)+'\n')
print(identity,C.EXPECTED,'simulations')
