#!/bin/bash
# Submits every experiment to SLURM in three phases, never using more than 90
# cores at once. Array throttles (%N) are set here, on the command line, where
# they override the #SBATCH --array lines, so the core budget is all in one
# place.
#                                                         cores   ~hours from start
# Phase 1, tuning and IMADA
#   irace tuning   27 tasks x 4 cores, 14 at a time          56     0 - 100
#   IMADA runs     10 tasks x 4 cores,  6 at a time          24     0 - 31
#     27 tasks take two waves whether 14 or 22 run at once, so %14 costs
#     nothing and frees 24 cores for IMADA.
#
# Phase 2, main runs, after all tuning succeeds (and IMADA has ended)
#   main runs      110 tasks x 4 cores, 22 at a time         88   100 - 165
#     10 replications, each split into 11 parts (PARTS in instances_slurm.sh),
#     about 12.8 h per task, 5 waves.
#
# Phase 3, everything else, after the main runs
#   pools          30 tasks x 4 cores, 10 at a time          40   165 - 212
#   2-hour runs    10 tasks x 4 cores, all at once           40   165 - 353
#   1 core         10 tasks x 1 core, all at once            10   165 - 181
#   10 cores       10 tasks x 10 cores, 5 at a time          50   212 - 243  (after pools and 1 core)
#
# Peak: 80 in phase 1, 88 in phase 2, 90 in phase 3.
#
# Choose the configurations before phase 3 (about 165 h in). Each script is
# read when its job starts, not now:
#   - SELECTION, ACCEPTANCE in run_cores.py and run_long.py: the best pair
#     for our move pool (its tuning, tasks 1-9, ends about 50 h in).
#   - POOLS in run_pools.py: the best pair for each move pool.
#
# The pools follow the main runs because their "ours" tasks reuse the main
# results instead of rerunning them.
#
# A job that waits for another to end uses afterany, so one failed task does
# not stall the rest. The main runs need all the tuning to have succeeded
# (afterok): if a tuning task fails, they never start (squeue shows
# "DependencyNeverSatisfied"). Fix it, then cancel the pending jobs and run
# this script again with --after.
#
# Run from the repo root on the login node:
#   bash submit_all.sh                         submit everything
#   bash submit_all.sh --after IRACE IMADA     phases 2 and 3 only, after
#                                              already submitted tuning and
#                                              IMADA jobs with these IDs
#   add --dry-run to either to print the sbatch commands only
#
# Before running (once): uv sync, build the IMADA bridge, build the IMADA
# solver (imada_solver/build.sh) and compile bin/IHTP_Validator.

set -euo pipefail
cd "$(dirname "$0")"

DRY_RUN=0
irace=""
imada=""
while [ $# -gt 0 ]; do
    case "$1" in
        --dry-run) DRY_RUN=1; shift ;;
        --after)
            [ $# -ge 3 ] || { echo "usage: bash submit_all.sh --after IRACE_JOB_ID IMADA_JOB_ID"; exit 1; }
            irace="$2"; imada="$3"; shift 3 ;;
        *) echo "unknown argument: $1"; exit 1 ;;
    esac
done

# Every run script skips jobs that already have a result file, so old results
# would be silently kept. Refuse to start until they are moved aside. (Not
# checked with --after: the IMADA job may already be writing results.)
if [ -z "$irace" ] && [ -d data/solutions ] && \
   [ -n "$(find data/solutions -name 'result_*.json' -print -quit)" ]; then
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
if [ -z "$irace" ]; then
    irace=$(submit --array=1-27%14 irace_slurm.sh)
    imada=$(submit --array=1-10%6 imada_slurm.sh)
fi

# Phase 2: 88 cores (110 tasks = 10 replications x PARTS=11 in instances_slurm.sh)
instances=$(submit --dependency=afterok:$irace,afterany:$imada --array=1-110%22 instances_slurm.sh)

# Phase 3: 40 + 40 + 10 = 90 cores, then 40 + 50 once the pools and 1 core end
pools=$(submit --dependency=afterany:$instances --array=1-30%10 pools_slurm.sh)
long=$(submit --dependency=afterany:$instances --array=1-10 long_slurm.sh)
cores1=$(submit --dependency=afterany:$instances -c 1 --array=1-10 cores_slurm.sh)
cores10=$(submit --dependency=afterany:$pools,afterany:$cores1 -c 10 --array=1-10%5 cores_slurm.sh)

echo "Submitted:"
echo "  Phase 1  irace tuning     $irace   (56 cores)"
echo "           IMADA runs       $imada   (24 cores)"
echo "  Phase 2  main runs        $instances   (88 cores, after $irace and $imada)"
echo "  Phase 3  move pools       $pools   (40 cores, after $instances)"
echo "           2-hour runs      $long   (40 cores, after $instances)"
echo "           cores, 1 core    $cores1   (10 cores, after $instances)"
echo "           cores, 10 cores  $cores10   (50 cores, after $pools and $cores1)"
echo "Before phase 3: set SELECTION, ACCEPTANCE in run_cores.py and run_long.py, and POOLS in run_pools.py."
echo "Check with: squeue -u \$USER"
