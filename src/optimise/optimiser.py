import json
import os
import subprocess
import time
import multiprocessing as mp
import numpy as np
import random as rd
import tempfile
import pickle
from ast import literal_eval

import src.optimise.heuristics as llh
import src.optimise.greedy as grd
from src.data.instance import Data
from src.policies import qlearner
from src.policies import acceptance
from src.utils.plotter import solution_summary

# The IHTP validator. On Windows the .exe build is used if it is in bin/.
VALIDATOR = "./bin/IHTP_Validator"
if os.name == "nt" and os.path.isfile(os.path.join("bin", "IHTP_Validator.exe")):
    VALIDATOR = os.path.join("bin", "IHTP_Validator.exe")


# Main optimisation function
def main(
    input_file,
    seed=982032024,
    time_limit=60,
    time_tolerance=5,
    verbose=False,
    heuristic_selection="random",
    sequence_length=1,
    acceptance_selection="sa",
    lambda_q=0.00005,
    rho_r2r=0.01,
    save_improvement_over_time=False,
    run_through=0,
    delta_sa=1,
    num_cores=4,
    heuristic_set="ours",
    record_greedy_cycles=False,
    search_stats_file=None,
):

    # Open and read the JSON file
    with open(input_file, "r") as file:
        data = json.load(file)

    # Set seed for optimisation
    rd.seed(seed)

    # Put the data into the optimiser class
    optimisation_object = Optimiser(
        data,
        instance_file_name=input_file,
        time_limit=time_limit,
        time_tolerance=time_tolerance,
        verbose=verbose,
        heuristic_selection=heuristic_selection,
        sequence_length=sequence_length,
        acceptance_selection=acceptance_selection,
        lambda_qlearner=lambda_q,
        rho_learning_rate_r2r=rho_r2r,
        delta_sa=delta_sa,
        num_cores=num_cores,
        heuristic_set=heuristic_set,
    )

    # Run an optimisation method for initial
    solution = optimisation_object.optimise(method="greedy")
    initial_costs = optimisation_object.solution_check(solution)
    if record_greedy_cycles:
        # Written before the infeasibility check, so failures are recorded too
        save_greedy_cycles(
            optimisation_object.greedy_info, initial_costs, input_file, seed
        )
    if initial_costs["Violations"] > 0:
        print(f"Main function unable to find feasible solution!")
        print()
        return solution, optimisation_object.costs

    # Run improvement
    if heuristic_selection != "none":
        solution, costs, improvement_over_time = (
            optimisation_object.improvement_hyper_heuristic(solution, num_cores)
        )
        print(optimisation_object.solution_check(solution))
    else:
        optimisation_object.solution_collect_costs(solution)
        costs = optimisation_object.costs

    if verbose:
        pickle.dump(optimisation_object.hits, open("debug/hits.pkl", "wb"))

    # Reporting process
    print(f"Main function completed!")
    print()

    if search_stats_file is not None:
        # Iteration counts and best cost over time (see improvement_hyper_heuristic)
        stats = getattr(optimisation_object, "search_stats", None)
        if stats is not None:
            with tempfile.NamedTemporaryFile(
                "w", dir=os.path.dirname(search_stats_file) or ".", suffix=".tmp", delete=False
            ) as f:
                json.dump(stats, f, indent=2)
            os.replace(f.name, search_stats_file)

    if save_improvement_over_time:
        # One file per run, selection, acceptance, heuristic set and instance,
        # e.g. 0_qlearner_sa_ours_i01.pkl
        over_time_folder = "./data/solutions_over_time"
        os.makedirs(over_time_folder, exist_ok=True)
        instance_name = os.path.splitext(os.path.basename(input_file))[0]
        over_time_file = "{}/{}_{}_{}_{}_{}.pkl".format(
            over_time_folder,
            run_through,
            heuristic_selection,
            acceptance_selection,
            heuristic_set,
            instance_name,
        )
        with open(over_time_file, "wb") as f:
            pickle.dump(improvement_over_time, f)
    return solution, costs


def save_greedy_cycles(greedy_info, initial_costs, input_file, seed):
    """
    Record how the initial solution generation went, one JSON file per
    instance and seed: data/greedy_cycles/<instance>_seed<seed>.json

    The greedy is deterministic, so every run of an instance gives the same
    record. Parallel replications on STORM use different seeds, so they write
    different files; a rerun with the same seed overwrites its own file, and
    the write is atomic, so a reader never sees a half-written file.
    """
    folder = "./data/greedy_cycles"
    os.makedirs(folder, exist_ok=True)
    instance_name = os.path.splitext(os.path.basename(input_file))[0]
    record = {
        "instance": instance_name,
        "seed": seed,
        **greedy_info,
        # Validator verdict on the initial solution (nurse coverage included)
        "feasible": initial_costs["Violations"] == 0,
        "violations": initial_costs["Violations"],
        "cost": initial_costs["Cost"],
        "violation_types": initial_costs["Reasons"],
    }
    path = "{}/{}_seed{}.json".format(folder, instance_name, seed)
    with tempfile.NamedTemporaryFile(
        "w", dir=folder, suffix=".tmp", delete=False
    ) as f:
        json.dump(record, f, indent=2)
    os.replace(f.name, path)


# Optimisation class
class Optimiser:
    def __init__(
        self,
        raw_data,
        instance_file_name,
        time_limit=60,
        time_tolerance=5,
        verbose=False,
        heuristic_selection="qlearner",
        sequence_length=1,
        acceptance_selection="sa",
        lambda_qlearner=0.00005,
        rho_learning_rate_r2r=0.05,
        delta_sa=1,
        num_cores=4,
        heuristic_set="ours",
    ):

        # Get number of successful improvements over all iterations

        self.verbose = verbose
        self.rho_r2r = rho_learning_rate_r2r
        self.delta_sa = delta_sa
        self.time_limit = time_limit

        # If logging we will record the hits and successes over time
        if self.verbose:
            # For logging purposes
            self.hits = {
                "tried": 0,
                "successful": 0,
                "type": ["None"],
                "Cost Reduction": [0],
            }

        self.heuristic_selection = heuristic_selection  # Random or Qlearner
        self.acceptance_selection = acceptance_selection  # Improve only, r2r or SA

        self.instance_file_name = instance_file_name
        # Importing low level heuristics
        # heuristic_set: "ours", "imada" or "both"
        if heuristic_set not in ("ours", "imada", "both"):
            raise ValueError(f"Unknown heuristic_set: {heuristic_set}")
        modules = []
        if heuristic_set in ("ours", "both"):
            modules.append(llh)
        if heuristic_set in ("imada", "both"):
            # Needs the compiled IMADA bridge, so only imported when asked for
            import src.optimise.heuristics_imada as llh_imada

            modules.append(llh_imada)
        self.llh_funcs = {
            name: getattr(module, name)
            for module in modules
            for name in dir(module)
            if callable(getattr(module, name)) and not name.startswith("__")
        }
        self.llh_names = list(self.llh_funcs)
        if self.heuristic_selection == "qlearner":
            self.llh_names = self.llh_names + ["End"]
        self.llh_dict = {}
        for name in self.llh_names:
            self.llh_dict[name] = len(self.llh_dict)

        # Key values for optimiser
        self.cores = num_cores
        self.time_tolerance = time_tolerance
        self.start_time = 0
        # Processing instance data
        self.raw_data = raw_data
        self.data = Data(raw_data)
        if heuristic_set in ("imada", "both"):
            llh_imada.__prepare__(self.data)

        # Info on collecting cost info
        self.costs = {
            "RoomAgeMix": [],
            "RoomSkillLevel": [],
            "ContinuityOfCare": [],
            "ExcessiveNurseWorkload": [],
            "OpenOperatingTheater": [],
            "SurgeonTransfer": [],
            "PatientDelay": [],
            "ElectiveUnscheduledPatients": [],
        }

        # REINFORCEMENT LEARNING ELEMENTS (Q-learning and MCRL)
        # A state is (position in the sequence, previous operator). The
        # previous operator at position 0 is a dummy "start" index, n. An
        # action is an index into llh_names, which for the Q-learner includes
        # "End". So the tables are (sequence_length, n + 1, n), with no unused
        # action columns that an argmax could pick.
        #
        # The tables live in the parent process. Each iteration the parent
        # chooses one operator sequence per candidate from the tables, the
        # pool workers only apply the sequences and score each step, and the
        # parent then updates the tables from those scores. Updates made
        # inside a worker would be lost, because a worker is a forked copy.
        self.max_sequence_length = sequence_length
        number_of_low_level_heuristics = len(self.llh_names)
        self.start_index = number_of_low_level_heuristics
        self.end_index = self.llh_dict.get("End")
        table_shape = (
            self.max_sequence_length,
            number_of_low_level_heuristics + 1,
            number_of_low_level_heuristics,
        )
        discount_factor = 1
        self.agent = qlearner.QLearner(
            n_states=table_shape[:2],
            n_actions=table_shape[2],
            learn_rate=1,
            discount_factor=discount_factor,
            q_table=None,
            current_state=None,
            new_state=None,
        )

        # Optimistic initial Q-values, so untried operators get tried
        starting_q_value = 1.0
        self.agent.initialiseQTable(q_value=starting_q_value)

        # Visit counts give the learning rate 1/N (Q-learning) and the
        # averages (MCRL)
        self.NVisits = np.zeros(table_shape)

        # Decaying epsilon-greedy exploration
        self.max_explore = 1
        self.min_explore = 0.005
        self.explore_decay_rate = lambda_qlearner

        # One episode per candidate sequence
        self.episode = 0

        # MCRL: summed returns and their averages
        self.returns = np.zeros(table_shape)
        self.mc_table = np.zeros(table_shape)

    """
    Solution checking
    """

    def setStartTime(self, time):
        self.start_time = time

    def run_validator(self, solution):
        """
        Validator output for a solution. The solution file is closed before
        the validator reads it: Windows will not let another program open a
        temporary file that is still open. Raises an error if the validator
        gives no cost, rather than letting a failed check look like a
        perfect (cost 0, no violations) solution.
        """
        fd, path = tempfile.mkstemp(suffix=".json")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(solution, f)
            result = subprocess.run(
                [VALIDATOR, self.instance_file_name, path],
                capture_output=True,  # Python >= 3.7 only
                text=True,  # Python >= 3.7 only
            )
        finally:
            os.remove(path)
        if "Total cost" not in result.stdout:
            raise RuntimeError(
                "The validator ({}) gave no cost for {} (exit code {}): {}".format(
                    VALIDATOR, self.instance_file_name, result.returncode,
                    (result.stderr or result.stdout).strip()[:300]
                )
            )
        return result

    def solution_check(self, solution):
        # Check solution
        violations = 0
        cost = 0
        reasons = []
        result = self.run_validator(solution)
        for line in result.stdout.splitlines():
            if "." in line and len(line.split()) == 1:
                if int(line.split(".")[-1]) != 0:
                    reasons.append(line.split(".")[0])
            # Get violations
            if "Total violations" in line:
                violations = int(line.split()[-1])
            # Get cost
            if "Total cost" in line:
                cost = int(line.split()[-1])
        # Return violations and cost
        return {"Violations": violations, "Cost": cost, "Reasons": reasons}

    def solution_collect_costs(self, solution):

        result = self.run_validator(solution)
        for line in result.stdout.splitlines():
            if "(" in line and "." in line:
                self.costs[line.split(".")[0]].append(
                    float(line.split(".")[-1].split()[0])
                )

    def solution_score(self, solution):
        values = self.solution_check(solution)
        values["Cost"] += 1000 * values["Violations"]
        return values

    """
    Optimisation functions
    """

    def optimise(self, method=None):
        # Don't apply method
        if method == None:
            print("Methods coming soon!")
            solution = {"patients": [], "nurses": []}
        # Apply greedy heuristic
        elif method == "greedy":
            t0 = time.time()
            solution, self.greedy_info = grd.greedy_allocation(
                self.data, return_info=True
            )
            print("Greedy approach took {} seconds".format(time.time() - t0))
        # Method doesn't exist
        else:
            solution = {"patients": [], "nurses": []}
        # Returning the solution
        return solution

    """
    Hyper-heurisic improvemen
    """

    def improvement_hyper_heuristic(self, solution, pool_size=4):
        """
        The improvement heuristic applies 4 moves at the same time to the current solution.
        It will never accept an infeasible solution.
        If we have multiple feasible the "best" solution has a chance of being selected as current.
        100% chance if solution is improving or equivalent.
        p% chance if the solution is not improving.
        The best solution is always saved.
        """

        # Preallocating features
        print(f"Starting hyper-heuristic")
        best_solution = solution
        best_solution_value = self.solution_check(solution)["Cost"]
        current_solution = solution
        current_solution_value = best_solution_value

        # Making copies of solution
        solution_pool = []
        previous_values = []
        for p in range(pool_size):
            solution_pool.append(current_solution)
            previous_values.append(current_solution_value)

        # Applying heuristic
        self.setStartTime(time.time())
        t_end = time.time() + (self.time_limit - self.time_tolerance)
        score_time = {}
        score_time[float(time.time())] = current_solution_value

        # Search statistics, comparable with the IMADA run statistics:
        #   iterations  loops of this while loop
        #   candidates  candidate solutions evaluated (pool_size per loop)
        #   improving   feasible candidates strictly better than the solution
        #               they were generated from
        #   new_best    times the best solution improved
        # A snapshot is taken at each new best and at fixed checkpoints, with
        # seconds counted from the start of this search (after the greedy).
        stats = {"iterations": 0, "candidates": 0, "improving": 0, "new_best": 0}
        checkpoints = [60, 300, 595, 600, 1200, 1800, 3600, 5400]
        snapshots = []
        search_start = time.time()

        def snapshot(event):
            snapshots.append(
                {"event": event, "seconds": time.time() - search_start, **stats,
                 "best_cost": best_solution_value}
            )

        snapshot("start")
        while time.time() < t_end:
            # Applying moves
            with mp.Pool(self.cores) as p:
                # Find which strategy selection is used
                if self.heuristic_selection == "random":
                    new_solutions = p.starmap(
                        self.random_solution_adjustment,
                        [(sol, rd.randint(1, 100000)) for sol in solution_pool],
                    )
                elif self.heuristic_selection in ("qlearner", "mcrl"):
                    # Choose in the parent, apply in the workers, learn in
                    # the parent (see the comment where the tables are set up)
                    sequences = [self.choose_sequence() for _ in solution_pool]
                    results = p.starmap(
                        self.apply_sequence,
                        [
                            (sol, seq, rd.randint(1, 100000))
                            for sol, seq in zip(solution_pool, sequences)
                        ],
                    )
                    new_solutions = [solution for solution, _ in results]
                    for seq, (_, step_scores) in zip(sequences, results):
                        self.learn_from_sequence(seq, step_scores)
                values = p.map(self.solution_score, new_solutions)

            stats["iterations"] += 1
            stats["candidates"] += len(values)
            stats["improving"] += sum(
                1
                for i in range(len(values))
                if values[i]["Violations"] == 0
                and values[i]["Cost"] < previous_values[i]
            )

            # Append number of attempts
            if self.verbose:
                self.hits["tried"] += 1

            # Deciding whether to accept new solutions
            if self.acceptance_selection == "improve_only":
                solution_pool, previous_values = acceptance.improve_only(
                    values,
                    new_solutions,
                    best_solution_value,
                )
            elif self.acceptance_selection == "r2r":
                solution_pool, previous_values = acceptance.bestrr(
                    values, new_solutions, best_solution_value, self.rho_r2r
                )
            else:
                solution_pool, previous_values = acceptance.simulated_annealing(
                    values,
                    new_solutions,
                    previous_values,
                    self.start_time,
                    self.time_limit,
                    delta=self.delta_sa,
                )

            # Replace "None" or infeasible solutions with current best
            for i in range(len(previous_values)):
                if solution_pool[i] == None or values[i]["Violations"] > 0:
                    solution_pool[i] = best_solution
                    previous_values[i] = self.solution_check(best_solution)["Cost"]

            # Getting the best of this pool
            temp_best_index = np.argmin([value for value in previous_values])
            temp_best = new_solutions[
                temp_best_index
            ]  # This is the json for the temp_best solution
            temp_best_value = previous_values[temp_best_index]

            # Saving best solution
            if temp_best_value < best_solution_value:
                best_solution = temp_best
                best_solution_value = temp_best_value
                self.solution_collect_costs(temp_best)
                stats["new_best"] += 1
                snapshot("new_best")

            elapsed = time.time() - search_start
            while checkpoints and elapsed >= checkpoints[0]:
                snapshot("checkpoint_{}s".format(checkpoints.pop(0)))

            # Reporting results
            if self.verbose:
                print(
                    "Loops ran: {}, Accepted Operators: {}, Most used operators: {}, Most Recent operator: {}".format(
                        self.hits["tried"],
                        self.hits["successful"],
                        max(set(self.hits["type"]), key=self.hits["type"].count),
                        self.hits["type"][-1],
                    )
                )

            # Save the scores over time
            score_time[float(time.time())] = best_solution_value
        if self.verbose:
            summary = solution_summary(self.data, best_solution)

        # Records final solution value
        self.solution_collect_costs(best_solution)
        snapshot("end")
        self.search_stats = {
            **stats,
            "best_cost": best_solution_value,
            "seconds": time.time() - search_start,
            "pool_size": pool_size,
            "sequence_length": self.max_sequence_length,
            "snapshots": snapshots,
        }

        return best_solution, self.costs, score_time

    def random_solution_adjustment(self, solution, seed):
        """
        Takes self and solution as input, applies an operator and returns new solution.
        """
        rd.seed(seed)
        # Select an operator from the llh package to use
        operator_names = rd.choices(
            self.llh_names, k=rd.randint(1, self.max_sequence_length)
        )
        init_solution = solution

        for operator in operator_names:
            new_solution = self.llh_funcs[operator](self.data, init_solution)
            init_solution = new_solution

        # Add the operator used
        new_solution["operator"] = str(operator_names)
        # Return final solution
        return new_solution

    def explore_probability(self):
        return self.min_explore + (self.max_explore - self.min_explore) * np.exp(
            -self.explore_decay_rate * self.episode
        )

    def choose_operator(self, table, position, previous, explore_prob):
        """
        Epsilon-greedy choice of the next operator from a table of values.
        "End" cannot be the first operator. Ties are broken at random, so an
        untrained table does not always return the first operator.
        """
        actions = [
            a
            for a in range(len(self.llh_names))
            if not (position == 0 and a == self.end_index)
        ]
        if rd.random() < explore_prob:
            return rd.choice(actions)
        values = table[position, previous, actions]
        best = [a for a, v in zip(actions, values) if v == values.max()]
        return rd.choice(best)

    def choose_sequence(self):
        """
        Chooses one candidate's operator sequence in the parent process.

        Q-learner: up to sequence_length operators, stopped early if "End" is
        chosen ("End" is kept in the sequence so that it can be learned).
        MCRL: exactly sequence_length operators.

        Choosing the whole sequence up front gives the same choices as
        choosing step by step: an update at position k changes the values of
        state (k, previous), while the choice at position k + 1 reads state
        (k + 1, operator k).
        """
        self.episode += 1
        explore_prob = self.explore_probability()
        if self.heuristic_selection == "qlearner":
            table = self.agent.getQTable()
        else:
            table = self.mc_table

        sequence = []
        previous = self.start_index
        for position in range(self.max_sequence_length):
            operator = self.choose_operator(table, position, previous, explore_prob)
            sequence.append(operator)
            if operator == self.end_index:
                break
            previous = operator
        return sequence

    def apply_sequence(self, solution, sequence, seed):
        """
        Runs in a pool worker. Applies the sequence and scores the solution
        before the first operator and after each one. Learning happens in
        the parent, from the returned scores.
        """
        rd.seed(seed)
        step_scores = [self.solution_score(solution)["Cost"]]
        applied = []
        for operator in sequence:
            if operator == self.end_index:
                break
            name = self.llh_names[operator]
            solution = self.llh_funcs[name](self.data, solution)
            step_scores.append(self.solution_score(solution)["Cost"])
            applied.append(name)
        solution["operator"] = str(applied)
        return solution, step_scores

    def step_reward(self, score_before, score_after):
        """
        Reward for one operator: the fall in penalised cost, as before.
        Infeasible intermediate solutions make this swing by up to 1e9
        (e.g. remove_nurse_room then add_nurse_room), which dominates the
        tables. The 1.0 starting Q-value was chosen for a 0-1 reward
        (1 if the operator improved the solution), which would be:
            return 1.0 if score_after < score_before else 0.0
        """
        return score_before - score_after

    def learn_from_sequence(self, sequence, step_scores):
        """
        Updates the tables in the parent process. The reward for an operator
        is the fall in the penalised cost (cost + 1000 * violations) it
        caused, and "End" has reward 0.
        """
        rewards = [
            self.step_reward(step_scores[k], step_scores[k + 1])
            for k in range(len(step_scores) - 1)
        ]
        previous_ops = [self.start_index] + sequence[:-1]

        if self.heuristic_selection == "qlearner":
            q_table = self.agent.getQTable()
            discount = self.agent.getDiscountFactor()
            for k, operator in enumerate(sequence):
                state_action = (k, previous_ops[k], operator)
                if operator == self.end_index:
                    target = 0.0  # terminal
                elif k == self.max_sequence_length - 1:
                    target = rewards[k]  # terminal: no position k + 1
                else:
                    target = rewards[k] + discount * q_table[k + 1, operator, :].max()
                self.NVisits[state_action] += 1
                learn_rate = 1 / self.NVisits[state_action]
                q_table[state_action] += learn_rate * (target - q_table[state_action])
        else:
            # Every-visit Monte Carlo with no discounting: the return from
            # position k is the sum of the rewards from k to the end
            future_return = 0.0
            for k in reversed(range(len(sequence))):
                future_return += rewards[k]
                state_action = (k, previous_ops[k], sequence[k])
                self.NVisits[state_action] += 1
                self.returns[state_action] += future_return
                self.mc_table[state_action] = (
                    self.returns[state_action] / self.NVisits[state_action]
                )
