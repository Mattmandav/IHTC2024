#!/bin/bash
# Submits every experiment to SLURM in the right order, never using more than
# 90 cores at once. Array throttles (%N) are set here, on the command line,
# where they override the #SBATCH --array lines, so the core budget is all in
# one place.
#                                                       cores   ~hours from start
# Phase 1, tuning
#   irace tuning   27 tasks x 4 cores, 14 at a time        56     0 - 100
#   IMADA runs     10 tasks x 4 cores,  6 at a time        24     0 - 31
#     27 tasks take two waves whether 14 or 20 run at once, so %14 costs
#     nothing and frees 24 cores for IMADA.
#
# Phase 2, after all tuning succeeds (and IMADA has ended)
#   2-hour runs    10 tasks x 4 cores, all at once         40   100 - 288
#   main runs      10 tasks x 4 cores, all at once         40   100 - 240
#   1 core         10 tasks x 1 core, all at once          10   100 - 116
#   10 cores       10 tasks x 10 cores, 1 at a time        10   116 - 271  (after 1 core)
#   pools          30 tasks x 4 cores, 10 at a time        40   240 - 286  (after main runs)
#
# Peak: 56 + 24 = 80 in phase 1, 40 + 40 + 10 in phase 2, so 90.
# Everything takes about 288 h (12 days) if the cores are free; the 2-hour
# runs are the last to finish.
#
# Choose the configurations before they are needed. Each script is read when
# its job starts, not now:
#   - Our-move-pool tuning (tasks 1-9) ends with the first wave, about 50 h
#     in. Before phase 2 starts (about 100 h in), set SELECTION, ACCEPTANCE
#     in run_cores.py and run_long.py to the best pair for our move pool.
#   - Before the pools start (about 240 h in), set POOLS in run_pools.py.
#
# The pools follow the main runs because their "ours" tasks reuse the main
# results instead of rerunning them.
#
# A job that waits for another to end uses afterany, so one failed task does
# not stall the rest. Jobs that use tuned parameters need all the tuning to
# have succeeded (afterok): if a tuning task fails, those jobs never start
# (squeue shows "DependencyNeverSatisfied"). Fix it, then cancel the pending
# jobs and run this script again.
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
        echo "$RANDOM"
    else
        sbatch --parsable "$@" | cut -d';' -f1
    fi
}

# Phase 1: 56 + 24 = 80 cores
irace=$(submit --array=1-27%14 irace_slurm.sh)
imada=$(submit --array=1-10%6 imada_slurm.sh)

# Phase 2: 40 + 40 + 10 = 90 cores
after_phase1="afterok:$irace,afterany:$imada"
long=$(submit --dependency=$after_phase1 --array=1-10 long_slurm.sh)
instances=$(submit --dependency=$after_phase1 --array=1-10 instances_slurm.sh)
cores1=$(submit --dependency=$after_phase1 -c 1 --array=1-10 cores_slurm.sh)
cores10=$(submit --dependency=afterok:$irace,afterany:$cores1 -c 10 --array=1-10%1 cores_slurm.sh)
pools=$(submit --dependency=afterok:$irace,afterany:$instances --array=1-30%10 pools_slurm.sh)

echo "Submitted:"
echo "  irace tuning     $irace   (56 cores)"
echo "  IMADA runs       $imada   (24 cores)"
echo "  2-hour runs      $long   (40 cores, after all tuning)"
echo "  main runs        $instances   (40 cores, after all tuning)"
echo "  cores, 1 core    $cores1   (10 cores, after all tuning)"
echo "  cores, 10 cores  $cores10   (10 cores, after $cores1)"
echo "  move pools       $pools   (40 cores, after $instances)"
echo "Before phase 2 (about 100 h in): set SELECTION, ACCEPTANCE in run_cores.py and run_long.py."
echo "Before the pools (about 240 h in): set POOLS in run_pools.py."
echo "Check with: squeue -u \$USER"
