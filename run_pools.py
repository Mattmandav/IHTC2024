"""
Move-pool experiment: each of the three move pools (ours, imada, both) with
its best selection/acceptance pair and that pair's tuned parameters from
irace_results/, on every instance, 600 s per run on 4 cores.

The pairs (change them in POOLS):
  ours   Random + SA            best in the main runs (instances_slurm.sh)
  imada  Random + Improving     best tuned configuration in the irace logs
  both   MCRL + R2R             best tuned configuration in the irace logs
For imada and both, the comparison comes from the irace runs, which ran
slower than normal; see the notes that came with this script.

On STORM, pools_slurm.sh runs this as a job array of
len(POOLS) x REPLICATIONS tasks: tasks 1-10 are ours, 11-20 imada, 21-30
both, each running replication 1-10 with seed equal to the replication.

The ours runs are the same runs as in instances_slurm.sh (same pair,
parameters, seeds and folder), so tasks 1-10 find those results and skip.

By hand, from the repo root:
    uv run run_pools.py 15             run array task 15 (imada, replication 5)
    uv run run_pools.py 15 --dry-run   list its jobs

Output, next to the main results (folders r_sa_ours, r_io_imada, mcrl_r2r_both):
    data/solutions/4core/<method>/rep<RR>/sol_<instance>.json
    data/solutions/4core/<method>/rep<RR>/result_<instance>.json
A job whose result file exists is skipped, so a resubmitted task resumes.
The imada and both pools need the IMADA bridge built
(uv run python imada_bridge/setup.py build_ext --inplace).
"""

import argparse
import os
import sys

from run_instances import (
    INSTANCE_FOLDER, INSTANCE_SETS, SOLUTION_FOLDER, VALIDATOR,
    method_id, run_job, tuned_params,
)

# (move pool, selection, acceptance)
POOLS = [
    ("ours", "random", "sa"),
    ("imada", "random", "improve_only"),
    ("both", "mcrl", "r2r"),
]
REPLICATIONS = 10
TIME_LIMIT = 600
CORES = 4


def task_to_job(task):
    """Array task 1..len(POOLS)*REPLICATIONS -> (pool, replication)."""
    if not 1 <= task <= len(POOLS) * REPLICATIONS:
        sys.exit("Array task must be 1-{}".format(len(POOLS) * REPLICATIONS))
    return POOLS[(task - 1) // REPLICATIONS], (task - 1) % REPLICATIONS + 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("task", nargs="?", type=int,
                        help="array task number (default: the SLURM array task ID)")
    parser.add_argument("--dry-run", action="store_true", help="list the jobs and stop")
    args = parser.parse_args()

    task = args.task
    if task is None:
        if "SLURM_ARRAY_TASK_ID" not in os.environ:
            parser.error("give an array task number, or run inside a SLURM array")
        task = int(os.environ["SLURM_ARRAY_TASK_ID"])
    (pool, selection, acceptance), rep = task_to_job(task)

    allocated = int(os.environ.get("SLURM_CPUS_PER_TASK", CORES))
    if allocated != CORES:
        sys.exit("This experiment uses {} cores; submit with -c {} (got {}).".format(
            CORES, CORES, allocated))

    instances = [i for names, _ in INSTANCE_SETS.values() for i in names]
    missing = [i for i in instances if not os.path.isfile(os.path.join(INSTANCE_FOLDER, i + ".json"))]
    if missing:
        sys.exit("Missing from {}: {}".format(INSTANCE_FOLDER, " ".join(missing)))
    if not os.path.isfile(VALIDATOR):
        sys.exit("Validator not found at {}. Compile it first.".format(VALIDATOR))
    if pool != "ours" and not args.dry_run:
        try:
            import src.optimise.heuristics_imada  # noqa: F401
        except ImportError as e:
            sys.exit("The {} pool needs the IMADA bridge:\n{}".format(pool, e))
    params = tuned_params(selection, acceptance, pool)

    method = method_id(selection, acceptance, pool)
    folder = os.path.join(SOLUTION_FOLDER, "{}core".format(CORES), method, "rep{:02d}".format(rep))
    jobs = [i for i in instances
            if not os.path.isfile(os.path.join(folder, "result_{}.json".format(i)))]
    print("Task {}: {}, replication {} (seed {}), params {}: {} jobs to run, about {:.1f} h".format(
        task, method, rep, rep, params, len(jobs), len(jobs) * TIME_LIMIT / 3600))

    for n, instance in enumerate(jobs, start=1):
        if args.dry_run:
            print("  " + instance)
            continue
        print("[{}/{}] {}".format(n, len(jobs), instance), flush=True)
        cost, violations = run_job(instance, TIME_LIMIT, selection, acceptance, params,
                                   rep, CORES, folder, heuristic_set=pool)
        print("  cost {} violations {}".format(cost, violations), flush=True)
