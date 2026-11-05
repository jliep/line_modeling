#!/usr/bin/env bash
# Run through ssh ... 'bash -s'. Read-only: no cancellation, writes or deletion.
set -u

printf 'Lines cluster inventory (UTC): '
date -u '+%Y-%m-%dT%H:%M:%SZ'
printf 'Login host: '
hostname
printf '\nAccount jobs (may include unrelated projects)\n'
if command -v squeue >/dev/null 2>&1; then
    squeue -u "$(id -un)" -o '%.24i %.24j %.12T %.10M %R' || true
else
    printf 'squeue unavailable on this host\n'
fi

folders=(
    line-cutting-model
    line-cutting-model-baseline
    line-cutting-model-validation
    line-cutting-heuristic-sweep
    line-cutting-parking-20261025
    line-cutting-rollout-pilot-20261025
    line-cutting-rollout-jam-pilot-20261102
    line-cutting-temperature-pilot-20261102
    line-cutting-comprehensive-20261026
    line-cutting-temperature-20261103
)

printf '\nKnown project folders: sizes and receipts\n'
for folder in "${folders[@]}"; do
    project_path="$HOME/$folder"
    if [[ ! -d "$project_path" ]]; then
        printf 'Absent: %s\n' "$project_path"
        continue
    fi
    du -sh -- "$project_path" || true
    find "$project_path" -maxdepth 4 -type f \
        \( -name '*receipt*.json' -o -name '*manifest*.json' \
           -o -name '*status*.json' -o -name 'submissions.json' \
           -o -name 'SCORING_PLAN.json' \) -print 2>/dev/null | head -n 35
done

printf '\nSaved production-controller states (timestamps can be old after completion)\n'
for project_path in \
    "$HOME/line-cutting-comprehensive-20261026/bundle_b6c464e189ad" \
    "$HOME/line-cutting-temperature-20261103/main-t02/bundle_c4c2573bd603" \
    "$HOME/line-cutting-temperature-20261103/t01-jams/bundle_8eb72fa37087"; do
    if [[ -d "$project_path/logs" ]]; then
        printf '\n%s\n' "$project_path"
        find "$project_path/logs" -maxdepth 3 -type f \
            \( -name '*status*.json' -o -name '*state*.json' \) \
            -size -128k -print -exec cat {} \; 2>/dev/null
    fi
done
printf '\nInventory finished. No jobs or files were changed.\n'
