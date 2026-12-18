"""
Checks that every experiment's results are in data/solutions, and says how to
rerun anything missing.

A run counts as present when its result_<instance>.json exists, can be read,
and names the right instance, method and replication (the run scripts write
it last, so it only exists for a finished run). Its sol_<instance>.json, and
stats_<instance>.json where the experiment writes one, must exist too.
Infeasible runs are reported, but count as present.

A result file that exists but is wrong (unreadable, or for another
instance, method or replication) is a "problem": the run scripts skip any run
whose result file exists, so the checker lists those files to delete before
rerunning.

Experiments checked (10 replications x 93 instances each):
    main      data/solutions/4core/<9 configurations>_ours/    instances_slurm.sh
    imada     data/solutions/4core/imada/                     imada_slurm.sh
    pools     data/solutions/4core/r_sa_imada/, r_sa_both/    pools_slurm.sh
              (the "ours" pool is the main runs' r_sa_ours)
    cores     data/solutions/1core/r_sa_ours/, 10core/...     cores_slurm.sh
    long      data/solutions/4core_7200s/r_sa_ours/           long_slurm.sh

The pool, cores and 2-hour configurations below are the ones that were run
(Random + SA for all of them). Change them here if they change.

Plain Python, no packages needed. From the repo root:
    python3 check_results.py                 summary of every experiment
    python3 check_results.py main pools      only these experiments
    python3 check_results.py --list          also list every missing run
Exits with 1 if anything is missing or unreadable, 0 otherwise.
"""

import argparse
import json
import os
import re
import sys
from collections import defaultdict

SOLUTION_FOLDER = "data/solutions"
REPLICATIONS = 10

# Same instance sets, configuration names and order as run_instances.py
INSTANCE_SETS = {
    "public": ["i{:02d}".format(n) for n in range(1, 31)],
    "hidden": ["m{:02d}".format(n) for n in range(1, 31)],
    "supplementary": (
        ["l{}_{}".format(h, i) for h in (35, 42, 49, 56) for i in range(1, 7)]
        + ["small{:02d}".format(i) for i in range(1, 10)]
    ),
}
INSTANCES = [i for names in INSTANCE_SETS.values() for i in names]
SELECTIONS = {"random": "r", "qlearner": "QL", "mcrl": "mcrl"}
ACCEPTANCES = {"sa": "sa", "r2r": "r2r", "improve_only": "io"}
OURS = [
    "{}_{}_ours".format(s, a) for s in SELECTIONS.values() for a in ACCEPTANCES.values()
]

# What was run for the pools, cores and 2-hour experiments
POOL_METHODS = ["r_sa_imada", "r_sa_both"]   # pools_slurm.sh tasks 11-20, 21-30
POOL_TASK_OFFSET = {"r_sa_imada": 10, "r_sa_both": 20}
CORES_METHOD = "r_sa_ours"
CORE_COUNTS = [1, 10]
LONG_METHOD = "r_sa_ours"


def read_parts(default=11):
    """PARTS from instances_slurm.sh, to turn a missing main run into its array task."""
    try:
        with open("instances_slurm.sh") as f:
            m = re.search(r"^PARTS=(\d+)", f.read(), re.M)
            return int(m.group(1)) if m else default
    except OSError:
        return default


def main_run_task(rep, instance, method, parts):
    """The instances_slurm.sh array task that runs this (replication, instance, method)."""
    index = INSTANCES.index(instance) * len(OURS) + OURS.index(method)
    return (rep - 1) * parts + index % parts + 1


def experiments(parts):
    """name -> list of (folder, method, needs_stats, resubmit(rep, instance) -> (command, task))."""
    main_tasks = lambda method: (
        lambda rep, inst: ("sbatch --array={} instances_slurm.sh", main_run_task(rep, inst, method, parts))
    )
    return {
        "main": [
            (os.path.join("4core", m), m, False, main_tasks(m)) for m in OURS
        ],
        "imada": [
            (os.path.join("4core", "imada"), "imada", True,
             lambda rep, inst: ("sbatch --array={} imada_slurm.sh", rep)),
        ],
        "pools": [
            (os.path.join("4core", m), m, False,
             (lambda off: lambda rep, inst: ("sbatch --array={} pools_slurm.sh", off + rep))(POOL_TASK_OFFSET[m]))
            for m in POOL_METHODS
        ],
        "cores": [
            (os.path.join("{}core".format(c), CORES_METHOD), CORES_METHOD, False,
             (lambda c: lambda rep, inst: ("sbatch -c %d --array={} cores_slurm.sh" % c, rep))(c))
            for c in CORE_COUNTS
        ],
        "long": [
            (os.path.join("4core_7200s", LONG_METHOD), LONG_METHOD, True,
             lambda rep, inst: ("sbatch --array={} long_slurm.sh", rep)),
        ],
    }


def compact(numbers):
    """[1, 2, 3, 7, 9, 10] -> '1-3,7,9-10'"""
    numbers = sorted(set(numbers))
    out, start = [], None
    for i, n in enumerate(numbers):
        if start is None:
            start = n
        if i + 1 == len(numbers) or numbers[i + 1] != n + 1:
            out.append(str(start) if start == n else "{}-{}".format(start, n))
            start = None
    return ",".join(out)


def check_run(folder, instance, method, rep, needs_stats):
    """Returns (status, detail): status is ok, infeasible, missing or problem."""
    result = os.path.join(folder, "result_{}.json".format(instance))
    if not os.path.isfile(result):
        return "missing", ""
    try:
        with open(result) as f:
            r = json.load(f)
    except (OSError, ValueError) as e:
        return "problem", "unreadable result file ({})".format(e.__class__.__name__)
    wrong = [
        "{} is {!r}, expected {!r}".format(key, r.get(key), want)
        for key, want in (("instance", instance), ("method", method), ("replication", rep))
        if r.get(key) != want
    ]
    if wrong:
        return "problem", "; ".join(wrong)
    for kind in ["sol"] + (["stats"] if needs_stats else []):
        if not os.path.isfile(os.path.join(folder, "{}_{}.json".format(kind, instance))):
            return "problem", "no {}_{}.json".format(kind, instance)
    if r.get("violations") != 0:
        return "infeasible", "cost {} violations {}".format(r.get("cost"), r.get("violations"))
    return "ok", ""


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("experiments", nargs="*", help="which to check (default: all)")
    parser.add_argument("--list", action="store_true", help="list every missing or problem run")
    args = parser.parse_args()

    parts = read_parts()
    all_experiments = experiments(parts)
    names = args.experiments or list(all_experiments)
    unknown = [n for n in names if n not in all_experiments]
    if unknown:
        parser.error("unknown experiment(s) {}; choose from {}".format(unknown, list(all_experiments)))
    if not os.path.isdir(SOLUTION_FOLDER):
        sys.exit("No {} folder: run this from the repo root.".format(SOLUTION_FOLDER))

    everything_present = True
    for name in names:
        print("\n== {}".format(name))
        resubmit = defaultdict(set)   # command template -> array tasks
        to_delete = []                # result files the run scripts would wrongly skip
        for subfolder, method, needs_stats, task_of in all_experiments[name]:
            counts = defaultdict(int)
            by_set = defaultdict(int)
            reps_short = defaultdict(int)
            listed, infeasible = [], defaultdict(int)
            for rep in range(1, REPLICATIONS + 1):
                folder = os.path.join(SOLUTION_FOLDER, subfolder, "rep{:02d}".format(rep))
                for set_name, instances in INSTANCE_SETS.items():
                    for instance in instances:
                        status, detail = check_run(folder, instance, method, rep, needs_stats)
                        counts[status] += 1
                        if status == "infeasible":
                            infeasible[instance] += 1
                        if status in ("missing", "problem"):
                            by_set[set_name] += 1
                            reps_short[rep] += 1
                            command, task = task_of(rep, instance)
                            resubmit[command].add(task)
                            if status == "problem":
                                to_delete.append(os.path.join(folder, "result_{}.json".format(instance)))
                            listed.append("    rep{:02d} {:8s} {}{}".format(
                                rep, instance, status, ": " + detail if detail else ""))
            expected = REPLICATIONS * len(INSTANCES)
            present = counts["ok"] + counts["infeasible"]
            flag = "complete" if present == expected else "INCOMPLETE"
            print("  {:28s} {:4d}/{} {}".format(subfolder, present, expected, flag))
            if present != expected:
                everything_present = False
                print("    missing {}, problems {}; by set: {}; by replication: {}".format(
                    counts["missing"], counts["problem"],
                    ", ".join("{} {}".format(k, v) for k, v in by_set.items()),
                    ", ".join("{}: {}".format(r, n) for r, n in sorted(reps_short.items()))))
            if infeasible:
                print("    infeasible: " + ", ".join(
                    "{} ({}/{})".format(i, n, REPLICATIONS) for i, n in sorted(infeasible.items())))
            if args.list and listed:
                print("\n".join(listed))
        if to_delete:
            print("  delete these first, or the rerun will skip them (--list says why):")
            print("    rm " + " ".join(to_delete))
        for command, tasks in resubmit.items():
            print("  to rerun: " + command.format(compact(tasks)))

    print("\nAll results present." if everything_present else
          "\nSome results are missing: rerun with the commands above (finished runs are skipped).")
    sys.exit(0 if everything_present else 1)


if __name__ == "__main__":
    main()