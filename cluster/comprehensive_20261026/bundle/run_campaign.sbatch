#!/usr/bin/env bash
#SBATCH --cpus-per-task=1
#SBATCH --mem=16G
set -euo pipefail
cd "${EXPERIMENT_ROOT:?Frozen bundle required}"
module load miniforge
module load julia/1.10.4
python3 experiment.py run-batch "${CAMPAIGN_BATCH:?Batch receipt required}" "${SLURM_ARRAY_TASK_ID:?Array task required}"
