"""Read-only score validator compatible with the existing ordinal fit driver."""
from pathlib import Path
from datetime import datetime, timezone
import csv
import hashlib
import json
import math


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def validate(scores, model, subset='all', readiness_path=None):
    scores = Path(scores).resolve()
    readiness = Path(readiness_path or scores.parent/'fit_readiness.json').resolve()
    manifest_path = scores.parent/'manifest.json'
    info = json.loads(readiness.read_text())
    manifest = json.loads(manifest_path.read_text())
    if info.get('schema_version') != 'comparison_ordinal_v2':
        raise ValueError('Wrong comparison score schema')
    if sha(manifest_path) != info['snapshot_manifest_sha256']:
        raise ValueError('Comparison manifest changed')
    for path, digest in manifest['inputs_sha256'].items():
        if sha(path) != digest:
            raise ValueError('Comparison source changed: ' + path)
    for name, digest in manifest['outputs_sha256'].items():
        if sha(scores.parent/name) != digest:
            raise ValueError('Frozen comparison export changed: ' + name)
    table = info['tables'][scores.name]
    if sha(scores) != table['sha256'] or model not in table['ready_models']:
        raise ValueError('Score table changed or model is unavailable')
    with scores.open() as stream:
        rows = list(csv.DictReader(stream))
    if subset not in ('all', 'dopt'):
        raise ValueError('Unknown subset')
    names = [r['stimulus'] for r in rows]
    selected = [r['stimulus'] for r in rows if r['in_d_optimal'].lower() in ('true','1','yes')]
    if len(rows) != 39 or len(set(names)) != 39 or len(selected) != 20:
        raise ValueError('Incorrect 39/20 stimulus design')
    if any(not math.isfinite(float(r[model])) for r in rows):
        raise ValueError('Nonfinite model score')
    chosen = selected if subset == 'dopt' else names
    if len({float(r[model]) for r in rows if r['stimulus'] in chosen}) < 2:
        raise ValueError('Constant predictor')
    provenance = info['model_provenance'][model]
    receipt = dict(
        schema_version='comparison_ordinal_v2', created_utc=datetime.now(timezone.utc).isoformat(),
        analysis_checkpoint='comparison_20261103', selected_model=model,
        source_commit=provenance.get('source_commit'), selected_model_source_commit=provenance.get('source_commit'),
        selected_model_provenance=provenance, source_bundle_id=info['source_bundle_id'],
        runs_per_map=info['runs_per_map_by_model'][model], scores_path=str(scores), scores_sha256=sha(scores),
        readiness_path=str(readiness), readiness_sha256=sha(readiness), readiness_table=table,
        manifest_sha256=sha(manifest_path), adapter_sha256=sha(__file__),
        failure_policy=table['policy'], subset=subset, full_stimulus_count=39, selected_stimuli=chosen,
        scientific_model='Existing Logan hierarchical ordinal judgment model unchanged',
        comparison='Numerically stable full-data fits and separate frozen participant-grouped cross-validation')
    return rows, receipt


if __name__ == '__main__':
    import sys
    rows, receipt = validate(sys.argv[1], sys.argv[2])
    print(json.dumps(receipt, indent=2))
