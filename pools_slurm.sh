#!/bin/bash
#SBATCH -J IHTC_POOLS
#SBATCH -c 4
#SBATCH --array=1-30
#SBATCH -o ../output_ihtc_pools/%A_%a.out
#SBATCH --mail-user=a.d.page@lancaster.ac.uk
#SBATCH --mail-type=end
#SBATCH --exclude=blackett

# Each move pool with its best selection/acceptance pair and tuned parameters
# (ours: Random + SA, imada: Random + Improving Only, both: MCRL + R2R; set in
# run_pools.py), on all instances, 600 s per run, 4 cores.
# Tasks 1-10: ours, 11-20: imada, 21-30: both; within each, task N runs
# replication N (seed N). The ours tasks reuse the instances_slurm.sh results
# and finish almost at once. The others take about 16 hours each.
#
# Before submitting, from the repo root:
#   uv run python imada_bridge/setup.py build_ext --inplace   (once)
#   mkdir -p ../output_ihtc_pools
#   sbatch pools_slurm.sh
# Resubmitting skips instances that already have results.

cd "$SLURM_SUBMIT_DIR"

srun --cpus-per-task=$SLURM_CPUS_PER_TASK uv run run_pools.py
