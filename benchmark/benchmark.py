"""Run isolated Topswops benchmarks and verify every successful trial."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import fcntl
import math
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import time

if __package__:
    from .cases import PRESETS, load_preset
    from .common import digest, integer, keys, read_json, write_json
    from .results import write_summary
    from .verify import read_permutation, verify
else:
    from cases import PRESETS, load_preset
    from common import digest, integer, keys, read_json, write_json
    from results import write_summary
    from verify import read_permutation, verify


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_VARIANTS = ROOT / "benchmark/configs/experiments.json"
IMPROVEMENT_OPTIONS = {
    "--flat-beam": "flat_beam", "--split-bound": "split_bound", "--reachable-bound": "reachable_bound",
    "--adaptive-cuts": "adaptive_cuts", "--proof-nodes": "proof_nodes_per_round",
    "--proof-every": "proof_every", "--proof-horizon": "proof_horizon", "--proof-cache": "proof_cache_limit",
}
IMPROVEMENT_FLAGS = {"flat_beam", "split_bound", "reachable_bound", "adaptive_cuts"}
LEARNING_OPTIONS = {
    "--learning-search": "learning_search", "--learning-start": "start_horizon",
    "--learning-stall": "stall_rounds", "--learning-beam-nodes": "beam_node_cap",
}
OPTIONS = {
    "--beam-width": "beam_width", "--pivot-limit": "pivot_limit",
    "--beam-extra-depth": "beam_extra_depth", "--nodes": "dfs_round_nodes",
    "--diverse-beam": "diverse_beam", "--algorithm": "algorithm", "--compact-forward": "compact_forward",
    "--all-fixed-points": "all_fixed_points", "--history-beam": "history_beam", "--cut-policy": "cut_policy",
    **IMPROVEMENT_OPTIONS, **LEARNING_OPTIONS,
}
BOOLEAN_OPTIONS = {"diverse_beam", "compact_forward", "all_fixed_points", "history_beam",
                   "learning_search"} | IMPROVEMENT_FLAGS
ALGORITHMS = {"hybrid", "fixed-point-beam", "reverse-beam", "wildcard-beam", "forward-dfs", "backward-dfs",
              "forward-led", "forward-focused", "chain-dfs", "terminal-dfs", "random", "hill-climb", "annealing", "simple-beam"}
DEFAULT_CONFIG = {
    "algorithm": "hybrid", "initial_only": True, "beam_width": 0,
    "pivot_limit": 2**64 - 1, "beam_extra_depth": 2**64 - 1,
    "dfs_round_nodes": 12000, "diverse_beam": False,
}
COUNTERS = (
    "generated_nodes", "expanded_nodes", "forced_flips", "duplicate_nodes", "size_prunes",
    "label_prunes", "depth_prunes", "depth_cache_hits", "depth_cache_misses", "depth_cache_states", "beam_prunes",
)


def prepare_variants(path):
    data = read_json(path)
    keys(data, {"variants"}, "experiments")
    if not isinstance(data.get("variants"), list) or not data["variants"]:
        raise ValueError("experiments must have a nonempty variants list")
    variants = []
    names = set()
    for variant in data["variants"]:
        keys(variant, {"name", "binary", "config", "args", "build_info"}, "variant")
        name = variant.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name) or name in names:
            raise ValueError(f"invalid or duplicate variant name: {name!r}")
        names.add(name)
        binary = (path.parent / variant["binary"]).resolve(strict=True)
        if not binary.is_file() or not os.access(binary, os.X_OK):
            raise ValueError(f"binary is not executable: {binary}")
        binary_hash = digest(binary)
        build_path = path.parent / variant["build_info"] if "build_info" in variant else binary.with_suffix(".build.json")
        build = read_json(build_path) if "build_info" in variant or build_path.is_file() else None
        if build is not None and build.get("binary_sha256") != binary_hash:
            raise ValueError(f"build metadata does not match binary: {build_path}")

        config_path = path.parent / variant["config"] if "config" in variant else None
        requested = read_json(config_path) if config_path else {}
        keys(requested, OPTIONS.values(), "solver config")
        for key, value in requested.items():
            validate_setting(key, value)
        args = variant.get("args", [])
        if not isinstance(args, list) or any(not isinstance(arg, str) for arg in args):
            raise ValueError("variant args must be a list of strings")
        effective = {**DEFAULT_CONFIG, **requested}
        rest = iter(args)
        for option in rest:
            if option not in OPTIONS:
                raise ValueError(f"unsupported variant argument: {option}")
            key = OPTIONS[option]
            if key in BOOLEAN_OPTIONS:
                effective[key] = True
            elif key in {"algorithm", "cut_policy"}:
                effective[key] = next(rest, "")
            else:
                value = next(rest, "")
                if not re.fullmatch(r"[0-9]+", value):
                    raise ValueError(f"{option} requires an unsigned integer")
                effective[key] = int(value)
        if effective["algorithm"] in {"fixed-point-beam", "reverse-beam", "wildcard-beam", "simple-beam"} and not effective["beam_width"]:
            raise ValueError(f"{name}: beam mode requires positive beam_width")
        if (effective.get("all_fixed_points") or effective.get("history_beam")
                or effective.get("cut_policy", "global") != "global") and effective["algorithm"] != "fixed-point-beam":
            raise ValueError(f"{name}: fixed-point options require fixed-point-beam")
        if effective.get("compact_forward") and effective["algorithm"] not in {
            "hybrid", "forward-dfs", "forward-led", "forward-focused",
        }:
            raise ValueError(f"{name}: compact_forward requires an algorithm with forward DFS")
        if effective.get("learning_search"):
            if (effective["algorithm"] != "fixed-point-beam" or effective.get("cut_policy", "global") != "global"
                    or effective.get("adaptive_cuts")):
                raise ValueError(f"{name}: learning_search requires fixed-point-beam with global cut policy")
            if effective["pivot_limit"] == DEFAULT_CONFIG["pivot_limit"]:
                effective["pivot_limit"] = 4096
            for key, value in {"start_horizon": 120, "stall_rounds": 32, "beam_node_cap": 2000000,
                               "proof_nodes_per_round": 20000, "proof_every": 8, "proof_cache_limit": 250000,
                               "proof_horizon": effective["pivot_limit"]}.items():
                effective.setdefault(key, value)
        config_args = []
        for option, key in OPTIONS.items():
            if key not in effective:
                continue
            validate_setting(key, effective[key])
            if key in BOOLEAN_OPTIONS:
                if effective[key]:
                    config_args.append(option)
            else:
                config_args.extend((option, str(effective[key])))
        variants.append({
            "name": name, "binary": str(binary), "binary_sha256": binary_hash, "build": build,
            "config": requested, "config_sha256": digest(config_path) if config_path else None,
            "args": args, "effective_config": effective, "solver_args": config_args,
        })
    return variants


def validate_setting(key, value):
    if key == "algorithm":
        if not isinstance(value, str) or value not in ALGORITHMS:
            raise ValueError(f"unknown algorithm: {value!r}")
    elif key == "cut_policy":
        if value not in ("global", "restart", "carry"):
            raise ValueError("cut_policy must be global, restart or carry")
    elif key in BOOLEAN_OPTIONS:
        if type(value) is not bool:
            raise ValueError(f"{key} must be boolean")
    else:
        integer(value, key, low=int(key in {"dfs_round_nodes", "proof_every", "stall_rounds"}))


def host_info():
    cpu = platform.processor()
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.is_file():
        for line in cpuinfo.read_text().splitlines():
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    release = platform.release()
    git = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    return {"os": platform.platform(), "cpu": cpu, "logical_cpus": os.cpu_count(),
            "wsl": "microsoft" in release.lower(), "python": platform.python_version(),
            "git_commit": git.stdout.strip() or None}


def metrics_number(value, name):
    if type(value) not in (float, int) or not (0 <= value <= 1e308):
        raise ValueError(f"{name} must be a finite, nonnegative number")
    return value


def validate_metrics(metrics, case, budget, config):
    if type(metrics.get("schema_version")) is not int or metrics["schema_version"] != 1 or metrics.get("status") != "ok":
        raise ValueError("unexpected metrics schema or status")
    initial_score = case.get("initial_score", 0)
    for name, expected in {
        "n": case["n"], "seed": case["seed"], "initial_score": initial_score, **budget,
    }.items():
        value = metrics.get(name)
        if (expected is not None and type(value) is not int) or value != expected:
            raise ValueError(f"metrics {name} differs from input")
    for name, value in config.items():
        default = False if name in {"compact_forward", "all_fixed_points", "history_beam"} else None
        if name == "cut_policy":
            default = "global"
        actual = (metrics.get("improvements", {}).get(name, False if name in IMPROVEMENT_FLAGS else None)
                  if name in IMPROVEMENT_OPTIONS.values() else metrics["config"].get(name, default))
        if name in LEARNING_OPTIONS.values():
            actual = "learning" in metrics if name == "learning_search" else metrics.get("learning", {}).get(name)
        if actual != value or type(actual) is not type(value):
            raise ValueError(f"effective config differs for {name}")
    if config.get("learning_search"):
        learning = metrics["learning"]
        if learning["proof_kind"] != ("wildcard" if case["n"] <= 63 else "concrete"):
            raise ValueError("learning proof kind differs from deck size")
        if not config["proof_nodes_per_round"] and (
            learning["certified_prefix"] is not None or learning["certified_anchor_count"]
            or metrics["improvements"]["proof_attempts"]
        ):
            raise ValueError("proof-disabled trial reported a certificate or proof attempt")
    time_ms = budget["time_limit_ms"]
    nodes = budget["max_generated_nodes"]
    budget_type = ("time_and_nodes" if nodes is not None else "time") if time_ms is not None else "nodes"
    if metrics.get("budget_type") != budget_type:
        raise ValueError("metrics budget type differs from input")
    reason = metrics.get("stop_reason")
    if reason not in {"time_limit", "node_limit", "exhausted"}:
        raise ValueError(f"unexpected stop reason: {reason!r}")
    elapsed = metrics_number(metrics["search_elapsed_ms"], "search_elapsed_ms")
    metrics_number(metrics["cleanup_elapsed_ms"], "cleanup_elapsed_ms")
    if reason == "time_limit" and (time_ms is None or elapsed < time_ms):
        raise ValueError("unexpected time-limit stop")
    if time_ms is not None and elapsed > time_ms + max(50, time_ms * 0.05):
        raise TimeoutError(f"search took {elapsed:.3f} ms for a {time_ms} ms budget")
    for counter in COUNTERS:
        integer(metrics["stats"][counter], counter)
    generated = metrics["stats"]["generated_nodes"]
    if nodes is not None and generated > nodes:
        raise ValueError("generated node limit exceeded")
    if reason == "node_limit" and (nodes is None or generated != nodes):
        raise ValueError("unexpected node-limit stop")
    score = integer(metrics["best_score"], "best_score")
    history = metrics["history"]
    if not isinstance(history, list) or not history or history[0] != {
        "time_ms": 0, "generated_nodes": 0, "score": initial_score,
    }:
        raise ValueError("invalid initial history event")
    previous_time, previous_nodes, previous_score = 0, 0, -1
    for event in history:
        when = metrics_number(event["time_ms"], "history time_ms")
        work = integer(event["generated_nodes"], "history generated_nodes")
        value = integer(event["score"], "history score")
        if not (previous_time <= when <= elapsed and previous_nodes <= work <= generated and previous_score < value):
            raise ValueError("invalid record history")
        if time_ms is not None and when >= time_ms:
            raise ValueError("record adopted after the deadline")
        previous_time, previous_nodes, previous_score = when, work, value
    if previous_score != score or metrics.get("best_permutation_path") != "best.txt":
        raise ValueError("final history or permutation path does not match metrics")
    if metrics.get("peak_rss_kib") is not None:
        integer(metrics["peak_rss_kib"], "peak_rss_kib")


def resume_result(directory, root, case, variant):
    try:
        result = read_json(directory / "result.json")
        if (result["status"] != "ok" or result["variant"] != variant["name"] or
                any(result[key] != value for key, value in case.items())):
            return None
        attempt = (root / result["attempt"]).resolve()
        expected = {"input.json", "metrics.json", "best.txt", "stdout.log", "stderr.log"}
        if "initial_permutation" in case:
            expected.add("initial.txt")
        if attempt.parent != directory or result["sha256"].keys() != expected:
            return None
        if result == read_json(attempt / "result.json") and all(
            digest(attempt / name) == value for name, value in result["sha256"].items()
        ):
            return result
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


def run_case(root, variant, case, plan, resume):
    name = variant["name"]
    directory = root / "runs" / name / case["case_id"]
    if resume and (result := resume_result(directory, root, case, variant)) is not None:
        return result, True
    directory.mkdir(parents=True, exist_ok=True)
    # Every retry has a fresh working directory and keeps earlier diagnostics.
    attempt_number = 1
    while (attempt := directory / f"attempt-{attempt_number:03}").exists():
        attempt_number += 1
    attempt.mkdir()
    budget = plan["budget"]
    initial = case.get("initial_permutation")
    config = {**variant["effective_config"], "initial_only": initial is None}
    command = [str(root / "bin" / name), str(case["n"]), "--benchmark"]
    if initial is None:
        command.append("--initial-only")
        initial = list(range(1, case["n"] + 1))
    else:
        (attempt / "initial.txt").write_text(" ".join(map(str, initial)) + "\n", encoding="ascii")
        command.extend(("--record-start", "initial.txt"))
    command.extend(("--seed", str(case["seed"]), "--metrics-json", "metrics.json", *variant["solver_args"]))
    for key, value in budget.items():
        if value is not None:
            command.extend(("--" + key.replace("_", "-"), str(value)))
    time_ms = budget["time_limit_ms"]
    timeout = (plan["node_timeout_s"] if time_ms is None
               else time_ms / 1000 + plan["process_grace_s"])
    result = {**case, "variant": name, "attempt": str(attempt.relative_to(root)),
              "status": "error", "failure_reason": None, "error": None}
    write_json(attempt / "input.json", {
        **case, "variant": name, "budget": budget, "initial_permutation": initial,
        "argv": command, "config": config, "binary_sha256": variant["binary_sha256"],
        "timeout_seconds": timeout, "verification_timeout_seconds": plan["verification_timeout_s"],
    })
    start = time.perf_counter()
    try:
        with (attempt / "stdout.log").open("wb") as stdout, (attempt / "stderr.log").open("wb") as stderr:
            process = subprocess.run(command, cwd=attempt, stdout=stdout, stderr=stderr, timeout=timeout)
        result["returncode"] = process.returncode
    except subprocess.TimeoutExpired:
        result.update(status="timeout", failure_reason="process_timeout", error=f"exceeded {timeout:g} seconds")
    except OSError as error:
        result.update(failure_reason="process_start", error=str(error))
    result["process_elapsed_ms"] = (time.perf_counter() - start) * 1000
    if result.get("returncode") == 0:
        try:
            metrics = read_json(attempt / "metrics.json")
            validate_metrics(metrics, case, budget, config)
            if plan.get("phase_timing"):
                for key in ("proof_elapsed_ms", "internal_verification_elapsed_ms", "search_other_elapsed_ms"):
                    metrics_number(metrics[key], key)
        except TimeoutError as error:
            result.update(status="timeout", failure_reason="search_overrun", error=str(error))
            result["reported_search_elapsed_ms"] = metrics["search_elapsed_ms"]
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
            result.update(failure_reason="invalid_metrics", error=str(error))
        else:
            start = time.perf_counter()
            try:
                deck = read_permutation(attempt / "best.txt", case["n"])
                if deck != read_permutation(attempt / "stdout.log", case["n"]):
                    raise ValueError("solver stdout differs from best.txt")
                verify(deck, case["n"], metrics["best_score"], plan["verification_timeout_s"])
                learning = metrics.get("learning")
                if learning and learning["reference_permutation"]:
                    verify(learning["reference_permutation"], case["n"], learning["reference_score"],
                           plan["verification_timeout_s"])
                result.update(status="ok", metrics=metrics)
            except TimeoutError as error:
                result.update(status="timeout", failure_reason="verification_timeout", error=str(error))
            except (OSError, ValueError) as error:
                result.update(failure_reason="invalid_permutation", error=str(error))
            result["verification_elapsed_ms"] = (time.perf_counter() - start) * 1000
    elif (result.get("returncode") == 2 and case["n"] > 63 and
          variant["effective_config"]["algorithm"] == "wildcard-beam" and
          (attempt / "stderr.log").read_bytes() == b"unsupported: wildcard-beam requires N <= 63\n"):
        result.update(status="unsupported", failure_reason="wildcard_size_limit", error="wildcard-beam requires N <= 63")
    elif result["failure_reason"] is None:
        result.update(failure_reason="nonzero_exit", error=f"exit code {result['returncode']}")
    result["sha256"] = {file.name: digest(file) for file in attempt.iterdir() if file.is_file()}
    write_json(attempt / "result.json", result)
    write_json(directory / "result.json", result)
    return result, False


def run(root, plan, cases, resume, progress=False):
    manifest_path = root / "manifest.json"
    cases_path = root / "cases.json"
    if manifest_path.exists():
        if not resume:
            raise ValueError("output already contains a run; choose another --out or use --resume")
        if read_json(manifest_path)["plan"] != plan or read_json(cases_path) != cases:
            raise ValueError("run plan, case list, or binary hash changed; choose another --out")
    else:
        prior_files = {path.name for path in root.iterdir()} - {".lock"}
        if prior_files and not (resume and prior_files == {"cases.json"} and read_json(cases_path) == cases):
            raise ValueError("output directory is not empty and has no manifest")
        write_json(cases_path, cases)
        write_json(manifest_path, {"schema_version": 1, "created_at": datetime.now(timezone.utc).isoformat(),
                                   "host": host_info(), "plan": plan})
    variants = plan["variants"]
    (root / "bin").mkdir(exist_ok=True)
    for variant in variants:
        snapshot = root / "bin" / variant["name"]
        if not snapshot.is_file() or digest(snapshot) != variant["binary_sha256"]:
            temporary = snapshot.with_suffix(".tmp")
            shutil.copy2(variant["binary"], temporary)
            if digest(temporary) != variant["binary_sha256"]:
                temporary.unlink()
                raise ValueError(f"binary changed while copying: {variant['binary']}")
            temporary.replace(snapshot)

    def run_pair(task):
        return run_case(root, *task, plan, resume)

    def order(index, case):
        if plan.get("variant_order") != "rotate-by-repeat":
            return variants if index % 2 == 0 else reversed(variants)
        # Across repeated seeds at each N, every setting runs in every position.
        offset = case["repeat_id"] % len(variants)
        return variants[offset:] + variants[:offset]

    tasks = [(variant, case) for index, case in enumerate(cases) for variant in order(index, case)]
    completed = []

    def collect(results):
        for row, reused in results:
            completed.append((row, reused))
            if progress and len(completed) % len(variants) == 0:
                print(f"[{len(completed) // len(variants)}/{len(cases)}] {row['case_id']}", flush=True)

    if plan["jobs"] == 1:
        collect(map(run_pair, tasks))
    else:
        with ThreadPoolExecutor(max_workers=plan["jobs"]) as executor:
            collect(executor.map(run_pair, tasks))
    rows = [row for row, _ in completed]
    write_summary(root, rows)
    statuses = Counter(row["status"] for row in rows)
    print(f"{len(rows)} trials, {sum(reused for _, reused in completed)} reused, {dict(statuses)}")
    return int(any(status not in {"ok", "unsupported"} for status in statuses))


def positive_seconds(value):
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("must be positive and finite")
    return seconds


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preset", default="smoke")
    parser.add_argument("--presets", type=Path, default=PRESETS)
    parser.add_argument("--master-seed", type=int, default=1)
    parser.add_argument("--time-limit-ms", type=int)
    parser.add_argument("--max-generated-nodes", type=int, help="node-only unless --time-limit-ms is also set")
    parser.add_argument("--variants", type=Path, default=DEFAULT_VARIANTS)
    parser.add_argument("--variant", action="append", help="run only this named setting; repeat to select multiple")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--process-grace-seconds", type=positive_seconds, default=2)
    parser.add_argument("--node-timeout-seconds", type=positive_seconds, default=30)
    parser.add_argument("--verification-timeout-seconds", type=positive_seconds, default=5)
    args = parser.parse_args()
    try:
        integer(args.master_seed, "master seed")
        integer(args.jobs, "jobs", 1)
        budget, cases = load_preset(args.presets, args.preset, args.master_seed,
                                    args.time_limit_ms, args.max_generated_nodes)
        variants = prepare_variants(args.variants.resolve())
        if args.variant:
            available = {variant["name"] for variant in variants}
            unknown = set(args.variant) - available
            if unknown:
                raise ValueError(f"unknown variants: {', '.join(sorted(unknown))}")
            variants = [variant for variant in variants if variant["name"] in args.variant]
        plan = {"preset": args.preset, "master_seed": args.master_seed, "budget": budget,
                "jobs": args.jobs, "process_grace_s": args.process_grace_seconds,
                "node_timeout_s": args.node_timeout_seconds, "verification_timeout_s": args.verification_timeout_seconds,
                "variants": variants}
        root = args.out.resolve()
        root.mkdir(parents=True, exist_ok=True)
        with (root / ".lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError(f"another runner is using {root}") from None
            return run(root, plan, cases, args.resume)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.exit(2, f"error: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
