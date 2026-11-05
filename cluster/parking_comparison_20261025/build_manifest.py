from pathlib import Path
import hashlib, json

HERE = Path(__file__).resolve().parent
payload = HERE / ('payload' if (HERE / 'payload').is_dir() else 'bundle')
files = {str(p.relative_to(payload)): hashlib.sha256(p.read_bytes()).hexdigest()
         for p in sorted(payload.rglob('*')) if p.is_file()
         and p.name != 'manifest.json' and '__pycache__' not in p.parts
         and not {'data', 'logs'}.intersection(p.relative_to(payload).parts)}
identity = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
data = dict(bundle_id=identity, sha256=files,
            parent_reference='262243567691e7b60380750d14f901a577b4d8f9',
            uncommitted_parking_source=True,
            legacy_rule='old progressively observed prefix; corrected routes; shared parking convention',
            legacy_reference_sha256=hashlib.sha256((HERE / 'tests/legacy_reference.jl').read_bytes()).hexdigest(),
            runs_zero_based=[0,1,2,3,4], expected_simulations=562, expected_slurm_tasks=140)
(payload / 'manifest.json').write_text(json.dumps(data, indent=2) + '\n')
print(identity)
