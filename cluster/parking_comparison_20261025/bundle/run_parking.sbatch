#!/usr/bin/env bash
#SBATCH --job-name=parking-comparison
#SBATCH --time=02:00:00
#SBATCH --partition=mit_normal
#SBATCH --cpus-per-task=1
#SBATCH --mem=16G
set -euo pipefail
cd "${EXPERIMENT_ROOT:?Frozen experiment folder required}"
module load miniforge
module load julia/1.10.4
python3 experiment.py run-cell "${SLURM_ARRAY_TASK_ID:?Array task required}"
