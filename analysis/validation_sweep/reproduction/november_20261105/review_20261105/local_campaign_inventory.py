#!/usr/bin/env python3
"""Hash existing local campaign downloads; does not authenticate or change originals."""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    locations = {
        'cold': 'data/comprehensive_20261026/b6c464e189ad',
        'main-t02': 'data/temperature_main_20261103/main-t02/c4c2573bd603',
        't01-jams': 'data/temperature_main_20261103/t01-jams/8eb72fa37087',
    }
    summary = dict(created_utc=datetime.now(timezone.utc).isoformat(),
                   scope='Local downloads only; not a remote comparison or independent archive verification',
                   deletion_authorized=False, campaigns={})
    with (args.output/'local_download_sha256.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=['campaign', 'path', 'bytes', 'sha256'])
        writer.writeheader()
        for label, relative in locations.items():
            folder = args.repo/relative
            manifest = json.loads((folder/'manifest.json').read_text())
            identity = hashlib.sha256(json.dumps(manifest['sha256'], sort_keys=True).encode()).hexdigest()
            assert identity == manifest['bundle_id'], f'Manifest identity mismatch: {folder}'
            csv_count = byte_count = total_count = 0
            for path in sorted(folder.rglob('*')):
                if not path.is_file():
                    continue
                size = path.stat().st_size
                writer.writerow(dict(campaign=label, path=str(path.relative_to(args.repo)), bytes=size, sha256=sha(path)))
                total_count += 1; byte_count += size
                csv_count += path.suffix == '.csv' and 'simulations' in path.parts
            summary['campaigns'][label] = dict(bundle_id=identity, simulation_csv_files=csv_count,
                                               all_files=total_count, bytes=byte_count)
    frozen = args.repo/'cluster/comprehensive_20261026/bundle'
    manifest = json.loads((frozen/'manifest.json').read_text())
    verified, mismatches = [], []
    for relative, expected in manifest['sha256'].items():
        path = frozen/relative
        (verified if path.exists() and sha(path) == expected else mismatches).append(relative)
    assert not mismatches, mismatches
    summary['frozen_cold_source'] = dict(verified_files=len(verified), mismatches=mismatches)
    snapshot = args.repo/'data/comprehensive_20261026/b6c464e189ad/controller/all_active_status.json'
    summary['saved_status'] = json.loads(snapshot.read_text())
    summary['saved_status_sha256'] = sha(snapshot)
    (args.output/'local_inventory_summary.json').write_text(json.dumps(summary, indent=2)+'\n')
    print(json.dumps({k:v for k,v in summary.items() if k != 'saved_status'}, indent=2))


if __name__ == '__main__':
    main()
