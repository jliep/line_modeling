#!/usr/bin/env bash
# Run on the Mac: copy only this frozen sweep's CSVs and source receipt.
set -euo pipefail
analysis_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
analysis_repo=$(cd "$analysis_dir/../.." && pwd)
sweep_remote="${1:-julien10@orcd-login.mit.edu}"
sweep_remote_repo="${SWEEP_REMOTE_REPO:-line-cutting-heuristic-sweep}"
sweep_download="${SWEEP_DOWNLOAD_ROOT:-$analysis_repo/data/validation_sweep_2622435}"
mkdir -p "$sweep_download/simulations"
rsync -a --prune-empty-dirs \
    --include='/L0_ghost_2622435_20261023/' \
    --include='/L[1-7]h_ghost_2622435_20261023/' \
    --exclude='/*' \
    --include='*/' --include='*.csv' --exclude='*' \
    "$sweep_remote:$sweep_remote_repo/data/simulations/" \
    "$sweep_download/simulations/"
rsync -a \
    "$sweep_remote:$sweep_remote_repo/logs/source_commit.txt" \
    "$sweep_download/source_commit.txt"
printf 'Sweep CSVs and source receipt copied to: %s\n' "$sweep_download"
