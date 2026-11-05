#!/bin/bash
set -euo pipefail

mode="${1:-pilot}"
repo="$HOME/line-cutting-heuristic-sweep"
launcher="${SWEEP_LAUNCHER:-$HOME/run_heuristic_sweep_20261024.sbatch}"
cd "$repo"

if [[ "$(git rev-parse HEAD)" != "$(git rev-parse '2622435^{commit}')" ]]; then
    echo 'Wrong source checkpoint: expected 2622435.' >&2
    exit 1
fi
git diff --exit-code HEAD -- src >/dev/null
mkdir -p logs
batch_size="${SWEEP_BATCH_SIZE:-25}"
runs_per_map="${SWEEP_RUNS_PER_MAP:-5}"
if [[ "$runs_per_map" != 5 && "$runs_per_map" != 10 ]]; then
    echo 'SWEEP_RUNS_PER_MAP must be 5 or 10.' >&2
    exit 1
fi
[[ -f "$launcher" ]] || { echo "Missing launcher: $launcher" >&2; exit 1; }

# Manual submissions and the feeder share this lock across login hosts.
if [[ "${LINES_SWEEP_SUBMIT_LOCKED:-0}" != 1 ]]; then
    exec python3 - "$0" "$@" <<'PY'
from pathlib import Path
import fcntl, os, subprocess, sys
script = Path(sys.argv[1]).resolve()
with (Path.cwd()/'logs/submission.lock').open('a') as lock:
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print('Submission lock busy; another helper is submitting. Try later.', file=sys.stderr)
        raise SystemExit(75)
    env = dict(os.environ, LINES_SWEEP_SUBMIT_LOCKED='1')
    raise SystemExit(subprocess.run(['bash', str(script), *sys.argv[2:]], env=env).returncode)
PY
fi

case "$mode" in
    pilot)
        models=(6 7)
        throttle="${SWEEP_CONCURRENCY:-2}"
        partition="${SWEEP_PARTITION:-mit_quicktest}"
        walltime="${SWEEP_TIME:-00:15:00}"
        ;;
    early)
        models=(0 1 2)
        throttle="${SWEEP_CONCURRENCY:-12}"
        partition="${SWEEP_PARTITION:-mit_normal}"
        walltime="${SWEEP_TIME:-02:00:00}"
        ;;
    auto)
        models=(0 1 2 3 4 5 6 7)
        throttle="${SWEEP_CONCURRENCY:-12}"
        partition="${SWEEP_PARTITION:-mit_normal}"
        walltime="${SWEEP_TIME:-02:00:00}"
        ;;
    midpilot)
        models=(3 4 5)
        throttle="${SWEEP_CONCURRENCY:-2}"
        partition="${SWEEP_PARTITION:-mit_normal}"
        walltime="${SWEEP_TIME:-02:00:00}"
        ;;
    mid|high|full)
        case "$mode" in
            mid)
                models=(3 4 5)
                pilot_models=(3 4 5)
                ;;
            high)
                models=(6 7)
                pilot_models=(6 7)
                ;;
            full)
                models=(0 1 2 3 4 5 6 7)
                pilot_models=(3 4 5 6 7)
                ;;
        esac
        throttle="${SWEEP_CONCURRENCY:-12}"
        partition="${SWEEP_PARTITION:-mit_normal}"
        walltime="${SWEEP_TIME:-02:00:00}"
        python3 - "$repo" "${pilot_models[@]}" <<'PY'
from pathlib import Path
import csv, sys
root = Path(sys.argv[1]) / 'data/simulations'
for n in map(int, sys.argv[2:]):
    for m, seed in [('no_line_1', 11235), ('yes_line_8', 51235)]:
        p = root / f'L{n}h_ghost_2622435_20261023' / f'{m}_run0/raw/{m}.csv'
        if not p.is_file():
            raise SystemExit(f'Pilot incomplete: {p}')
        with p.open() as f:
            rows = list(csv.DictReader(f))
        assert len(rows) == 1, f'Incomplete pilot CSV: {p}'
        r = rows[0]
        assert (r['map'], int(r['run']), int(r['seed'])) == (m, 1, seed)
        assert (int(r['level']), int(r['depth'])) == (n-1, 1)
        assert int(r['n_agents']) == 8 and int(r['time_max']) == 1000
        assert r['zap'].lower() == 'false' and float(r['temperature']) == 0.0001
        assert r['order'].replace(' ', '') == '[1,2,3,4,5,6,7,8]'
        assert r['stuck_patience'] == '3' and r['fallback_penalty'].lower() == 'inf'
        assert r['eval_stepcost'].lower() == 'false' and r['tiebreak'] == 'first'
        v = [int(r[f'agent_{i}']) for i in range(1, 9)]
        assert all(x == -1 or x > 0 for x in v)
        seconds = float(r['run_elapsed_seconds'])
        assert seconds > 0
        print(f'Pilot L{n} {m}: {seconds:.1f}s, finished {sum(x > 0 for x in v)}/8')
PY
        ;;
    *)
        echo 'Usage: bash submit_heuristic_sweep_20261023.sh pilot|early|midpilot|mid|high|full|auto' >&2
        exit 1
        ;;
esac

if [[ -n "${SWEEP_MODELS:-}" ]]; then
    IFS=',' read -r -a requested_models <<< "$SWEEP_MODELS"
    for requested in "${requested_models[@]}"; do
        if [[ ! "$requested" =~ ^[0-7]$ ]]; then
            echo 'SWEEP_MODELS must contain comma-separated integers 0 through 7.' >&2
            exit 1
        fi
    done
    filtered_models=()
    for n in "${models[@]}"; do
        for requested in "${requested_models[@]}"; do
            if [[ "$requested" == "$n" ]]; then
                filtered_models+=("$n")
                break
            fi
        done
    done
    models=("${filtered_models[@]}")
fi

ledger="$repo/logs/${mode}_jobids.txt"
# Query the current queue rather than looking up old, possibly expired IDs.
# Check model names across modes before selecting missing cells below.
active_names=$(squeue -h -u "$(id -un)" -o '%j')

export REPO="$repo"
export ZAP=false TEMPERATURE=0.0001 ORDER=1,2,3,4,5,6,7,8 RUN_OFFSET=0
export STUCK_PATIENCE=3 FALLBACK_PENALTY=inf EVAL_STEPCOST=false TIEBREAK=first
export TRAJECTORY_LEVEL=summary VERBOSE=false DEBUG_EVAL=false
git rev-parse HEAD > "$repo/logs/source_commit.txt"
submitted_arrays=0

write_submission_record() {
    python3 - "$repo" "$n" "$model" "$mode" "$selected_cells" "$1" "${2:-}" <<'PY'
from pathlib import Path
from datetime import datetime, timezone
import json, os, sys, tempfile
repo, n, model, mode, cells, status, jobid = sys.argv[1:]
repo = Path(repo)
record = dict(status=status, model=int(n), model_name=model, mode=mode,
              cells=list(map(int, cells.split(','))), jobid=jobid or None,
              submitted_at=datetime.now(timezone.utc).isoformat(),
              source_commit='2622435', tag=f'{model}_ghost_2622435_20261023',
              cell_schema='five_run_blocks_v1', target_runs_per_map=int(os.environ.get('SWEEP_RUNS_PER_MAP','5')))
def atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=path.name+'.', dir=path.parent)
    with os.fdopen(fd, 'w') as f:
        json.dump(value, f, indent=2)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)
atomic(repo/'logs/submission_intent.json', record)
if status == 'accepted':
    with (repo/'logs/submitted_cells.jsonl').open('a') as f:
        f.write(json.dumps(record)+'\n')
        f.flush()
        os.fsync(f.fileno())
    if os.environ.get('SWEEP_RECEIPT_PATH'):
        atomic(Path(os.environ['SWEEP_RECEIPT_PATH']), record)
PY
}

for n in "${models[@]}"; do
    if (( n == 0 )); then
        model=L0
        export LEVEL=0 DEPTH=0
    else
        model="L${n}h"
        export LEVEL=$((n-1)) DEPTH=1
    fi
    export TAG="${model}_ghost_2622435_20261023"
    model_active=false
    while IFS= read -r active_name; do
        case "$active_name" in
            "$model"-pilot|"$model"-early|"$model"-midpilot|"$model"-mid|"$model"-high|"$model"-full|"$model"-auto)
                model_active=true
                ;;
        esac
    done <<< "$active_names"
    if [[ "$model_active" == true ]]; then
        echo "$model: already queued or running; skipped."
        continue
    fi
    selected_cells=$(python3 - "$repo" "$n" "$mode" "$batch_size" "$runs_per_map" <<'PY'
from pathlib import Path
import csv, io, math, re, sys
repo, n, mode, limit, target = Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3], int(sys.argv[4]), int(sys.argv[5])
if not 1 <= limit <= 140:
    raise SystemExit('SWEEP_BATCH_SIZE must be an integer from 1 through 140.')
block = re.search(r'const CANONICAL_MAP_FILES = \[(.*?)\n\]', (repo/'src/main.jl').read_text(), re.S)
assert block, 'Cannot find canonical maps.'
maps = [Path(f).stem for f in re.findall(r'"([^"\n]+\.pddl)"', block.group(1))]
assert len(maps) == 28 and len(set(maps)) == 28
name = 'L0' if n == 0 else f'L{n}h'
def decode(cell):
    block, within = divmod(cell, 140)
    return within//5, within%5 + 5*block
def valid_csv(model_n, cell):
    model_name = 'L0' if model_n == 0 else f'L{model_n}h'
    mi, r = decode(cell)
    m = maps[mi]
    p = repo/'data/simulations'/f'{model_name}_ghost_2622435_20261023'/f'{m}_run{r}/raw/{m}.csv'
    if not p.is_file():
        return False
    try:
        content = p.read_text()
        rows = list(csv.DictReader(io.StringIO(content)))
        if not rows and content.count('\n') < 2:
            return False
        assert len(rows) == 1, 'expected one complete result row'
        row = rows[0]
        assert (row['map'], int(row['run']), int(row['seed'])) == (m, r+1, 1234+10000*(mi+1)+r+1)
        assert (int(row['level']), int(row['depth'])) == (max(model_n-1,0), 0 if model_n == 0 else 1)
        assert int(row['n_agents']) == 8 and int(row['time_max']) == 1000
        assert row['zap'].lower() == 'false' and float(row['temperature']) == .0001
        assert row['order'].replace(' ', '') == '[1,2,3,4,5,6,7,8]'
        assert row['stuck_patience'] == '3' and row['fallback_penalty'].lower() == 'inf'
        assert row['eval_stepcost'].lower() == 'false' and row['tiebreak'] == 'first'
        vector = [int(row[f'agent_{i}']) for i in range(1,9)]
        assert all(x == -1 or x > 0 for x in vector), 'invalid deposit round'
        elapsed = float(row['run_elapsed_seconds'])
        assert math.isfinite(elapsed) and elapsed > 0
    except (AssertionError, KeyError, ValueError, OSError, csv.Error) as exc:
        raise SystemExit(f'Invalid existing CSV; inspect before resubmitting: {p}: {exc}')
    return True
candidates = [0, 20] if mode in ('pilot', 'midpilot') else list(range(140))
if target == 10 and mode not in ('pilot', 'midpilot'):
    # Strict first-five gate across every model; valid-1 outcomes count done.
    # Extra seeds visit all28 maps before the next seed, preserving stable IDs.
    first_five_ready = all(valid_csv(mn, cell) for mn in range(8) for cell in range(140))
    if first_five_ready:
        candidates += [140 + mi*5 + r for r in range(5) for mi in range(28)]
if mode == 'auto' and n >= 3:
    pilot_ready = True
    for pilot in (0, 20):
        pm = maps[pilot//5]
        pp = repo/'data/simulations'/f'{name}_ghost_2622435_20261023'/f'{pm}_run0/raw/{pm}.csv'
        if not pp.is_file():
            pilot_ready = False
            continue
        with pp.open() as f:
            prows = list(csv.DictReader(f))
        required = ['run_elapsed_seconds'] + [f'agent_{i}' for i in range(1,9)]
        if len(prows) != 1 or any(prows[0].get(k) in (None, '') for k in required):
            pilot_ready = False
    if not pilot_ready:
        candidates = [0, 20]
missing = [cell for cell in candidates if not valid_csv(n, cell)]
print(','.join(map(str, missing[:limit])))
PY
    )
    if [[ -z "$selected_cells" ]]; then
        echo "$model: all requested cells already have complete results."
        continue
    fi
    IFS=',' read -r -a selected_indices <<< "$selected_cells"
    cells="${selected_cells}%${throttle}"
    submission_error=$(mktemp "$repo/logs/submit_${model}_${mode}_XXXXXX")
    write_submission_record prepared
    if job=$(sbatch --parsable --export=ALL \
        --job-name="${model}-${mode}" \
        --partition="$partition" --time="$walltime" \
        --cpus-per-task=1 --mem=16G --array="$cells" \
        --chdir="$repo" \
        --output="$repo/logs/%x_%A_%a.out" \
        --error="$repo/logs/%x_%A_%a.err" \
        "$launcher" 2>"$submission_error"); then
        :
    else
        status=$?
        cat "$submission_error" >&2
        if rg -q 'QOSMaxSubmitJobPerUserLimit|AssocMaxSubmitJobLimit|MaxSubmitJob' "$submission_error" 2>/dev/null || grep -qE 'QOSMaxSubmitJobPerUserLimit|AssocMaxSubmitJobLimit|MaxSubmitJob' "$submission_error"; then
            write_submission_record qos_rejected
            echo "$model: this array was rejected. $submitted_arrays array(s) accepted earlier in this invocation remain submitted." >&2
            echo 'Wait for queued jobs to finish, then rerun this stage. A smaller SWEEP_BATCH_SIZE may fit.' >&2
        else
            write_submission_record uncertain
            echo "$model: submission acceptance is uncertain; inspect the queue before retrying." >&2
        fi
        exit "$status"
    fi
    job=${job%%;*}
    if [[ ! "$job" =~ ^[0-9]+$ ]]; then
        write_submission_record uncertain
        echo 'Could not parse accepted job ID; inspect the queue before retrying.' >&2
        exit 1
    fi
    write_submission_record accepted "$job"
    printf '%s\n' "$job" >> "$ledger"
    submitted_arrays=$((submitted_arrays+1))
    echo "$model: submitted $job (${#selected_indices[@]} cells, $partition, $walltime)"
done
