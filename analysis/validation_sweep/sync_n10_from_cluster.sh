#!/usr/bin/env bash
# Copy the ten-run extension into its own local download namespace.
set -euo pipefail
analysis_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
analysis_repo=$(cd "$analysis_dir/../.." && pwd)
export SWEEP_DOWNLOAD_ROOT="${SWEEP_DOWNLOAD_ROOT:-$analysis_repo/data/validation_sweep_2622435_n10}"
exec bash "$analysis_dir/sync_from_cluster.sh" "$@"
