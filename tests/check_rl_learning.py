"""
Checks that the Q-learner and MCRL actually learn: after a short search the
parent process's tables, visit counts and episode counter must have changed.

    uv run python tests/check_rl_learning.py            (i01, 30 s per method)
    uv run python tests/check_rl_learning.py i05 60

Needs bin/IHTP_Validator and data/instances/.
"""
import json
import os
import random as rd
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from src.optimise.optimiser import Optimiser  # noqa: E402

instance = sys.argv[1] if len(sys.argv) > 1 else "i01"
seconds = int(sys.argv[2]) if len(sys.argv) > 2 else 30
path = "data/instances/{}.json".format(instance)
data = json.load(open(path))

failures = 0
for selection in ("qlearner", "mcrl"):
    rd.seed(1)
    o = Optimiser(data, instance_file_name=path, time_limit=seconds, time_tolerance=5,
                  verbose=False, heuristic_selection=selection, sequence_length=2,
                  acceptance_selection="sa", lambda_qlearner=0.002,
                  rho_learning_rate_r2r=0.01, delta_sa=1, num_cores=4,
                  heuristic_set="ours")
    solution = o.optimise(method="greedy")
    table = o.agent.getQTable() if selection == "qlearner" else o.mc_table
    before = table.copy()
    o.improvement_hyper_heuristic(solution, pool_size=4)
    iterations = o.search_stats["iterations"]
    checks = {
        "episode counts every candidate": o.episode == 4 * iterations > 0,
        "visit counts recorded": o.NVisits.sum() > 0,
        "table updated": (table != before).any(),
        "exploration decayed": o.explore_probability() < 1.0,
        "no unused action columns": table.shape[2] == len(o.llh_names),
    }
    print("{}: {} iterations, {} episodes, explore prob {:.3f}".format(
        selection, iterations, o.episode, o.explore_probability()))
    for name, ok in checks.items():
        print("  [{}] {}".format("ok" if ok else "FAIL", name))
        failures += not ok

sys.exit(1 if failures else 0)
