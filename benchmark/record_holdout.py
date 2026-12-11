"""Compare the two frozen record-search settings on previously unused sizes."""
import argparse
import fcntl
import subprocess
from pathlib import Path

from .analyze import paired_comparison
from .cases import generate
from .common import atomic_text, digest, read_json, write_json
from .record_tune import BASE, BINARY, ROOT, load_starts, run_case

SIZES = [24, 48, 96, 256, 480]
# Exact argv selected by both records-cross-size studies (trial 10).
CANDIDATE = ["--diverse-beam", "--beam-percent", "0", "--beam-width", "128",
             "--fixed-weight", "10", "--forward-bound", "--forward-percent", "100",
             "--nodes", "3000", "--pivot-limit", "32"]


def save_report(out, budget, results):
    comparison = paired_comparison(results["baseline"], results["candidate"])
    updated = {}
    counts = {}
    cases = []
    for name, rows in results.items():
        counts[name] = {n: 0 for n in SIZES}
        for row in rows:
            score = row["metrics"]["best_score"]
            if score > row["initial"]:
                counts[name][row["n"]] += 1
            cases.append({"method": name, "n": row["n"], "seed": row["seed"],
                          "initial": row["initial"], "best_score": score, "file": row["best"]})
        updated[name] = sum(v > 0 for v in counts[name].values())
    path = out / f"summary-{budget}ms.json"
    write_json(path, {"budget_ms": budget, "updated_sizes": updated, "updates_by_n": counts,
                      "comparison": comparison, "cases": cases})
    print(f"{budget} ms: updated sizes {updated}; report {path}", flush=True)


def run(out, smoke):
    subprocess.run(["make", "benchmark"], cwd=ROOT, check=True)
    budgets = [20] if smoke else [1000, 30000]
    cases = generate(SIZES, 1 if smoke else 5, 41, "record-holdout-smoke" if smoke else "record-holdout")
    methods = {"baseline": BASE, "candidate": CANDIDATE}
    # Store the actual five starting decks alongside scores; resume from these
    # even if the public table is updated while this experiment is paused.
    manifest = out / "manifest.json"
    plan = {"binary": digest(BINARY), "cases": cases, "budgets": budgets, "methods": methods}
    if manifest.exists():
        saved = read_json(manifest)
        if saved["plan"] != plan:
            raise ValueError("saved plan differs from this experiment; choose a fresh --out")
        starts = saved["starts"]
    else:
        starts = {str(n): value for n, value in load_starts(ROOT / "records.tsv", SIZES).items()}
        write_json(manifest, {"plan": plan, "starts": starts})
    inputs = {}
    for n in SIZES:
        deck, score = starts[str(n)]
        path = out / f"start-{n}.txt"
        atomic_text(path, lambda stream: stream.write(" ".join(map(str, deck)) + "\n"))
        inputs[n] = path, score

    for budget in budgets:
        results = {name: [] for name in methods}
        for i, case in enumerate(cases):
            # Alternate which solver runs first in each matched pair.
            order = list(methods) if i % 2 == 0 else list(reversed(methods))
            for name in order:
                row = run_case(out, *inputs[case["n"]], case, budget, methods[name])
                results[name].append(row)
            print(f"{budget} ms [{i+1}/{len(cases)}] {case['case_id']}", flush=True)
        save_report(out, budget, results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true", help="use one distinct seed per size and 20 ms")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    default = "records-holdout-smoke" if args.smoke else "records-holdout"
    out = (args.out or ROOT / "benchmark/results" / default).resolve()
    out.mkdir(parents=True, exist_ok=True)
    with (out / "run.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.exit(1, f"another experiment is using {out}\n")
        try:
            run(out, args.smoke)
        except KeyboardInterrupt:
            parser.exit(130, "Interrupted. Rerun the same command to resume.\n")


if __name__ == "__main__":
    main()
