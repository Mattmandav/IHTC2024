"""
Writes the LaTeX tables for Sections 3, 4 and 5 from the results in
data/solutions, the tuned parameters in irace_results/ and the greedy records
in data/greedy_cycles/.

Section 3 (tables/section_3_tables.tex):

    tuned parameters    (tab:parameters_num_study)
    public instances    results (tab:public_res) and average ranks (tab:publicranks)
    hidden instances    results (tab:hidden_res) and average ranks (tab:hiddenranks)
    extra instances     results (tab:extra_res)  and average ranks (tab:extraranks)
                        (IHTP longer-horizon l35-l56 and small instances; these
                        have no competition best)

Section 4 (tables/section_4_tables.tex):
    greedy start        cycles needed per instance (tab:greedycycles)
    core counts         cost change with 1 and 10 cores against 4, for
                        Random + SA (tab:cost_core_increase)

Section 5 (tables/section_5_tables.tex), SDU-IMADA against Random + SA with
each move pool, on all 93 instances:
    results             mean cost per instance, public, hidden and extra
                        side by side (tab:pool_res)
    average ranks       per instance set and overall (tab:poolranks)
    first feasible      average time to, and cost of, the first feasible
                        solution: SDU-IMADA against our greedy start
                        (tab:first_feasible)

Results tables: the mean cost of each method over its replications, the best
method on each instance in bold. The last column compares our best mean with
a reference: the competition best for public and hidden instances, and the
mean of the SDU-IMADA solver's runs (on STORM) for the extra instances:
    (our best - reference) / reference x 100,
so +51% means our best is 51% higher (worse) than the reference and -33%
means it is 33% lower (better). The extra-instances table also shows the
SDU-IMADA mean itself, in the column before; where none of our methods has a
feasible result, the difference is "N/A".

A cell's mean is over its feasible runs. If some runs were infeasible the cell
gets a dagger, and if none were feasible it shows "--". Only cells whose runs
were all feasible can be bold. Average ranks (ties share the average rank)
use only the instances where every method has all its runs feasible; the
caption names any instance left out.

The script reads the same files the experiments write:
    data/solutions/4core/<method>/rep<RR>/result_<instance>.json
    irace_results/<method>.csv   (first row = irace's best configuration)
and scores the competition best solutions with the validator:
    data/solutions/comp_best/public/sol_<instance>.json   (i01-i30)
    data/solutions/comp_best/hidden/sol_<instance>.json   (m01-m30)
    using data/instances/<instance>.json and the validator, the first found of
    bin/IHTP_Validator.exe, IHTP_Validator.exe, bin/IHTP_Validator,
    IHTP_Validator (non-.exe first except on Windows), or --validator PATH
The greedy table reads data/greedy_cycles/<instance>_seed1.json for all 93
instances (seed 1 only: the construction is deterministic, so every seed
gives the same record). Each column is a number of cycles of the
construction loop, with GREEDY_TOP or more grouped as "3+"; "Not found"
counts instances where it stopped on its time limit without a feasible
solution.

The core-count table compares data/solutions/1core and 10core with the main
4-core results for CORES_METHOD (Random + SA), one row per core count. For
each instance it takes the percentage difference between the mean costs,
(mean with k cores - mean with 4 cores) / mean with 4 cores x 100, and
averages it over each instance set and over all instances, using only
instances where every run of the three core counts was feasible. Positive
means a higher (worse) cost than with 4 cores. The last column counts the
instances where the mean cost was lower than with 4 cores.

The first-feasible table compares, over all instances, the average time to
the first feasible solution, how often each gives the lower-cost start
("Best start", comparing our start with SDU-IMADA's mean on each instance),
and the median per-instance gap (ours - SDU-IMADA) / SDU-IMADA x 100. For SDU-IMADA these are
first_feasible_seconds and first_feasible_cost in
data/solutions/4core/imada/rep<RR>/result_<instance>.json (the earliest of
its four threads, timed from the start of its search), averaged over its runs
and then over instances. For our framework they are the greedy start's
seconds and cost in data/greedy_cycles/<instance>_seed1.json: the same for
every method and seed, since the construction is deterministic. Records
without a cost come from before it was recorded: rerun record_greedy.py.
These use only instances where both found a feasible solution; the last
column counts instances where each did.

A competition best that is missing, or that the validator finds infeasible,
shows as "--" with a warning. The SDU-IMADA means come from
    data/solutions/4core/imada/rep<RR>/result_<instance>.json
over its feasible runs, with a warning if any run is missing or infeasible.
It prints a warning if any (instance, method) has a different number of
replications from the rest, e.g. because a run is missing.

Plain Python, no packages needed. From the repo root:
    python3 make_tables.py                      writes tables/section_3_tables.tex,
                                                section_4_tables.tex and section_5_tables.tex
    python3 make_tables.py -o paper/s3.tex --section4 paper/s4.tex --section5 paper/s5.tex
                                                writes them somewhere else
"""

import argparse
import csv
import glob
import json
import math
import os
import re
import subprocess
import sys
from collections import defaultdict

SOLUTION_FOLDER = os.path.join("data", "solutions", "4core")
# Section 5: (label, folder under data/solutions/4core)
POOL_METHODS = [
    ("SDU-IMADA", "imada"),
    ("Ours + our moves", "r_sa_ours"),
    ("Ours + IMADA moves", "r_sa_imada"),
    ("Ours + both moves", "r_sa_both"),
]
CORE_COUNTS = [1, 10]      # compared against the 4-core results
CORES_METHOD = "r_sa_ours"  # the method run with 1 and 10 cores
IRACE_FOLDER = "irace_results"

INSTANCE_SETS = {
    "public": ["i{:02d}".format(n) for n in range(1, 31)],
    "hidden": ["m{:02d}".format(n) for n in range(1, 31)],
    "extra": (
        ["l{}_{}".format(h, i) for h in (35, 42, 49, 56) for i in range(1, 7)]
        + ["small{:02d}".format(i) for i in range(1, 10)]
    ),
}

# Table order: (selection label, acceptance label, method id)
METHODS = [
    ("Random", "SA", "r_sa_ours"),
    ("Random", "R2R", "r_r2r_ours"),
    ("Random", "Improving Only", "r_io_ours"),
    ("Q-learning", "SA", "QL_sa_ours"),
    ("Q-learning", "R2R", "QL_r2r_ours"),
    ("Q-learning", "Improving Only", "QL_io_ours"),
    ("MCRL", "SA", "mcrl_sa_ours"),
    ("MCRL", "R2R", "mcrl_r2r_ours"),
    ("MCRL", "Improving Only", "mcrl_io_ours"),
]
COLUMN_SELECTION = {"Random": "Random", "Q-learning": "$Q$-learner", "MCRL": "MCRL"}
COLUMN_ACCEPTANCE = {"SA": "SA", "R2R": "R2R", "Improving Only": "Improving \\\\ Only"}

# Best solutions as listed when the IHTC-2024 results were announced (the
# solution files linked from https://ihtc2024.github.io, Results section),
# scored here with the competition validator.
COMP_BEST_FOLDER = os.path.join("data", "solutions", "comp_best")
INSTANCE_FOLDER = os.path.join("data", "instances")
# The validator: the first of these that exists, unless --validator is given.
# On Windows the .exe builds are tried first.
VALIDATOR_NAMES = ["IHTP_Validator.exe", "IHTP_Validator"]
if os.name != "nt":
    VALIDATOR_NAMES.reverse()
VALIDATOR_CANDIDATES = [os.path.join(folder, name) for name in VALIDATOR_NAMES
                        for folder in ("bin", ".")]

GREEDY_FOLDER = os.path.join("data", "greedy_cycles")
GREEDY_SEED = 1
GREEDY_TOP = 3  # cycle counts from this up share one column, shown as "3+"

# Captions: {reps} is filled in with the number of replications. \hil and
# \hilB are the manuscript's revision highlights.
CAPTIONS = {
    "public": "main public instances",
    "hidden": "hidden instances",
    "extra": "extra IHTP instances (longer-horizon and small)",
}
LABELS = {
    "public": ("tab:public_res", "tab:publicranks"),
    "hidden": ("tab:hidden_res", "tab:hiddenranks"),
    "extra": ("tab:extra_res", "tab:extraranks"),
}


# ---------------------------------------------------------------- data

def load_results(folder=SOLUTION_FOLDER, methods=None):
    """(method, instance) -> list of (cost, violations), one per replication."""
    runs = defaultdict(list)
    for method in methods or [m for _, _, m in METHODS]:
        pattern = os.path.join(folder, method, "rep*", "result_*.json")
        for path in glob.glob(pattern):
            with open(path) as f:
                r = json.load(f)
            runs[(method, r["instance"])].append((r["cost"], r["violations"]))
    return runs


def find_validator(given=None):
    if given:
        if not os.path.isfile(given):
            sys.exit("No validator at {}".format(given))
        return os.path.abspath(given)
    for candidate in VALIDATOR_CANDIDATES:
        if os.path.isfile(candidate):
            return os.path.abspath(candidate)
    sys.exit("No validator found (looked for {}). Give its path with --validator, or compile it: "
             "g++ -O2 -o bin/IHTP_Validator bin/IHTP_Validator.cc".format(", ".join(VALIDATOR_CANDIDATES)))


def validate(validator, instance_path, solution_path):
    """(cost, violations) from IHTP_Validator."""
    out = subprocess.run([validator, instance_path, solution_path],
                         capture_output=True, text=True).stdout
    cost = re.search(r"Total cost = (\d+)", out)
    violations = re.search(r"Total violations = (\d+)", out)
    if not cost or not violations:
        raise ValueError("unexpected validator output for {}".format(solution_path))
    return int(cost.group(1)), int(violations.group(1))


def load_competition_best(set_name, instances, validator):
    """instance -> cost of the competition best solution (None if unavailable)."""
    best = {}
    for instance in instances:
        best[instance] = None
        candidates = [os.path.join(COMP_BEST_FOLDER, set_name, name.format(instance))
                      for name in ("sol_{}.json", "{}.json")]
        solution = next((c for c in candidates if os.path.isfile(c)), None)
        if solution is None:
            print("WARNING ({}): no competition best solution for {} in {}".format(
                set_name, instance, os.path.join(COMP_BEST_FOLDER, set_name)), file=sys.stderr)
            continue
        try:
            cost, violations = validate(validator, os.path.join(INSTANCE_FOLDER, instance + ".json"), solution)
        except (OSError, ValueError, subprocess.SubprocessError) as e:
            print("WARNING ({}): could not validate {}: {}".format(set_name, solution, e), file=sys.stderr)
            continue
        if violations:
            print("WARNING ({}): {} has {} violations; left out".format(set_name, solution, violations),
                  file=sys.stderr)
            continue
        best[instance] = cost
    return best


def load_imada_mean(instances, reps):
    """instance -> mean cost of the SDU-IMADA runs (feasible runs only; None if none)."""
    runs = defaultdict(list)
    for path in glob.glob(os.path.join(SOLUTION_FOLDER, "imada", "rep*", "result_*.json")):
        with open(path) as f:
            r = json.load(f)
        runs[r["instance"]].append((r["cost"], r["violations"]))
    means = {}
    for instance in instances:
        feasible = [c for c, v in runs[instance] if v == 0]
        if len(runs[instance]) != reps or len(feasible) != len(runs[instance]):
            print("WARNING (extra): SDU-IMADA has {} runs on {}, {} feasible (expected {})".format(
                len(runs[instance]), instance, len(feasible), reps), file=sys.stderr)
        means[instance] = sum(feasible) / len(feasible) if feasible else None
    return means


def summarise(runs, instances):
    """
    (method, instance) -> dict(mean, n_runs, n_feasible); mean is over
    feasible runs (None if there are none).
    """
    cells = {}
    for _, _, method in METHODS:
        for instance in instances:
            results = runs.get((method, instance), [])
            feasible = [c for c, v in results if v == 0]
            cells[(method, instance)] = dict(
                mean=sum(feasible) / len(feasible) if feasible else None,
                n_runs=len(results),
                n_feasible=len(feasible),
            )
    return cells


def check_replications(cells, set_name):
    """Warns about missing data; returns the number of replications to report."""
    counts = defaultdict(list)
    for key, cell in cells.items():
        counts[cell["n_runs"]].append(key)
    if not counts or max(counts) == 0:
        sys.exit("No results found for the {} instances under {}.".format(set_name, SOLUTION_FOLDER))
    reps = max(counts, key=lambda n: len(counts[n]))
    for n, keys in sorted(counts.items()):
        if n != reps:
            print("WARNING ({}): {} (method, instance) pairs have {} replications, not {}: {}{}".format(
                set_name, len(keys), n, reps,
                ", ".join("{} {}".format(m, i) for m, i in keys[:6]),
                ", ..." if len(keys) > 6 else ""), file=sys.stderr)
    return reps


def average_ranks(values):
    """Ranks of a list of numbers, 1 = smallest; ties share the average rank."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


# ---------------------------------------------------------------- formatting

def number(x, sig=2):
    """Two significant figures, without scientific notation down to 1e-4."""
    if x == 0:
        return "0"
    text = "{:.{}g}".format(x, sig)
    if "e" in text:
        mantissa, exponent = text.split("e")
        return "${}\\times10^{{{}}}$".format(mantissa, int(exponent))
    if abs(x) >= 10 ** sig:
        return str(int(round(x)))
    return text


def seconds(x):
    """Times to two significant figures, keeping a trailing zero: 1.0, 0.0096, 55."""
    if x <= 0 or x < 1e-4:
        return number(x)
    if x >= 10:
        return str(int(round(x)))
    text = "{:#.2g}".format(x)
    return text.rstrip(".") if "e" not in text else number(x)


def tex(name):
    """Instance names such as l35_1 need their underscores escaped."""
    return name.replace("_", "\\_")


def percent(ours, best):
    value = 100 * (ours - best) / best
    rounded = int(round(value))
    if rounded > 0:
        return "+{}\\%".format(rounded)
    if rounded < 0:
        return "$-${}\\%".format(-rounded)
    return "0\\%"


def tuning_table():
    rows = []
    for selection, acceptance, method in METHODS:
        path = os.path.join(IRACE_FOLDER, method + ".csv")
        with open(path) as f:
            best = next(csv.DictReader(f))
        k = int(float(best["sequence_length"]))
        lam = number(float(best["lambda_qlearner"])) if best.get("lambda_qlearner") else "-"
        rho = number(float(best["rho"])) if best.get("rho") else "-"
        delta = number(float(best["delta_sa"])) if best.get("delta_sa") else "-"
        rows.append("       {} & {} & {} & {} & {} & {} \\\\".format(selection, acceptance, k, lam, rho, delta))
    return "\n".join([
        "% TUNING OUTCOME",
        "\\begin{table*}[ht]",
        "    \\centering",
        "    \\caption{\\hil{Methods and their respective tuned parameters used in the study. "
        "Tuned parameters calculated using the irace package }\\citep{irace2016}.}",
        "    \\label{tab:parameters_num_study}",
        "    \\begin{tabular*}{\\textwidth}{@{\\extracolsep{\\fill}}llcccc@{\\extracolsep{\\fill}}}",
        "    \\toprule",
        "       \\multicolumn{2}{c}{\\textbf{Method}}    & \\multicolumn{4}{c}{\\textbf{Tuned Parameters}} \\\\",
        "       \\multicolumn{1}{c}{Selection} & \\multicolumn{1}{c}{Acceptance} & $k$ & $\\lambda$ "
        "& $\\rho^{(R2R)}$ & \\hilB{$\\delta$} \\\\",
        "    \\midrule ",
    ] + rows + [
        "    \\botrule",
        "    \\end{tabular*}",
        "\\end{table*}",
    ])


def results_table(set_name, instances, cells, reps, reference=None, reference_name=None,
                  show_reference=False):
    """
    reference: instance -> cost to compare our best with, shown as the last
    column. show_reference: also show the reference cost itself, before it.
    """
    with_best = reference is not None
    header = ["    \\rotatebox[origin=c]{90}{\\makecell{Instance}}"]
    for selection, acceptance, _ in METHODS:
        header.append("    \\rotatebox[origin=c]{{90}}{{\\makecell{{{} \\& \\\\ {}}}}}".format(
            COLUMN_SELECTION[selection], COLUMN_ACCEPTANCE[acceptance]))
    if with_best:
        if show_reference:
            header.append("    \\rotatebox[origin=c]{{90}}{{\\makecell{{{} \\\\ (mean)}}}}".format(reference_name))
            header.append("    \\rotatebox[origin=c]{{90}}{{\\makecell{{Difference \\\\ to {}}}}}".format(reference_name))
        else:
            header.append("    \\rotatebox[origin=c]{{90}}{{\\makecell{{{}}}}}".format(reference_name))

    any_dagger = False
    rows = []
    for instance in instances:
        complete = {m: cells[(m, instance)]["mean"] for _, _, m in METHODS
                    if cells[(m, instance)]["n_feasible"] == cells[(m, instance)]["n_runs"] > 0}
        best = min(complete.values()) if complete else None
        row = [tex(instance)]
        for _, _, method in METHODS:
            cell = cells[(method, instance)]
            if cell["mean"] is None:
                text = "--"
            else:
                text = str(int(round(cell["mean"])))
                if cell["n_feasible"] < cell["n_runs"]:
                    text += "\\textsuperscript{\\dag}"
                    any_dagger = True
                elif cell["mean"] == best:
                    text = "\\textbf{" + text + "}"
            row.append(text)
        if with_best:
            ref = reference.get(instance)
            if show_reference:
                row.append(str(int(round(ref))) if ref is not None else "--")
                row.append(percent(best, ref) if best is not None and ref else "N/A")
            else:
                row.append(percent(best, ref) if best is not None and ref else "--")
        rows.append(" & ".join(row) + " \\\\")

    caption = ("Results on the {}, taking the mean cost for each of our methods over {} runs. "
               "The best method from our pool is highlighted in bold.").format(CAPTIONS[set_name], reps)
    if show_reference:
        caption += (" The last two columns give the mean cost of the SDU-IMADA solver over its {} "
                    "runs on the same hardware, and the percentage difference between our best mean "
                    "and it (positive: our best is higher; N/A: none of our methods found a feasible "
                    "solution).".format(reps))
    elif with_best:
        caption += (" The last column gives the percentage difference between our best mean and "
                    "the competition best (positive: our best is higher).")
    if any_dagger:
        caption += " \\dag: not every run was feasible; the mean is over the feasible runs."
    if any(cells[(m, i)]["mean"] is None for _, _, m in METHODS for i in instances):
        caption += " --: no feasible solution in any run."

    columns = "l|lllllllll" + ("|ll" if show_reference else "|l" if with_best else "")
    return "\n".join([
        "% {} INSTANCE RESULTS".format(set_name.upper()),
        "\\begin{table*}[ht]",
        "\\begin{center}",
        "\\centering",
        "\\caption{{\\hilB{{{}}}".format(caption),
        "\\label{{{}}}}}".format(LABELS[set_name][0]),
        "\\tiny",
        "\\begin{tabular*}{\\textwidth}",
        "    {{@{{\\extracolsep{{\\fill}}}}{}@{{\\extracolsep{{\\fill}}}}}}".format(columns),
        "\\toprule",
        " & \n".join(header),
        " \\\\",
        "\\midrule",
    ] + rows + [
        "\\botrule",
        "\\end{tabular*}",
        "\\end{center}",
        "\\end{table*}",
    ])


def ranking_table(set_name, instances, cells):
    used = [i for i in instances
            if all(cells[(m, i)]["n_feasible"] == cells[(m, i)]["n_runs"] > 0 for _, _, m in METHODS)]
    left_out = [i for i in instances if i not in used]
    ranks = defaultdict(list)
    for instance in used:
        means = [cells[(m, instance)]["mean"] for _, _, m in METHODS]
        for (_, _, method), rank in zip(METHODS, average_ranks(means)):
            ranks[method].append(rank)
    average = {m: sum(r) / len(r) for m, r in ranks.items()}
    rows = ["    {} & {} & {:.2f} \\\\".format(selection, acceptance, average[method])
            for selection, acceptance, method in sorted(METHODS, key=lambda x: average[x[2]])]

    caption = "Average ranking of the method performance over all {}".format(CAPTIONS[set_name])
    if left_out:
        caption += " except {}, where not every run was feasible".format(", ".join(tex(i) for i in left_out))
    caption += " ({} instances).".format(len(used))
    return "\n".join([
        "% {} RESULTS RANKING".format(set_name.upper()),
        "\\begin{table*}[ht]",
        "\\begin{center}",
        "\\centering",
        "\\caption{{\\hilB{{{}}}\\label{{{}}}}} ".format(caption, LABELS[set_name][1]),
        "\\begin{tabular*}{\\textwidth}{@{\\extracolsep{\\fill}}llc@{\\extracolsep{\\fill}}}",
        "\\toprule",
        "    Selection & Acceptance & Average Rank \\\\",
        "\\midrule ",
    ] + rows + [
        "\\botrule",
        "\\end{tabular*}",
        "\\end{center}",
        "\\end{table*}",
    ])


def greedy_table():
    records, missing = [], []
    for instance in [i for names in INSTANCE_SETS.values() for i in names]:
        path = os.path.join(GREEDY_FOLDER, "{}_seed{}.json".format(instance, GREEDY_SEED))
        if not os.path.isfile(path):
            missing.append(instance)
            continue
        with open(path) as f:
            records.append(json.load(f))
    if missing:
        print("WARNING (greedy): no {}_seed{}.json for {}".format(
            "<instance>", GREEDY_SEED, ", ".join(missing)), file=sys.stderr)
    if not records:
        sys.exit("No greedy cycle records in {}".format(GREEDY_FOLDER))

    groups = defaultdict(list)  # cycle count (or None = not found) -> seconds
    for r in records:
        groups[min(r["cycles"], GREEDY_TOP) if r["feasible"] else None].append(r["seconds"])
    columns = sorted(k for k in groups if k is not None) + ([None] if None in groups else [])

    cycles = ["Not found" if k is None else "{}+".format(k) if k == GREEDY_TOP else str(k)
              for k in columns]
    counts = [str(len(groups[k])) for k in columns]
    times = [number(sum(groups[k]) / len(groups[k])) for k in columns]

    caption = ("Number of cycles of the greedy construction needed to find a feasible initial "
               "solution, over {} instances, and the average time taken (seed {}; the construction "
               "is deterministic).".format(len(records), GREEDY_SEED))
    if None in groups:
        failed = sorted(r["instance"] for r in records if not r["feasible"])
        limits = sorted({r["time_limit"] for r in records if not r["feasible"]})
        caption += (" Not found: the construction reached its {} s time limit without a feasible "
                    "solution ({}).".format("/".join(number(t) for t in limits), ", ".join(tex(i) for i in failed)))

    return "\n".join([
        "% GREEDY CYCLES",
        "\\begin{table*}[ht]",
        "\\begin{center}",
        "\\centering",
        "\\caption{{\\hilB{{{}}}\\label{{tab:greedycycles}}}} ".format(caption),
        "\\begin{{tabular*}}{{\\textwidth}}{{@{{\\extracolsep{{\\fill}}}}l{}@{{\\extracolsep{{\\fill}}}}}}".format(
            "c" * len(columns)),
        "\\toprule",
        "    Cycle count & " + " & ".join(cycles) + " \\\\",
        "\\midrule ",
        "    Instance count & " + " & ".join(counts) + " \\\\",
        "    Average time (s) & " + " & ".join(times) + " \\\\",
        "\\botrule",
        "\\end{tabular*}",
        "\\end{center}",
        "\\end{table*}",
    ])


def cores_table(runs_4):
    """Rows: core counts. Columns: average % change against 4 cores per instance set, overall,
    and how many instances were cheaper."""
    base = os.path.dirname(SOLUTION_FOLDER)
    runs_k = {k: load_results(os.path.join(base, "{}core".format(k))) for k in CORE_COUNTS}

    def mean_if_feasible(runs, instance):
        results = runs.get((CORES_METHOD, instance), [])
        if not results or any(v != 0 for _, v in results):
            return None
        return sum(c for c, _ in results) / len(results)

    all_instances = [i for names in INSTANCE_SETS.values() for i in names]
    used = [i for i in all_instances
            if all(mean_if_feasible(r, i) is not None for r in [runs_4] + list(runs_k.values()))]
    if not used:
        sys.exit("No {} results with {} cores under {}".format(
            CORES_METHOD, " and ".join(map(str, CORE_COUNTS)), base))
    left_out = [i for i in all_instances if i not in used]
    for k in CORE_COUNTS:
        reps = {len(runs_k[k][(CORES_METHOD, i)]) for i in used}
        if len(reps) > 1:
            print("WARNING (cores): {} with {} cores has different numbers of replications "
                  "across instances: {}".format(CORES_METHOD, k, sorted(reps)), file=sys.stderr)

    def fmt(x):
        return "{:.2f}".format(x).replace("-", "$-$")

    words = {1: "One", 4: "Four", 10: "Ten"}
    rows = []
    for k in CORE_COUNTS:
        change = {i: 100 * (mean_if_feasible(runs_k[k], i) - mean_if_feasible(runs_4, i))
                  / mean_if_feasible(runs_4, i) for i in used}
        cells = []
        for names in INSTANCE_SETS.values():
            in_set = [change[i] for i in names if i in change]
            cells.append(fmt(sum(in_set) / len(in_set)) if in_set else "--")
        cells.append(fmt(sum(change.values()) / len(change)))
        cells.append("{} of {}".format(sum(c < 0 for c in change.values()), len(change)))
        rows.append("    {} & {} \\\\".format(words.get(k, str(k)), " & ".join(cells)))

    selection, acceptance = next((s, a) for s, a, m in METHODS if m == CORES_METHOD)
    caption = ("Average percentage change in cost using one and ten cores against the four cores used "
               "in the competition, for {} \\& {}: by instance set and over all instances, and the "
               "number of instances where the mean cost was lower than with four cores. Negative: "
               "lower cost than with four cores.".format(selection, acceptance))
    if left_out:
        caption += " {} left out: not every run was feasible.".format(", ".join(tex(i) for i in left_out))
    headers = [name.capitalize() for name in INSTANCE_SETS] + ["All", "Lower cost"]
    return "\n".join([
        "% CORE COUNT COMPARISON",
        "\\begin{table*}[ht]",
        "\\begin{center}",
        "\\centering",
        "\\caption{{\\hilB{{{}}}}}\\label{{tab:cost_core_increase}}".format(caption),
        "\\begin{{tabular*}}{{\\textwidth}}{{@{{\\extracolsep{{\\fill}}}}l|{}@{{\\extracolsep{{\\fill}}}}}}".format(
            "c" * len(headers)),
        "\\toprule",
        "    Cores & " + " & ".join(headers) + " \\\\",
        "\\midrule ",
    ] + rows + [
        "\\botrule",
        "\\end{tabular*}",
        "\\end{center}",
        "\\end{table*}",
    ])


def pool_tables():
    """Section 5: results table (sets side by side) and average-rank table."""
    methods = [m for _, m in POOL_METHODS]
    runs = load_results(SOLUTION_FOLDER, methods)
    missing = [label for label, m in POOL_METHODS if not any(k[0] == m for k in runs)]
    if missing:
        sys.exit("No results for {} under {}".format(", ".join(missing), SOLUTION_FOLDER))

    cells = {}
    for (method, instance), results in runs.items():
        feasible = [c for c, v in results if v == 0]
        cells[(method, instance)] = dict(
            mean=sum(feasible) / len(feasible) if feasible else None,
            n_runs=len(results), n_feasible=len(feasible))
    empty = dict(mean=None, n_runs=0, n_feasible=0)
    reps_seen = defaultdict(list)
    for m in methods:
        for names in INSTANCE_SETS.values():
            for i in names:
                reps_seen[cells.get((m, i), empty)["n_runs"]].append((m, i))
    reps = max(reps_seen, key=lambda n: len(reps_seen[n]))
    for n, keys in sorted(reps_seen.items()):
        if n != reps:
            print("WARNING (pools): {} (method, instance) pairs have {} replications, not {}: {}{}".format(
                len(keys), n, reps, ", ".join("{} {}".format(m, i) for m, i in keys[:6]),
                ", ..." if len(keys) > 6 else ""), file=sys.stderr)

    def complete(m, i):
        c = cells.get((m, i), empty)
        return c["n_runs"] > 0 and c["n_feasible"] == c["n_runs"]

    def cell_text(m, i, best):
        c = cells.get((m, i), empty)
        if c["mean"] is None:
            return "--"
        text = str(int(round(c["mean"])))
        if not complete(m, i):
            return text + "\\textsuperscript{\\dag}"
        return "\\textbf{" + text + "}" if c["mean"] == best else text

    # Results: one block of columns per instance set, side by side
    blocks = []
    for names in INSTANCE_SETS.values():
        block = []
        for i in names:
            done = [cells[(m, i)]["mean"] for m in methods if complete(m, i)]
            best = min(done) if done else None
            block.append([tex(i)] + [cell_text(m, i, best) for m in methods])
        blocks.append(block)
    width = 1 + len(methods)
    n_rows = max(len(b) for b in blocks)
    rows = []
    for r in range(n_rows):
        row = []
        for b in blocks:
            row += b[r] if r < len(b) else [""] * width
        rows.append(" & ".join(row) + " \\\\")
    short = {"SDU-IMADA": "SDU-\\\\IMADA"}
    method_headers = ["\\rotatebox[origin=c]{{90}}{{\\makecell{{{}}}}}".format(
        short.get(label, label.replace(" + ", " + \\\\ ").replace(" moves", " \\\\ moves")))
        for label, _ in POOL_METHODS]
    set_headers = " & ".join("\\multicolumn{{{}}}{{c}}{{\\textbf{{{}}}}}".format(width, name.capitalize())
                             for name in INSTANCE_SETS)
    rule = " ".join("\\cmidrule(lr){{{}-{}}}".format(1 + k * width, (k + 1) * width)
                    for k in range(len(INSTANCE_SETS)))
    sub_headers = " & ".join(" & ".join(["Instance"] + method_headers) for _ in INSTANCE_SETS)
    any_dagger = any(not complete(m, i) and cells.get((m, i), empty)["mean"] is not None
                     for m in methods for names in INSTANCE_SETS.values() for i in names)
    any_dash = any(cells.get((m, i), empty)["mean"] is None
                   for m in methods for names in INSTANCE_SETS.values() for i in names)
    caption = ("Mean cost over {} runs of the SDU-IMADA solver and of our framework (Random \\& SA) "
               "with our moves, the SDU-IMADA moves and both, all on the same hardware. The best "
               "method on each instance is highlighted in bold.".format(reps))
    if any_dagger:
        caption += " \\dag: not every run was feasible; the mean is over the feasible runs."
    if any_dash:
        caption += " --: no feasible solution in any run."
    columns = "|".join(["l" + "l" * len(methods)] * len(INSTANCE_SETS))
    results = "\n".join([
        "% MOVE POOL RESULTS",
        "\\begin{table*}[ht]",
        "\\begin{center}",
        "\\centering",
        "\\caption{{\\hilB{{{}}}".format(caption),
        "\\label{tab:pool_res}}",
        "\\tiny",
        "\\setlength{\\tabcolsep}{3pt}",
        "\\begin{tabular*}{\\textwidth}",
        "    {{@{{\\extracolsep{{\\fill}}}}{}@{{\\extracolsep{{\\fill}}}}}}".format(columns),
        "\\toprule",
        set_headers + " \\\\",
        rule,
        sub_headers + " \\\\",
        "\\midrule",
    ] + rows + [
        "\\botrule",
        "\\end{tabular*}",
        "\\end{center}",
        "\\end{table*}",
    ])

    # Average ranks per set and overall, over instances where every method is complete
    rank_lists = {m: defaultdict(list) for m in methods}
    left_out = []
    for name, names in INSTANCE_SETS.items():
        for i in names:
            if not all(complete(m, i) for m in methods):
                left_out.append(i)
                continue
            for m, rank in zip(methods, average_ranks([cells[(m, i)]["mean"] for m in methods])):
                rank_lists[m][name].append(rank)
                rank_lists[m]["all"].append(rank)

    def avg(values):
        return sum(values) / len(values) if values else None

    order = sorted(POOL_METHODS, key=lambda x: avg(rank_lists[x[1]]["all"]))
    rank_rows = ["    {} & {} \\\\".format(label, " & ".join(
        "{:.2f}".format(avg(rank_lists[m][k])) if rank_lists[m][k] else "--"
        for k in list(INSTANCE_SETS) + ["all"])) for label, m in order]
    n_used = len(rank_lists[methods[0]]["all"])
    rank_caption = ("Average rank of the SDU-IMADA solver and of our framework (Random \\& SA) with "
                    "each move pool, by instance set and over all instances ({} instances).".format(n_used))
    if left_out:
        rank_caption += " {} left out: not every run of every method was feasible.".format(
            ", ".join(tex(i) for i in left_out))
    ranks = "\n".join([
        "% MOVE POOL RANKING",
        "\\begin{table*}[ht]",
        "\\begin{center}",
        "\\centering",
        "\\caption{{\\hilB{{{}}}\\label{{tab:poolranks}}}} ".format(rank_caption),
        "\\begin{{tabular*}}{{\\textwidth}}{{@{{\\extracolsep{{\\fill}}}}l|{}@{{\\extracolsep{{\\fill}}}}}}".format(
            "c" * (len(INSTANCE_SETS) + 1)),
        "\\toprule",
        "    Method & " + " & ".join(n.capitalize() for n in INSTANCE_SETS) + " & All \\\\",
        "\\midrule ",
    ] + rank_rows + [
        "\\botrule",
        "\\end{tabular*}",
        "\\end{center}",
        "\\end{table*}",
    ])
    return results, ranks


def first_feasible_table():
    all_instances = [i for names in INSTANCE_SETS.values() for i in names]

    # SDU-IMADA: mean over its runs that found a feasible solution
    imada = defaultdict(list)
    for path in glob.glob(os.path.join(SOLUTION_FOLDER, "imada", "rep*", "result_*.json")):
        with open(path) as f:
            r = json.load(f)
        if r.get("first_feasible_seconds") is not None:
            imada[r["instance"]].append((r["first_feasible_seconds"], r["first_feasible_cost"]))
    if not imada:
        sys.exit("No SDU-IMADA first-feasible data in {}".format(os.path.join(SOLUTION_FOLDER, "imada")))
    imada_mean = {i: (sum(t for t, _ in v) / len(v), sum(c for _, c in v) / len(v)) for i, v in imada.items()}

    # Ours: the greedy start
    ours, missing, no_cost = {}, [], []
    for instance in all_instances:
        path = os.path.join(GREEDY_FOLDER, "{}_seed{}.json".format(instance, GREEDY_SEED))
        if not os.path.isfile(path):
            missing.append(instance)
            continue
        with open(path) as f:
            r = json.load(f)
        if "cost" not in r:
            no_cost.append(instance)
        elif r["feasible"]:
            ours[instance] = (r["seconds"], r["cost"])
    if no_cost:
        sys.exit("Greedy records without a cost ({}{}): run record_greedy.py to recreate them.".format(
            ", ".join(no_cost[:5]), ", ..." if len(no_cost) > 5 else ""))
    if missing:
        print("WARNING (first feasible): no greedy record for {}".format(", ".join(missing)), file=sys.stderr)

    both = [i for i in all_instances if i in ours and i in imada_mean]
    if not both:
        sys.exit("No instance where both SDU-IMADA and our greedy start found a feasible solution")
    wins = {"SDU-IMADA": sum(imada_mean[i][1] < ours[i][1] for i in both),
            "Ours": sum(ours[i][1] < imada_mean[i][1] for i in both)}
    ties = len(both) - wins["SDU-IMADA"] - wins["Ours"]
    gaps = sorted(100 * (ours[i][1] - imada_mean[i][1]) / imada_mean[i][1] for i in both)
    middle = len(gaps) // 2
    median_gap = gaps[middle] if len(gaps) % 2 else (gaps[middle - 1] + gaps[middle]) / 2
    cells = {}
    for label, source in (("SDU-IMADA", imada_mean), ("Ours", ours)):
        cells[label] = [seconds(sum(source[i][0] for i in both) / len(both)),
                        "{} of {}".format(wins[label], len(both)),
                        percent(100 + median_gap, 100) if label == "Ours" else "--"]
    n = len(all_instances)
    found = {"SDU-IMADA": sum(i in imada_mean for i in all_instances),
             "Ours": sum(i in ours for i in all_instances)}
    rows = ["    {} & {} & {} of {} \\\\".format(
        {"Ours": "Ours (greedy start)"}.get(label, label), " & ".join(cells[label]), found[label], n)
        for label in ("SDU-IMADA", "Ours")]

    only_imada = [i for i in all_instances if i in imada_mean and i not in ours]
    caption = ("First feasible solution of the SDU-IMADA solver (earliest of its four threads, from "
               "the start of its search, mean of its runs) and our greedy start (deterministic, so the "
               "same for every method and run), over the {} instances where both found one: the average "
               "time to find it, the number of instances where each gave the lower-cost start, and the "
               "median percentage difference in cost between our start and SDU-IMADA's (positive: ours "
               "is higher). The last column counts the instances where each found a feasible "
               "solution.".format(len(both)))
    if ties:
        caption += " Equal cost on {} instance{}.".format(ties, "" if ties == 1 else "s")
    if only_imada:
        caption += " Only SDU-IMADA found one for {}.".format(", ".join(tex(i) for i in only_imada))
    return "\n".join([
        "% FIRST FEASIBLE SOLUTION",
        "\\begin{table*}[ht]",
        "\\begin{center}",
        "\\centering",
        "\\caption{{\\hilB{{{}}}\\label{{tab:first_feasible}}}} ".format(caption),
        "\\begin{tabular*}{\\textwidth}{@{\\extracolsep{\\fill}}l|cccc@{\\extracolsep{\\fill}}}",
        "\\toprule",
        "    Method & Time (s) & Best start & Median gap & Feasible found \\\\",
        "\\midrule ",
    ] + rows + [
        "\\botrule",
        "\\end{tabular*}",
        "\\end{center}",
        "\\end{table*}",
    ])


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-o", "--output", default=os.path.join("tables", "section_3_tables.tex"),
                        help="Section 3 file to write (default: tables/section_3_tables.tex)")
    parser.add_argument("--section4", default=os.path.join("tables", "section_4_tables.tex"),
                        help="Section 4 file to write (default: tables/section_4_tables.tex)")
    parser.add_argument("--section5", default=os.path.join("tables", "section_5_tables.tex"),
                        help="Section 5 file to write (default: tables/section_5_tables.tex)")
    parser.add_argument("--validator", help="path to the IHTP validator (default: found automatically)")
    args = parser.parse_args()
    validator = find_validator(args.validator)
    print("Validator: {}".format(validator))

    runs = load_results()
    parts = [
        "% Generated by make_tables.py from {}, {} and {}/. Do not edit by hand:\n"
        "% rerun the script instead.".format(SOLUTION_FOLDER, COMP_BEST_FOLDER, IRACE_FOLDER),
        tuning_table(),
    ]
    for set_name, instances in INSTANCE_SETS.items():
        cells = summarise(runs, instances)
        reps = check_replications(cells, set_name)
        if set_name == "extra":
            reference = load_imada_mean(instances, reps)
            reference_name = "SDU-IMADA"
        else:
            reference = load_competition_best(set_name, instances, validator)
            reference_name = "Competition\\\\ Best"
        parts.append(results_table(set_name, instances, cells, reps, reference, reference_name,
                                   show_reference=(set_name == "extra")))
        parts.append(ranking_table(set_name, instances, cells))

    write(args.output, parts)
    write(args.section4, [
        "% Generated by make_tables.py from {}/ and data/solutions/. Do not edit by hand:\n"
        "% rerun the script instead.".format(GREEDY_FOLDER),
        greedy_table(),
        cores_table(runs),
    ])
    write(args.section5, [
        "% Generated by make_tables.py from {}. Do not edit by hand:\n"
        "% rerun the script instead.".format(SOLUTION_FOLDER),
    ] + list(pool_tables()) + [first_feasible_table()])


def write(path, parts):
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "w") as f:
        f.write("\n\n\n".join(parts) + "\n")
    print("Wrote {}".format(path))


if __name__ == "__main__":
    main()