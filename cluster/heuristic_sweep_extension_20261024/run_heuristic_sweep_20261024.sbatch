#!/usr/bin/env bash
# New submissions only. Slurm retains its own copy for previously submitted jobs.
#SBATCH --job-name=lines-heuristic
#SBATCH --time=02:00:00
#SBATCH --partition=mit_normal
#SBATCH --cpus-per-task=1
#SBATCH --mem=16G
set -euo pipefail

REPO="${REPO:-$HOME/line-cutting-heuristic-sweep}"
cd "$REPO"
if [[ "$(git rev-parse HEAD)" != "$(git rev-parse '2622435^{commit}')" ]]; then
    echo 'Wrong source checkpoint: expected 2622435.' >&2
    exit 1
fi
git diff --exit-code HEAD -- src >/dev/null

cell="${SLURM_ARRAY_TASK_ID:?Slurm array task ID required}"
[[ "$cell" =~ ^[0-9]+$ ]] && ((cell >= 0 && cell < 280)) || {
    echo 'Array cell must be an integer from 0 through 279.' >&2; exit 1;
}
[[ "${RUN_OFFSET:-0}" == 0 ]] || {
    echo 'This launcher encodes global run in the cell ID; RUN_OFFSET must be 0.' >&2; exit 1;
}
MAPS_ARR=(no_line_1 no_line_2 no_line_3 yes_line_7 yes_line_8 yes_line_9 yes_line_10
          7esque 9esque 10esque maybe_4 maybe_5 maybe_6
          new_maybe_1 new_maybe_2 new_maybe_3 new_maybe_4 new_maybe_5 new_maybe_6
          no_line_A no_line_B no_line_C no_line_D yes_line_B yes_line_C yes_line_D yes_line_E yes_line_F)
# IDs0..139 retain their original meanings. IDs140..279 add runs5..9.
block=$((cell / 140))
within=$((cell % 140))
map_idx=$((within / 5))
run_idx=$((within % 5 + 5 * block))
map_name="${MAPS_ARR[$map_idx]}"

[[ "${TAG:-}" =~ ^(L0|L[1-7]h)_ghost_2622435_20261023$ ]] || {
    echo 'TAG must identify this frozen L0–L7 heuristic sweep.' >&2; exit 1;
}
model_name="${TAG%%_ghost_*}"
if [[ "$model_name" == L0 ]]; then
    expected_level=0; expected_depth=0
else
    expected_level=$(( ${model_name:1:1} - 1 )); expected_depth=1
fi
[[ "${LEVEL:-}" == "$expected_level" && "${DEPTH:-}" == "$expected_depth" ]] || {
    echo 'LEVEL/DEPTH disagree with TAG.' >&2; exit 1;
}

run_label="${TAG}/${map_name}_run${run_idx}"
out_csv="data/simulations/${run_label}/raw/${map_name}.csv"
mkdir -p logs/cell_locks
exec 9>"logs/cell_locks/${TAG}_${map_name}_${run_idx}.lock"
flock 9

# A complete-1 result is done. Invalid complete files require review; truncated
# files can be regenerated while this unique-cell lock is held.
python3 - "$out_csv" "$map_name" "$run_idx" "$map_idx" "$expected_level" "$expected_depth" <<'PY'
import csv, io, math, pathlib, sys
p, m = pathlib.Path(sys.argv[1]), sys.argv[2]
r, mi, level, depth = map(int, sys.argv[3:])
if not p.exists():
    raise SystemExit(0)
text = p.read_text()
rows = list(csv.DictReader(io.StringIO(text)))
if not rows and text.count('\n') < 2:
    p.unlink()
    raise SystemExit(0)
assert len(rows) == 1, f'Invalid existing result; inspect {p}'
row = rows[0]
assert (row['map'], int(row['run']), int(row['seed'])) == (m, r+1,1234+10000*(mi+1)+r+1)
assert (int(row['level']), int(row['depth'])) == (level, depth)
assert int(row['n_agents']) == 8 and int(row['time_max']) == 1000
assert row['zap'].lower() == 'false' and float(row['temperature']) == .0001
assert row['order'].replace(' ','') == '[1,2,3,4,5,6,7,8]'
assert row['stuck_patience'] == '3' and row['fallback_penalty'].lower() == 'inf'
assert row['eval_stepcost'].lower() == 'false' and row['tiebreak'] == 'first'
assert all(int(row[f'agent_{i}']) == -1 or int(row[f'agent_{i}']) > 0 for i in range(1,9))
assert math.isfinite(float(row['run_elapsed_seconds'])) and float(row['run_elapsed_seconds']) > 0
PY
if [[ -s "$out_csv" ]]; then
    echo "SKIP validated result: $out_csv"
    exit 0
fi

echo "cell=$cell map=$map_name global_run_index=$run_idx model=$model_name source=2622435"
module load julia/1.10.4
MAPS="$map_name" RUNS=1 RUN_OFFSET="$run_idx" LEVEL="$expected_level" DEPTH="$expected_depth" \
ZAP=false TEMPERATURE=0.0001 ORDER=1,2,3,4,5,6,7,8 STUCK_PATIENCE=3 \
FALLBACK_PENALTY=inf EVAL_STEPCOST=false TIEBREAK=first \
RUN_LABEL="$run_label" USE_TIMESTAMP=false TRAJECTORY_LEVEL=summary \
WRITE_SNAPSHOT=true VERBOSE=false DEBUG_EVAL=false \
julia --project=src -t 1 src/main.jl
