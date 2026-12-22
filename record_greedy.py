"""
Records the greedy initial solution of every instance in data/greedy_cycles/,
without running the search: cycles, time, feasibility and cost, as main()
does with --record_greedy_cycles. make_tables.py uses these records.

The construction is deterministic, so one seed is enough (default 1). It is
fast except where no feasible start exists (small05, small06), which use the
full greedy time limit (55 s).

From the repo root:
    uv run record_greedy.py              all 93 instances, seed 1
    uv run record_greedy.py i01 m04      only these instances
"""

import argparse
import json
import os
import random as rd

from run_instances import INSTANCE_FOLDER, INSTANCE_SETS
from src.optimise.optimiser import Optimiser, save_greedy_cycles


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("instances", nargs="*", help="instances (default: all)")
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()

    instances = args.instances or [i for names, _ in INSTANCE_SETS.values() for i in names]
    for instance in instances:
        path = os.path.join(INSTANCE_FOLDER, instance + ".json")
        with open(path) as f:
            data = json.load(f)
        rd.seed(args.seed)
        o = Optimiser(data, instance_file_name=path, time_limit=600, time_tolerance=5,
                      verbose=False, heuristic_selection="random", sequence_length=1,
                      acceptance_selection="sa", lambda_qlearner=0, rho_learning_rate_r2r=0,
                      delta_sa=1, num_cores=1, heuristic_set="ours")
        solution = o.optimise(method="greedy")
        costs = o.solution_check(solution)
        save_greedy_cycles(o.greedy_info, costs, path, args.seed)
        print("{}: {} cycles, {:.4f} s, cost {}, violations {}".format(
            instance, o.greedy_info["cycles"], o.greedy_info["seconds"], costs["Cost"], costs["Violations"]))


if __name__ == "__main__":
    main()
