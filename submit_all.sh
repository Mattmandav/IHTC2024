#!/bin/bash
# Submits every experiment to SLURM in the right order, never using more than
# 80 cores at once. Array throttles (%N) are set here, on the command line,
# where they override the #SBATCH --array lines, so the core budget is all in
# one place.
#
# Phase 1, tuning                                              cores   ~hours
#   irace tuning   27 tasks x 4 cores, 14 at a time               56     100
#   IMADA runs     10 tasks x 4 cores,  6 at a time               24      31
#     27 tasks take two waves whether 14 or 20 run at once, so %14 costs
#     nothing and frees 24 cores for IMADA.
#
# Phase 2, after tuning succeeds (and IMADA has ended), two lanes of 40:
#   Lane A  2-hour runs   10 tasks x 4 cores, all at once         40     188
#           then 1 core   10 tasks x 1 core, all at once          10      16
#   Lane B  main runs     10 tasks x 4 cores, all at once         40     140
#           then pools    30 tasks x 4 cores, 10 at a time        40      47
#           then 10 cores 10 tasks x 10 cores, 4 at a time        40      47
#   Peak: 40 + 40 = 80. Phase 2 takes about 233 h, so everything about
#   333 h (14 days) if the cores are free.
#
# The pools follow the main runs because their "ours" tasks reuse the main
# r_sa_ours results instead of rerunning them.
#
# Within a lane, a job starts when the one before it has ended (afterany), so
# one failed task does not stall the lane. Jobs that use tuned parameters
# need the tuning to have succeeded (afterok): if a tuning task fails, both
# lanes never start (squeue shows "DependencyNeverSatisfied"). Fix it, then
# cancel the pending jobs and run this script again.
#
# run_pools.py is read when the pools job starts, not now, so its POOLS list
# (the best selection/acceptance per move pool) can still be updated from the
# new tuning before then.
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

# Phase 1: 56 + 24 = 80 cores
irace=$(submit --array=1-27%14 irace_slurm.sh)
imada=$(submit --array=1-10%6 imada_slurm.sh)

# Phase 2 starts when tuning has succeeded and IMADA has ended
after_phase1="afterok:$irace,afterany:$imada"

# Lane A: 40 cores, then 10
long=$(submit --dependency=$after_phase1 --array=1-10 long_slurm.sh)
cores1=$(submit --dependency=afterok:$irace,afterany:$long -c 1 --array=1-10 cores_slurm.sh)

# Lane B: 40 cores throughout
instances=$(submit --dependency=$after_phase1 --array=1-10 instances_slurm.sh)
pools=$(submit --dependency=afterok:$irace,afterany:$instances --array=1-30%10 pools_slurm.sh)
cores10=$(submit --dependency=afterok:$irace,afterany:$pools -c 10 --array=1-10%4 cores_slurm.sh)

cat <<EOF
Submitted:
  Phase 1  irace tuning     $irace   (56 cores)
           IMADA runs       $imada   (24 cores)
  Lane A   2-hour runs      $long   (40 cores, after $irace and $imada)
           cores, 1 core    $cores1   (10 cores, after $long)
  Lane B   main runs        $instances   (40 cores, after $irace and $imada)
           move pools       $pools   (40 cores, after $instances)
           cores, 10 cores  $cores10   (40 cores, after $pools)
Check with: squeue -u \$USER
EOF
