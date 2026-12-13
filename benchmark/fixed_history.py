"""Paired 2x2 fixed-point beam experiment on frozen record starts."""
import argparse
import fcntl
import subprocess
from pathlib import Path

from .analyze import paired_comparison
from .cases import generate
from .common import atomic_text, digest, write_json
from .record_tune import BINARY, ROOT, run_case
from .verify import read_permutation, verify

# The 106-flip cut is a recovery control. The three uncut decks test records.
STARTS = [(39, 1339, 0), (39, 1347, 0), (40, 1611, 0), (39, 1339, 106)]
METHODS = {
    "large-band": [], "all-band": ["--all-fixed-points"],
    "large-history": ["--history-beam"], "all-history": ["--all-fixed-points", "--history-beam"],
}
CONTRASTS = [
    ("large-band", "all-band"), ("large-history", "all-history"),
    ("large-band", "large-history"), ("all-band", "all-history"),
    ("large-band", "all-history"),
]

def flip_sequence(deck):
    state = deck.copy()
    moves = []
    while (k := state[0]) != 1:
        moves.append(k)
        state[:k] = reversed(state[:k])
    return moves


def check_cut_results(rows, deck, target):
    original = flip_sequence(deck)
    hits = {name: sum(r["metrics"]["best_score"] >= target for r in trials) for name, trials in rows.items()}
    progress = {"restart": [], "carry": []}
    for restart, carry in zip(rows["restart"], rows["carry"], strict=True):
        positions = []
        for name, row in (("restart", restart), ("carry", carry)):
            metrics = row["metrics"]
            cuts = metrics["cuts"]
            positions.append([c["cut"] for c in cuts])
            for c in cuts:
                candidate = c["best_permutation"]
                verify(candidate, len(deck), c["best_score"])
                suffix = original[c["cut"]:]
                if (len(suffix) != c["start_score"] or not c["start_score"] <= c["best_score"] <= metrics["best_score"]
                        or flip_sequence(candidate)[c["best_score"] - len(suffix):] != suffix):
                    raise ValueError("incorrect cut incumbent or protected suffix")
            progress[name].append({"seed": row["seed"], "cuts": positions[-1],
                                   "improved_cuts": sum(c["best_score"] > c["start_score"] for c in cuts),
                                   "recovered_input": sum(c["best_permutation"] == deck for c in cuts),
                                   "subrecord_parent_uses": sum(c["subrecord_parent_uses"] for c in cuts)})
        if restart["seed"] != carry["seed"] or positions[0] != positions[1]:
            raise ValueError("unmatched seeds or cut positions")
    return {"target_score": target, "target_hits": hits, "cut_progress": progress}


def run(out, budget, repeats, cut_study=False):
    binary_hash = digest(BINARY)
    root = out / binary_hash
    root.mkdir(parents=True, exist_ok=True)
    common = ["--algorithm", "fixed-point-beam", "--beam-width", "128", "--pivot-limit", "160", "--diverse-beam"]
    starts, methods, contrasts = STARTS, METHODS, CONTRASTS
    if cut_study:
        common += METHODS["all-history"]
        starts = [(39, 1347, 0)]
        methods = {"global": [], "restart": ["--cut-policy", "restart"], "carry": ["--cut-policy", "carry"]}
        contrasts = [("global", "carry"), ("restart", "carry"), ("global", "restart")]
    report = {"binary_sha256": binary_hash, "budget_ms": budget, "common_args": common,
              "variants": methods, "starts": {}}
    for n, score, cut in starts:
        label = f"n{n}-{score}"
        start = ROOT / "research/data" / f"{label}.txt"
        deck = read_permutation(start, n)
        verify(deck, n, score)
        if cut:
            for _ in range(cut):
                k = deck[0]
                deck[:k] = reversed(deck[:k])
            label += f"-cut{cut}"
            start = root / f"{label}.txt"
            atomic_text(start, lambda stream: stream.write(" ".join(map(str, deck)) + "\n"))
            score -= cut
            verify(deck, n, score)
        cases = generate([n], repeats, 41, f"fixed-history-{label}")
        rows = {name: [] for name in methods}
        for i, case in enumerate(cases):
            # Rotate the first method across seeds.
            order = list(methods)
            offset = i % len(order)
            for name in order[offset:] + order[:offset]:
                row = run_case(root, start, score, case, budget, common + methods[name])
                rows[name].append(row)
        report["starts"][label] = {
            "initial_score": score, "input_sha256": digest(start),
            "trials": {name: [{"seed": row["seed"], "best_score": row["metrics"]["best_score"],
                               "generated_nodes": row["metrics"]["stats"]["generated_nodes"],
                               "best": str(Path(row["best"]).relative_to(root))} for row in results]
                       for name, results in rows.items()},
            "comparisons": {f"{b}_vs_{a}": paired_comparison(rows[a], rows[b]) for a, b in contrasts},
        }
        if cut_study:
            checked = check_cut_results(rows, deck, score + 1)
            report["starts"][label].update(checked)
            print(f"Trials reaching {score + 1}: {checked['target_hits']}", flush=True)
        maxima = {name: max(row["metrics"]["best_score"] for row in results) for name, results in rows.items()}
        print(label, maxima, flush=True)
    prefix = "cut-summary" if cut_study else "summary"
    path = root / f"{prefix}-{budget}ms-{repeats}seeds.json"
    write_json(path, report)
    print(path, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--budget-ms", type=int, default=1000)
    parser.add_argument("--repeats", type=int, default=4)
    parser.add_argument("--cut-study", action="store_true", help="compare global, restart and carry from the 1347-move deck")
    parser.add_argument("--out", type=Path, default=ROOT / "benchmark/results/fixed-history")
    args = parser.parse_args()
    if min(args.budget_ms, args.repeats) < 1:
        parser.error("budget and repeat count must be positive")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    with (out / "run.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.exit(1, f"another comparison is using {out}\n")
        subprocess.run(["make", "benchmark"], cwd=ROOT, check=True)
        run(out, args.budget_ms, args.repeats, args.cut_study)


if __name__ == "__main__":
    main()
