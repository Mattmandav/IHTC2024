#!/bin/bash
# Submits every experiment to SLURM in the right order, using job dependencies:
#
#   IMADA runs        imada_slurm.sh        starts now (needs no tuning)
#   irace tuning      irace_slurm.sh        starts now
#   main runs         instances_slurm.sh    after tuning
#   cores, 1 and 10   cores_slurm.sh        after tuning
#   2-hour runs       long_slurm.sh         after tuning
#   move pools        pools_slurm.sh        after the main runs (its "ours"
#                                           tasks reuse the main r_sa_ours
#                                           results instead of rerunning them)
#
# Dependencies use afterok: if any tuning task fails, the jobs after it never
# start (squeue shows "DependencyNeverSatisfied"). Fix the failure, then
# resubmit those jobs by hand, e.g. sbatch instances_slurm.sh.
#
# run_pools.py is read when the pools job starts, not now, so its POOLS list
# (the best selection/acceptance per move pool) can still be updated from the
# new tuning before the main runs finish.
#
# Run from the repo root on the login node:
#   bash submit_all.sh            submit everything
#   bash submit_all.sh --dry-run  print the sbatch commands only
#
# Before running (once): uv sync, build the IMADA bridge, build the IMADA
# solver (imada_solver/build.sh) and compile bin/IHTP_Validator.

set -euo pipefail
cd "$(dirname "$0")"

DRY_RUN=0
[ "${1:-}" = "--dry-run" ] && DRY_RUN=1

# Every run script skips jobs that already have a result file, so old results
# would be silently kept. Refuse to start until they are moved aside.
if [ -d data/solutions ] && [ -n "$(find data/solutions -name 'result_*.json' -print -quit)" ]; then
    echo "data/solutions already holds results, which would be skipped, not rerun."
    echo "Move them aside first, e.g.:  mv data/solutions data/solutions_old_$(date +%Y%m%d)"
    exit 1
fi

# SLURM won't create the log folders
mkdir -p ../output_ihtc_imada ../output_ihtc_irace ../output_ihtc_instances \
         ../output_ihtc_cores ../output_ihtc_long ../output_ihtc_pools

submit() {
    # usage: submit [sbatch options] script ; prints the job ID
    if [ $DRY_RUN -eq 1 ]; then
        echo "sbatch --parsable $*" >&2
        echo "JOB$RANDOM"
    else
        sbatch --parsable "$@" | cut -d';' -f1
    fi
}

imada=$(submit imada_slurm.sh)
irace=$(submit irace_slurm.sh)
instances=$(submit --dependency=afterok:$irace instances_slurm.sh)
cores1=$(submit --dependency=afterok:$irace -c 1 cores_slurm.sh)
cores10=$(submit --dependency=afterok:$irace -c 10 cores_slurm.sh)
long=$(submit --dependency=afterok:$irace long_slurm.sh)
pools=$(submit --dependency=afterok:$instances pools_slurm.sh)

cat <<EOF
Submitted:
  IMADA runs       $imada
  irace tuning     $irace
  main runs        $instances   (after $irace)
  cores, 1 core    $cores1   (after $irace)
  cores, 10 cores  $cores10   (after $irace)
  2-hour runs      $long   (after $irace)
  move pools       $pools   (after $instances)
Check with: squeue -u \$USER
EOF
