#!/usr/bin/env bash
# Fetch existing summary logs only; never submits jobs or modifies simulations.
set -euo pipefail
audit_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
audit_repo="${SWEEP_LOCAL_REPO:-$(cd "$audit_dir/../.." && pwd)}"
audit_remote="${SWEEP_REMOTE:-julien10@orcd-login.mit.edu}"
audit_remote_repo="${SWEEP_REMOTE_REPO:-line-cutting-heuristic-sweep}"
if (( $# )); then
    audit_models=("$@")
else
    audit_models=(L1h)
fi
for audit_model in "${audit_models[@]}"; do
    case "$audit_model" in
        L0|L[1-7]h) ;;
        *) echo 'Models must be L0 or L1h through L7h.' >&2; exit 2 ;;
    esac
done
for audit_model in "${audit_models[@]}"; do
    audit_tag="${audit_model}_ghost_2622435_20261023"
    audit_destination="$audit_repo/data/validation_sweep_2622435/trajectory_logs/$audit_tag"
    mkdir -p "$audit_destination"
    rsync -a --prune-empty-dirs --include='*/' \
        --include='trajectory_*.log' --exclude='*' \
        "$audit_remote:$audit_remote_repo/data/simulations/$audit_tag/" \
        "$audit_destination/"
    printf 'Copied existing %s trajectory logs to: %s\n' "$audit_model" "$audit_destination"
done
