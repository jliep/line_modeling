#!/usr/bin/env bash
set -euo pipefail
repo='/Users/lie-panis/Library/CloudStorage/Dropbox/1. Research projects/2. Ongoing/Cutting the line/1. Code - worktrees/model-validation'
destination='/tmp/lines-cluster-audit-20261105'
mkdir -p "$destination"
ssh -o ConnectTimeout=20 julien10@orcd-login.mit.edu 'bash -s' \
  < "$repo/cluster/housekeeping_20261105/audit_cluster.sh" \
  | tee "$destination/inventory.partial.txt"
mv "$destination/inventory.partial.txt" "$destination/inventory.txt"
printf '\nRead-only inventory saved: %s/inventory.txt\n' "$destination"
