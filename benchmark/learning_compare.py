"""Reproducible comparisons for the solver_learning.zip release."""

import argparse
import fcntl
from itertools import product
from pathlib import Path
import subprocess
import tempfile
from zipfile import BadZipFile

from .analyze import analyze, html_report
from .benchmark import ROOT, prepare_variants, run
from .common import atomic_text, integer, read_json, write_json
from .improved_compare import SIZES, build, cases_for, frozen_starts, verify_parity
from .verify import read_permutation, verify

ARCHIVES = {"improved": "solver_improved.zip", "learning": "solver_learning.zip"}
EXTRA = {"learning": ("README_learning.md", "README_improvements.md", "learning_benchmark.csv",
                      "test_learning.cpp", "test_improvements.cpp", "chain_seeds.cpp", "benchmark_summary.csv")}
COMMON = ["--algorithm", "fixed-point-beam", "--all-fixed-points", "--flat-beam"]
METHODS = {
    "A": {"pivot-limit": 120}, "B": {"pivot-limit": 1500},
    "C": {"learning-search": True, "learning-start": 120, "pivot-limit": 120, "proof-nodes": 0},
    "D": {"learning-search": True, "learning-start": 120, "pivot-limit": 1500, "proof-nodes": 0},
    "E": {"learning-search": True, "learning-start": 120, "pivot-limit": 1500, "proof-nodes": 20000, "proof-every": 8},
    "F": {"learning-search": True, "learning-start": 120, "pivot-limit": 120,
          "proof-nodes": 20000, "proof-every": 8, "proof-horizon": 120},
}
CONTRASTS = [("A", "B"), ("A", "C"), ("C", "D"), ("B", "D"), ("D", "E"), ("C", "F"), ("E", "F")]
LARGE = [512, 100, 128, 256]
LARGE_METHODS = ("A", "C", "E", "F")
LARGE_FOCUS = (("C", "F"), ("E", "F"))
VALUES = {
    "pivot-limit": [120, 400, 1500, 4096, 10000], "proof-nodes": [0, 2000, 20000, 200000],
    "proof-every": [1, 8, 32], "learning-stall": [8, 32, 128],
    "learning-beam-nodes": [500000, 2000000, 0], "split-bound": [0, 1], "reachable-bound": [0, 1],
    "proof-cache": [0, 250000], "learning-start": [120, 1500],
}
SWITCHES = {"split-bound", "reachable-bound"}
WIDTHS = (128, 512, 2048, 10000)
SMALL = [31, 39, 50, 63, 64]
BOUNDARY = [39, 63, 64, 128, 512]
PROFILES = {
    "screening": (SMALL, [128, 10000], [1000], 4, "both"),
    "large-screening": (LARGE, [128, 10000], [1000, 30000], 4, "both"),
    "standard": (SIZES, [128, 10000], [30000], 12, "both"),
    "long": ([39], [128], [300000], 3, "records"),
    "sweep": ([39, 63, 64], [128], [1000], 4, "both"),
    "persistence": ([39], [128], [60000], 4, "records"),
    "smoke": (BOUNDARY, [128], [25], 1, "both"),
}


def flags(settings):
    args = COMMON.copy()
    for key, value in settings.items():
        option = "--" + key
        if value is True:
            args.append(option)
        elif value is not False:
            args.extend((option, str(value)))
    return args


def variants_for(args):
    if args.stage == "sweep":
        values = args.values if args.values is not None else VALUES[args.parameter]
        if len(set(values)) != len(values):
            raise ValueError("duplicate sweep value")
        for value in values:
            integer(value, args.parameter, low=int(args.parameter in {"proof-every", "learning-stall"}),
                    high=1 if args.parameter in SWITCHES else 5000000 if args.parameter == "proof-cache" else 2**64 - 1)
        return {str(value): {**METHODS["E"], args.parameter: bool(value) if args.parameter in SWITCHES else value}
                for value in values}
    default = ["A", "E"] if args.stage == "long" else LARGE_METHODS if args.stage == "large-screening" else "ABCDE"
    settings = {name: METHODS[name].copy() for name in (args.methods or default)}
    if args.stage == "large-screening" and "E" in settings:
        settings["E"].update({"learning-stall": 32, "proof-horizon": 1500})
    if args.uncapped:
        for config in settings.values():
            if config.get("learning-search"):
                config["learning-beam-nodes"] = 0
    return settings


def write_variants(root, binaries, methods, width):
    path = root / "variants.json"
    config = {"variants": [
        {"name": name, "binary": str(binaries / binary / "topswops"),
         "args": [*flags(params), "--beam-width", str(width)]}
        for name, (binary, params) in methods.items()
    ]}
    if path.exists():
        if read_json(path) != config:
            raise ValueError(f"saved variants differ in {path}; use a fresh --out")
    else:
        write_json(path, config)
    return prepare_variants(path)


def report(directory, baseline):
    summary, manifest, cases = (read_json(directory / x) for x in ("summary.json", "manifest.json", "cases.json"))
    result = analyze(summary, manifest, baseline)
    write_json(directory / "analysis.json", result)
    atomic_text(directory / "report.html", lambda stream: stream.write(html_report(summary, manifest, cases, result)))
    print(directory / "report.html", flush=True)
    return summary


def compare(root, binaries, methods, cases, label, width, budget, node_budget=100000, focus=()):
    directory = root / label / f"w{width}" / (f"{budget}ms" if budget else f"{node_budget}nodes")
    directory.mkdir(parents=True, exist_ok=True)
    baseline = next(iter(methods))
    contrasts = [[a, b] for a, b in CONTRASTS if a != baseline and a in methods and b in methods]
    plan = {
        "preset": label, "budget": {"time_limit_ms": budget, "max_generated_nodes": None if budget else node_budget},
        "jobs": 1, "process_grace_s": 3, "node_timeout_s": 60, "verification_timeout_s": 120,
        "variants": write_variants(directory.parent, binaries, methods, width),
        "variant_order": "rotate-by-repeat", "additional_comparisons": contrasts, "stratify_by_proof_kind": True,
    }
    selected = [[a, b] for a, b in focus if a in methods and b in methods]
    if selected:
        plan["focus_comparisons"] = selected
    if any(binary == "learning-timed" for binary, _ in methods.values()):
        plan["phase_timing"] = True
    print(directory, flush=True)
    status = run(directory, plan, cases, resume=True, progress=True)
    summary = report(directory, baseline)
    if budget is None and len(methods) == 2 and not status:
        verify_parity(directory, summary["trials"], "improved and learning with Learning Search disabled")
    return status, summary


def correctness(root, binaries, starts, seed):
    source = binaries / "learning"
    with tempfile.TemporaryDirectory(dir=root) as work:
        for name in ("test_improvements", "test_learning"):
            binary = Path(work) / name
            subprocess.run(["g++", "-O2", "-std=c++17", f"{name}.cpp", "-o", binary], cwd=source, check=True)
            test = subprocess.run([binary], cwd=work, check=True, capture_output=True, text=True)
            (root / f"{name}.log").write_text(test.stdout + test.stderr)
            print(test.stdout.strip(), flush=True)
        for n, expected in enumerate((0, 1, 2, 4, 7, 10, 16, 22), 1):
            for version in ("improved", "learning"):
                exact = subprocess.run([binaries / version / "topswops", str(n), "--exact"],
                                       cwd=work, capture_output=True, text=True, check=True, timeout=30)
                verify(list(map(int, exact.stdout.split())), n, expected)
    cases = cases_for(starts, BOUNDARY, "recovery", 1, seed)
    status, _ = compare(root, binaries, {"improved": ("improved", METHODS["A"]), "learning-off": ("learning", METHODS["A"])},
                        cases, "parity/recovery", 128, None)
    tiny = {**METHODS["E"], "proof-nodes": 1, "proof-every": 1, "pivot-limit": 120}
    status_tiny, summary = compare(root, binaries, {"tiny-proof": ("learning", tiny)},
                                   [c for c in cases if c["n"] == 39], "tiny-proof/recovery", 128, 35)
    if not status_tiny:
        metrics = summary["trials"][0]["metrics"]
        if not metrics["improvements"]["proof_incomplete"] or metrics["learning"]["certified_prefix"] is not None:
            raise ValueError("tiny proof budget did not exercise the expected incomplete prefix")
    reference = read_permutation(ROOT / "research/data/n39-1347.txt", 39)
    verify(reference, 39, 1347)
    fixed_case = {**cases[0], "initial_permutation": reference, "initial_score": 1347, "reference_score": 1347, "start_cut": 0}
    stopped, summary = compare(root, binaries, {"cutoff": ("learning", METHODS["E"])}, [fixed_case],
                               "proof-cutoff/records", 128, None, node_budget=1)
    if not stopped:
        metrics = summary["trials"][0]["metrics"]
        if (metrics["stop_reason"] != "node_limit" or metrics["learning"]["prefix_attempts"] != 1
                or metrics["learning"]["certified_prefix"] is not None or metrics["learning"]["certified_anchor_count"]):
            raise ValueError("proof interrupted by the global node budget was counted as certified")
    return status | status_tiny | stopped


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=PROFILES, default="screening")
    parser.add_argument("--n", type=int, nargs="+")
    parser.add_argument("--width", type=int, nargs="+", choices=WIDTHS)
    parser.add_argument("--time-ms", type=int, nargs="+")
    parser.add_argument("--repeats", type=int)
    parser.add_argument("--starts", choices=("both", "records", "recovery"))
    parser.add_argument("--methods", nargs="+", choices=METHODS)
    parser.add_argument("--uncapped", action="store_true", help="disable the per-beam cap for Learning Search")
    parser.add_argument("--measure-timing", action="store_true", help="large-screening with proof and verification timers")
    parser.add_argument("--parameter", choices=VALUES)
    parser.add_argument("--values", type=int, nargs="+")
    parser.add_argument("--master-seed", type=int, default=20261214)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        stage = args.stage
        sizes, widths, budgets, repeats, split = PROFILES[stage]
        sizes, widths, budgets = args.n or sizes, args.width or widths, args.time_ms or budgets
        repeats = integer(repeats if args.repeats is None else args.repeats, "repeats", 1)
        seed = integer(args.master_seed, "master seed")
        split = args.starts or split
        groups = ("records", "recovery") if split == "both" else (split,)
        if (stage == "sweep") != bool(args.parameter) or (args.values is not None and not args.parameter):
            raise ValueError("--stage sweep requires --parameter and optionally --values")
        if args.parameter and (args.methods or args.uncapped):
            raise ValueError("sweeps vary one parameter from E")
        if stage == "persistence" and (args.methods or args.uncapped):
            raise ValueError("persistence uses E with continuous, resume and fresh-state policies")
        if args.measure_timing and stage != "large-screening":
            raise ValueError("--measure-timing is available in large-screening")
        if any(len(set(group)) != len(group) for group in (sizes, widths, budgets, args.methods or [])):
            raise ValueError("duplicate experiment condition")
        for n in sizes:
            integer(n, "N", 2, 512)
        for ms in budgets:
            integer(ms, "time budget", 300000 if stage == "long" else 1)
            if stage == "persistence" and (ms < 2 or ms % 2):
                raise ValueError("persistence needs an even millisecond budget for equal segments")
        methods = variants_for(args)
        multiplier = len(sizes) * len(widths) * repeats * len(groups)
        count = multiplier * len(budgets) * (3 if stage == "persistence" else len(methods))
        seconds = multiplier * sum(budgets) * (2.5 if stage == "persistence" else len(methods)) / 1000
        suffix = f"sweep-{args.parameter}" if args.parameter else stage + ("-uncapped" if args.uncapped else "")
        if args.measure_timing:
            suffix += "-timing"
        root = (args.out or ROOT / "benchmark/results/solver-learning" / suffix).resolve()
        print(f"{count} trials | solver search budget {seconds:g} s | {root}", flush=True)
        print(f"N={sizes} widths={widths} time_ms={budgets} seeds/N={repeats} starts={','.join(groups)}"
              + (f" variants={','.join(methods)}" if stage != "persistence" else ""), flush=True)
        if stage == "smoke":
            print("Also runs the two packaged C++ tests, exact N=1..8, 10 fixed-node trials, "
                  "two proof-budget checks and a short persistence check.", flush=True)
        if args.dry_run:
            return 0
        root.mkdir(parents=True, exist_ok=True)
        with (root / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            binaries = build(root, ARCHIVES, EXTRA)
            extra_sizes = LARGE if stage == "large-screening" else BOUNDARY if stage == "smoke" else ()
            starts = frozen_starts(root, sorted(set(sizes).union(extra_sizes)))
            status = 0
            if stage == "smoke":
                status |= correctness(root, binaries, starts, seed)
            binary_kind = "learning"
            if args.measure_timing:
                from .learning_timing import build_timed
                binary_kind = build_timed(binaries)
            experiment = {name: (binary_kind, config) for name, config in methods.items()}
            by_group = {group: cases_for(starts, sizes, group, repeats, seed) for group in groups}
            if stage == "large-screening":
                # Run every condition for N=512 first. Separate manifests per N
                # let an N=512-only invocation feed the full sweep on resume.
                priority = sorted(sizes, key=lambda n: n != 512)
                by_n = {(group, n): [case for case in cases if case["n"] == n]
                        for group, cases in by_group.items() for n in priority}
                for n, budget, width, group in product(priority, budgets, widths, groups):
                    label = f"{suffix}/n{n}/{group}"
                    result, _ = compare(root, binaries, experiment, by_n[group, n], label, width, budget, focus=LARGE_FOCUS)
                    status |= result
                return status
            for group, width, budget in product(groups, widths, budgets):
                cases = by_group[group]
                if stage == "persistence":
                    from .learning_persistence import compare_persistence
                    status |= compare_persistence(root, binaries, group, width, budget, cases, flags(METHODS["E"]))
                else:
                    result, _ = compare(root, binaries, experiment, cases, f"{suffix}/{group}", width, budget)
                    status |= result
            if stage == "smoke":
                from .learning_persistence import compare_persistence
                status |= compare_persistence(root, binaries, "recovery", 128, 80,
                                              cases_for(starts, [39], "recovery", 1, seed), flags(METHODS["E"]))
            return status
    except KeyboardInterrupt:
        parser.exit(130, "Interrupted. Rerun the same command to continue.\n")
    except (OSError, ValueError, TypeError, KeyError, BadZipFile, subprocess.CalledProcessError) as error:
        parser.exit(2, f"error: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
