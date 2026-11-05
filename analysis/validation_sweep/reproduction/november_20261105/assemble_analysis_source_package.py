"""Copy a source-only November checkpoint; never reads participant rows or chains."""
from pathlib import Path
from datetime import datetime, timezone
import ast
import hashlib
import json
import shutil

WORK = Path(__file__).resolve().parents[1]
DEST = Path(__file__).resolve().parent / 'analysis_source_package'
LOGAN = Path('/Users/lie-panis/Library/CloudStorage/Dropbox/1. Research projects/2. Ongoing/Cutting the line/1. Code - worktrees/logan-line-cutting')
DEST.mkdir(parents=True, exist_ok=True)
entries = []

def copy(source, relative, role):
    source = Path(source)
    target = DEST / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    entries.append(dict(path=str(relative), original_path=str(source), role=role,
                        size_bytes=target.stat().st_size,
                        sha256=hashlib.sha256(target.read_bytes()).hexdigest()))

for dirname in ['full_update_20261105', 'logan_comparison_20261103']:
    for source in sorted((WORK / dirname).glob('*.py')):
        copy(source, Path(dirname) / source.name, 'analysis source or synthetic test')
copy(WORK/'full_update_20261105/interactive_check.js', Path('full_update_20261105/interactive_check.js'), 'interactive figure source; external HTML and data required')
for name in ['analyze.py', 'test_analyze.py', 'freeze_protocol.py']:
    copy(WORK/'comprehensive_analysis_20261102'/name, Path('comprehensive_analysis_20261102')/name, 'shared November dependency')
copy(WORK/'completed_focus_20261103/data/build_expanded.py', Path('completed_focus_20261103/data/build_expanded.py'), 'shared November dependency')
for dirname in ['logan_comparison_20261103/inputs', 'full_update_20261105/ordinal_inputs']:
    for filename in ['analysis_protocol.json', 'manifest.json', 'fit_readiness.json']:
        copy(WORK/dirname/filename, Path('provenance')/dirname/filename, 'immutable input metadata; private CSVs intentionally excluded')
for dirname in ['logan_comparison_20261103/primary_horizon1000_all_v2',
                'logan_comparison_20261103/reference_horizon1000_all_v2',
                'logan_comparison_20261103/combined_horizon1000_all',
                'full_update_20261105/ordinal_warm_cap1000_all']:
    copy(WORK/dirname/'queue_config.json', Path('provenance')/dirname/'queue_config.json', 'completed-fit configuration snapshot; do not execute in place')
for filename in ['pyproject.toml', 'uv.lock', 'src/line_cutting/models/ordinal.py', 'src/line_cutting/models/util.py']:
    copy(LOGAN/filename, Path('external_logan_snapshot')/filename, 'external Logan dependency snapshot; not a complete installation')
copy(Path(__file__), Path('assemble_analysis_source_package.py'), 'package assembly source; expects original WORK layout')

# Parse without generating bytecode or importing drivers with side effects.
for source in DEST.rglob('*.py'):
    ast.parse(source.read_text(), filename=str(source))
manifest = dict(schema_version='november_source_checkpoint_v1',
                created_utc=datetime.now(timezone.utc).isoformat(),
                package_scope='Source/configuration/protocol metadata only; no participant CSVs, person-level predictive scores, fitted chains, or scientific result tables.',
                suggested_repository_destination='analysis/validation_sweep/reproduction/november_20261105',
                external_logan_head='45e3bed40e052d649964c952710ebcd64b4352ca',
                entries=entries)
(DEST/'SOURCE_MANIFEST.json').write_text(json.dumps(manifest, indent=2)+'\n')
print(json.dumps(dict(package=str(DEST), copied_files=len(entries), copied_bytes=sum(x['size_bytes'] for x in entries)), indent=2))
