#!/usr/bin/env python3
from pathlib import Path
import csv
import argparse
import json
import math
import re
import sys

parser = argparse.ArgumentParser(description='Read-only progress for frozen5/10-run sweep')
parser.add_argument('--repo', type=Path, default=Path.home() / 'line-cutting-heuristic-sweep')
parser.add_argument('--runs-per-map', type=int, choices=(5,10))
parser.add_argument('--pilot', action='store_true')
parser.add_argument('--midpilot', action='store_true')
args = parser.parse_args()
repo = args.repo
target_path = repo/'logs/feeder_20261023/persistent.json'
target = args.runs_per_map or (json.loads(target_path.read_text()).get('runs_per_map',5) if target_path.exists() else 5)
source = (repo / 'src/main.jl').read_text()
block = re.search(r'const CANONICAL_MAP_FILES = \[(.*?)\n\]', source, re.S)
assert block, 'Cannot find canonical map list'
maps = [Path(f).stem for f in re.findall(r'"([^"\n]+\.pddl)"', block.group(1))]
assert len(maps) == 28 and len(set(maps)) == 28
pilot = args.pilot or args.midpilot
if args.midpilot:
    models = [3, 4, 5]
else:
    models = [6, 7] if pilot else range(8)
selected_maps = ['no_line_1', 'yes_line_8'] if pilot else maps
runs = [0] if pilot else range(target)
expected = len(selected_maps) * len(runs)
first_expected = expected if pilot else 140
extra_expected = 140 if target == 10 and not pilot else 0
errors = []

print('Complete CSVs include simulations in which agents failed to deposit.')
print(f'Target: {target} runs per map; all 8 models = {8*28*target} CSVs. First5 finish everywhere before extras launch.')
print('Model  CSVs       First5   Extra5   Runs with unfinished agents  CSV runtime range')
for n in models:
    name = 'L0' if n == 0 else f'L{n}h'
    complete = failed = first = extra = 0
    seconds = []
    for m in selected_maps:
        for r in runs:
            p = (repo / 'data/simulations' / f'{name}_ghost_2622435_20261023' /
                 f'{m}_run{r}/raw/{m}.csv')
            if not p.is_file():
                continue
            try:
                with p.open() as f:
                    rows = list(csv.DictReader(f))
                assert len(rows) == 1, 'expected one result row'
                row = rows[0]
                assert (row['map'], int(row['run'])) == (m, r+1)
                assert int(row['seed']) == 1234 + 10000*(maps.index(m)+1) + r+1
                assert int(row['level']) == max(n-1, 0)
                assert int(row['depth']) == (0 if n == 0 else 1)
                assert int(row['n_agents']) == 8 and int(row['time_max']) == 1000
                assert row['zap'].lower() == 'false'
                assert float(row['temperature']) == 0.0001
                assert row['order'].replace(' ', '') == '[1,2,3,4,5,6,7,8]'
                assert row['stuck_patience'] == '3'
                assert row['fallback_penalty'].lower() == 'inf'
                assert row['eval_stepcost'].lower() == 'false'
                assert row['tiebreak'] == 'first'
                vector = [int(row[f'agent_{i}']) for i in range(1, 9)]
                assert all(v == -1 or v > 0 for v in vector), 'invalid deposit round'
                elapsed = float(row['run_elapsed_seconds'])
                assert math.isfinite(elapsed) and elapsed > 0, 'missing/invalid runtime'
            except (AssertionError, ValueError, KeyError, OSError, csv.Error) as exc:
                errors.append(f'{p}: {exc}')
                continue
            complete += 1
            first += r < 5
            extra += r >= 5
            failed += any(v < 0 for v in vector)
            seconds.append(elapsed)
    timing = f'{min(seconds):.1f}–{max(seconds):.1f}s' if seconds else '—'
    print(f'{name:<6} {complete:3}/{expected:<5} {first:3}/{first_expected:<3}  {extra:3}/{extra_expected:<3}  {failed:>9}                     {timing}')

if errors:
    print('\nInvalid or still-incomplete CSVs:')
    for error in errors:
        print(error)
    raise SystemExit(1)
