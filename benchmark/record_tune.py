"""Tune the native Topswops record-improvement search, one process at a time."""
import argparse
import fcntl
import hashlib
import json
import math
import shlex
import statistics
import subprocess
import tempfile
from pathlib import Path

from .analyze import paired_comparison
from .cases import generate
from .common import digest, read_json, write_json
from .verify import read_permutation, verify

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / "work/bin/topswops-benchmark"
BASE = ["--beam-width", "1800", "--nodes", "12000", "--diverse-beam"]


def signature(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def propose(trial):
    return {
        "beam_percent": trial.suggest_int("beam_percent", 0, 100, step=10),
        "forward_percent": trial.suggest_int("forward_percent", 0, 100, step=10),
        "fixed_weight": trial.suggest_int("fixed_weight", 0, 250, step=10),
        "beam_width": trial.suggest_categorical("beam_width", [32, 128, 512, 1800]),
        "nodes": trial.suggest_categorical("nodes", [512, 3000, 12000]),
        "pivot_limit": trial.suggest_categorical("pivot_limit", [32, 128, 512, 2000]),
        "forward_bound": trial.suggest_categorical("forward_bound", [False, True]),
    }


def flags(params):
    args = ["--diverse-beam"]
    for key, value in sorted(params.items()):
        option = "--" + key.replace("_", "-")
        if key == "forward_bound":
            if value:
                args.append(option)
        else:
            args.extend([option, str(value)])
    return args


def load_starts(source, sizes):
    starts = {}
    for line in source.read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        n, score, cards = line.split("\t")
        n = int(n)
        if n in sizes:
            if n in starts:
                raise ValueError(f"duplicate N={n} in {source}")
            deck = list(map(int, cards.split()))
            starts[n] = (deck, verify(deck, n, int(score), timeout_seconds=120))
    if starts.keys() != set(sizes):
        raise ValueError(f"missing requested N in {source}")
    return starts


def run_case(root, start, score, case, budget, args):
    n, seed = case["n"], case["seed"]
    dest = root / "runs" / signature([digest(start), seed, budget, args])
    dest.parent.mkdir(exist_ok=True)
    if not dest.exists():
        with tempfile.TemporaryDirectory(dir=dest.parent) as temporary:
            attempt = Path(temporary) / "result"
            attempt.mkdir()
            command = [str(BINARY), str(n), "--benchmark", "--record-start", str(start),
                       "--seed", str(seed), "--time-limit-ms", str(budget),
                       "--metrics-json", "metrics.json", *args]
            subprocess.run(command, cwd=attempt, check=True, timeout=budget / 1000 + 120,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            metrics = read_json(attempt / "metrics.json")
            verify(read_permutation(attempt / "best.txt", n), n, metrics["best_score"], 120)
            if (metrics["initial_score"] != score or metrics["best_score"] < score
                    or metrics["stop_reason"] != "time_limit"):
                raise ValueError("incomplete record trial or incorrect initial score")
            write_json(attempt / "command.json", command)
            attempt.rename(dest)
    return {**case, "status": "ok", "metrics": read_json(dest / "metrics.json"),
            "best": str(dest / "best.txt"), "initial": score}


def evaluate(root, inputs, cases, budget, args):
    return [run_case(root, *inputs[c["n"]], c, budget, args) for c in cases]


def objective_value(rows):
    return statistics.mean(math.log1p(r["metrics"]["best_score"]) - math.log1p(r["initial"]) for r in rows)


def run(args):
    root = args.out.resolve()
    root.mkdir(parents=True, exist_ok=True)
    with (root / "study.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run_locked(args, root)


def run_locked(args, root):
    import optuna
    from optuna.trial import TrialState

    subprocess.run(["make", "benchmark"], check=True, cwd=ROOT)
    inputs = {}
    for split, source, sizes in (("tune", args.train_records or args.records, args.n),
                                 ("validation", args.records, args.validation_n)):
        inputs[split] = {}
        for n, (deck, score) in load_starts(source, sizes).items():
            name = root / f"{split}-n{n}-{signature(deck)[:16]}.txt"
            content = " ".join(map(str, deck)) + "\n"
            if not name.exists():
                name.write_text(content)
            if name.read_text() != content:
                raise ValueError(f"modified snapshot: {name}")
            inputs[split][n] = (name, score)
    plan = {"binary": digest(BINARY), "driver": digest(__file__), "optuna": optuna.__version__,
            "starts": {s: [digest(p) for p, _ in d.values()] for s, d in inputs.items()},
            "sizes": args.n, "validation_sizes": args.validation_n, "seed": args.seed, "repeats": args.repeats,
            "validation_repeats": args.validation_repeats}
    manifest = root / "manifest.json"
    if manifest.exists() and read_json(manifest) != plan:
        raise ValueError("study inputs or binary changed: choose a new --out directory")
    write_json(manifest, plan)
    tuning = generate(args.n, args.repeats, args.seed, "record-tune")
    validation = generate(args.validation_n, args.validation_repeats, args.seed, "record-validation")
    for budget in args.budgets:
        if args.smoke:
            rows = evaluate(root, inputs["validation"], validation[:1], 20,
                            BASE + ["--forward-percent", "100", "--beam-percent", "0", "--forward-bound"])
            print("Verified smoke score", rows[0]["metrics"]["best_score"])
            return
        storage = f"sqlite:///{root / 'study.sqlite3'}"
        study = optuna.create_study(storage=storage,
                                    study_name=f"records-{budget}ms", direction="maximize",
                                    load_if_exists=True, sampler=optuna.samplers.TPESampler(seed=args.seed))
        def objective(trial):
            params = propose(trial)
            rows = evaluate(root, inputs["tune"], tuning, budget, flags(params))
            return objective_value(rows)

        done = len(study.get_trials(states=(TrialState.COMPLETE,)))
        if done < args.trials:
            # Reseed on resume to avoid replaying the initial random proposals.
            study = optuna.load_study(study_name=study.study_name, storage=storage,
                                      sampler=optuna.samplers.TPESampler(seed=args.seed + len(study.trials)))
            study.optimize(objective, n_trials=args.trials - done)
        params = study.best_params
        candidate = flags(params)
        baseline = evaluate(root, inputs["validation"], validation, budget, BASE)
        rows = evaluate(root, inputs["validation"], validation, budget, candidate)
        opposite = flags({**params, "forward_bound": not params["forward_bound"]})
        other = evaluate(root, inputs["validation"], validation, budget, opposite)
        without, with_bound = (other, rows) if params["forward_bound"] else (rows, other)
        comparison = paired_comparison(baseline, rows)
        chosen = candidate if objective_value(rows) > objective_value(baseline) else BASE
        report = {"budget_ms": budget, "best_trial": study.best_trial.number, "params": params,
                  "baseline_args": BASE, "candidate_args": candidate, "selected_args": chosen,
                  "comparison": comparison, "forward_bound_on_vs_off": paired_comparison(without, with_bound),
                  "forward_prunes_with_bound": sum(r["metrics"]["stats"]["forward_prunes"] for r in with_bound),
                  "cases": []}
        for old, new in zip(baseline, rows):
            report["cases"].append({"n": new["n"], "seed": new["seed"], "record": new["initial"],
                                    "baseline": old["metrics"]["best_score"], "candidate": new["metrics"]["best_score"],
                                    "baseline_file": old["best"], "candidate_file": new["best"]})
        write_json(root / f"selection-{budget}ms.json", report)
        print(f"{budget} ms selected: {shlex.join(chosen)}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--n", type=int, nargs="+", default=[50])
    parser.add_argument("--validation-n", type=int, nargs="+", help="selection sizes (default: same as --n)")
    parser.add_argument("--records", type=Path, default=ROOT / "records.tsv")
    parser.add_argument("--train-records", type=Path)
    parser.add_argument("--budgets", type=int, nargs="+", choices=[1000, 30000], default=[1000, 30000])
    parser.add_argument("--trials", type=int, default=20)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--validation-repeats", type=int, default=6)
    parser.add_argument("--seed", type=int, default=17)
    parser.add_argument("--out", type=Path, default=ROOT / "benchmark/results/record-tune")
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    args.validation_n = args.validation_n or args.n
    if (len(set(args.validation_n)) != len(args.validation_n)
            or min(args.trials, args.repeats, args.validation_repeats) < 1 or len(set(args.n)) != len(args.n)
            or not all(5 <= n <= 1000 for n in args.n + args.validation_n) or not 0 <= args.seed < 2**32 - args.trials):
        parser.error("expected positive counts, unique sizes 5..1000 and a 32-bit sampler seed")
    run(args)


if __name__ == "__main__":
    main()
