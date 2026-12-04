#!/bin/bash
#SBATCH -J IHTC_INSTANCES
#SBATCH -c 4
#SBATCH --array=1-110%22
#SBATCH -o ../output_ihtc_instances/%A_%a.out
#SBATCH --mail-user=a.d.page@lancaster.ac.uk
#SBATCH --mail-type=end
#SBATCH --exclude=blackett

# Results for all instances and all selection/acceptance configurations, our
# heuristics, tuned parameters from irace_results/.
# Each replication is split into PARTS parts so the runs can share more cores:
# array task T runs part (T-1) % PARTS + 1 of replication (T-1) // PARTS + 1,
# with seed = replication. So the array size is replications x PARTS:
# --array=1-110 with PARTS=11 is 10 replications. 110 tasks of about 12.8 h,
# 22 at a time (88 cores), take 5 waves, about 64 h.
# Cores come from -c and are part of the output folder name
# (data/solutions/4core/...), so a run with -c 1 or -c 10 doesn't overwrite it.
#
# Submit from the repo root:
#   mkdir -p ../output_ihtc_instances      (SLURM won't create it)
#   sbatch instances_slurm.sh
# Resubmitting skips jobs that already have results.

PARTS=11

cd "$SLURM_SUBMIT_DIR"

srun --cpus-per-task=$SLURM_CPUS_PER_TASK uv run run_instances.py --parts $PARTS
