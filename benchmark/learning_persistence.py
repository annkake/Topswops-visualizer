"""Compare continued search, checkpoint restore, and a fresh scheduler."""

import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from .benchmark import ROOT, host_info, validate_metrics
from .common import digest, read_json, write_json
from .improved_compare import FLAGS
from .results import write_summary
from .verify import read_permutation, verify


def driver(binaries):
    source = ROOT / "benchmark/learning_session.cpp"
    baseline = read_json(binaries / "learning/topswops.build.json")
    directory = binaries / f"session-{digest(source)}"
    executable = directory / "learning-session"
    if not executable.exists():
        with tempfile.TemporaryDirectory(dir=binaries) as tmp:
            work = Path(tmp) / "session"
            work.mkdir()
            command = ["g++", *FLAGS, "-I", str(binaries / "learning"), str(source), "-o", "learning-session"]
            subprocess.run(command, cwd=work, check=True)
            write_json(work / "build.json", {
                **baseline, "argv": command, "binary_sha256": digest(work / "learning-session"),
                "sources_sha256": {**baseline["sources_sha256"], source.name: digest(source)},
                "compiler": subprocess.check_output(["g++", "--version"], text=True).strip(),
            })
            work.rename(directory)
    info = read_json(directory / "build.json")
    if digest(executable) != info["binary_sha256"]:
        raise ValueError("state driver hash mismatch")
    return executable, info


def run_leg(directory, executable, case, width, ms, deck, score, seed, source_state=None):
    directory.mkdir(parents=True, exist_ok=True)
    proposal = {"n": case["n"], "seed": seed, "ms": ms, "initial_score": score, "initial_permutation": deck,
                "beam_width": width, "restored_sha256": digest(source_state) if source_state else None}
    done = directory / "done.json"
    if done.is_file():
        saved = read_json(done)
        attempt = directory / saved["attempt"]
        if saved["input"] != proposal:
            raise ValueError(f"phase input changed in {directory}")
        if all((attempt / file).is_file() and digest(attempt / file) == value for file, value in saved["files"].items()):
            return attempt, saved["process_ms"]

    number = 1
    while (attempt := directory / f"attempt-{number:03}").exists():
        number += 1
    attempt.mkdir()
    (attempt / "initial.txt").write_text(" ".join(map(str, deck)) + "\n", encoding="ascii")
    if source_state:
        shutil.copyfile(source_state, attempt / "restore.bin")
    cmd = [str(executable), str(case["n"]), str(seed), str(width), str(ms),
           "initial.txt", "restore.bin" if source_state else "-"]
    write_json(attempt / "input.json", {**proposal, "argv": cmd, "binary_sha256": digest(executable)})
    start = time.perf_counter()
    with (attempt / "stdout.log").open("wb") as stdout, (attempt / "stderr.log").open("wb") as stderr:
        subprocess.run(cmd, cwd=attempt, stdout=stdout, stderr=stderr, timeout=ms / 1000 + 30, check=True)
    process_ms = (time.perf_counter() - start) * 1000
    metrics = read_json(attempt / "metrics.json")
    validate_metrics(metrics, {**case, "seed": seed, "initial_score": score},
                     {"time_limit_ms": ms, "max_generated_nodes": None},
                     {"algorithm": "fixed-point-beam", "initial_only": False, "beam_width": width, "pivot_limit": 1500,
                      "all_fixed_points": True, "flat_beam": True, "learning_search": True, "start_horizon": 120,
                      "stall_rounds": 32, "beam_node_cap": 2000000, "proof_nodes_per_round": 20000, "proof_every": 8,
                      "proof_horizon": 1500, "proof_cache_limit": 250000})
    best = read_permutation(attempt / "best.txt", case["n"])
    if best != read_permutation(attempt / "stdout.log", case["n"]):
        raise ValueError("state experiment stdout differs from best.txt")
    verify(best, case["n"], metrics["best_score"], 120)
    for info in (metrics["learning"], read_json(attempt / "loaded.json")["learning"]):
        if info["reference_permutation"]:
            verify(info["reference_permutation"], case["n"], info["reference_score"], 120)
    if not (attempt / "state.bin").is_file():
        raise ValueError("state driver did not save a checkpoint")
    write_json(done, {"input": proposal, "attempt": attempt.name, "process_ms": process_ms,
                      "files": {file.name: digest(file) for file in attempt.iterdir()}})
    return attempt, process_ms


def result_row(directory, case, name, final, first=None):
    attempt, process_ms = final
    metrics = read_json(attempt / "metrics.json")
    timing = read_json(attempt / "lifecycle.json")
    loaded = read_json(attempt / "loaded.json")
    if first:
        first_dir, first_process_ms = first
        phase = read_json(first_dir / "metrics.json")
        offset_ms = min(phase["search_elapsed_ms"], phase["time_limit_ms"])
        offset_nodes = phase["stats"]["generated_nodes"]
        metrics["history"] = phase["history"] + [
            {**entry, "time_ms": offset_ms + entry["time_ms"], "generated_nodes": offset_nodes + entry["generated_nodes"]}
            for entry in metrics["history"][1:]
        ]
        metrics["initial_score"] = phase["initial_score"]
        metrics["process_phase_two_start_score"] = phase["best_score"]
        for key in ("time_limit_ms", "search_elapsed_ms", "cleanup_elapsed_ms"):
            metrics[key] += phase[key]
        for key in metrics["stats"].keys() - {"depth_cache_states"}:
            metrics["stats"][key] += phase["stats"][key]
        if phase["peak_rss_kib"] is not None and metrics["peak_rss_kib"] is not None:
            metrics["peak_rss_kib"] = max(phase["peak_rss_kib"], metrics["peak_rss_kib"])
        process_ms += first_process_ms
        metrics["first_save_ms"] = read_json(first_dir / "lifecycle.json")["save_ms"]
        metrics["first_phase_metrics_path"] = str((first_dir / "metrics.json").relative_to(directory))
    metrics.update(timing)
    metrics["restored_proof_states"] = loaded["improvements"]["proof_cache_states"]
    metrics["restored_anchor_visits"] = loaded["learning"]["anchor_visits"]
    metrics["restored_unique_anchors"] = loaded["learning"]["unique_anchor_visits"]
    metrics["restored_certified_prefix"] = loaded["learning"]["certified_prefix"]
    loaded_deck = loaded["learning"]["reference_permutation"]
    metrics["restored_matching_reference"] = bool(loaded_deck and loaded_deck == read_permutation(
        attempt / "initial.txt", case["n"]))
    metrics["saved_state_bytes"] = (attempt / "state.bin").stat().st_size
    return {**case, "variant": name, "status": "ok", "failure_reason": None, "error": None,
            "process_elapsed_ms": process_ms, "attempt": str(attempt.relative_to(directory)), "metrics": metrics}


def compare_persistence(root, binaries, group, width, budget, cases, flags):
    from .learning_compare import report
    executable, metadata = driver(binaries)
    directory = root / "persistence" / group / f"w{width}" / f"{budget}ms"
    directory.mkdir(parents=True, exist_ok=True)
    plan = {"preset": f"persistence/{group}", "budget": {"time_limit_ms": budget, "max_generated_nodes": None},
            "width": width, "driver": metadata, "solver_args": flags, "phase_two_seed_xor": 0x9E3779B97F4A7C15,
            "additional_comparisons": [["fresh", "resume"]], "stratify_by_proof_kind": True}
    manifest = directory / "manifest.json"
    case_file = directory / "cases.json"
    if manifest.exists():
        if read_json(manifest)["plan"] != plan or read_json(case_file) != cases:
            raise ValueError("state experiment plan changed; use a fresh --out")
    else:
        if case_file.exists() and read_json(case_file) != cases:
            raise ValueError("state experiment cases changed; use a fresh --out")
        write_json(case_file, cases)
        write_json(manifest, {"schema_version": 1, "host": host_info(), "plan": plan})
    rows = []
    for i, case in enumerate(cases):
        slot = directory / "runs" / case["case_id"]
        deck, score, seed = case["initial_permutation"], case["initial_score"], case["seed"]
        if i % 2 == 0:
            continuous = run_leg(slot / "continuous", executable, case, width, budget, deck, score, seed)
        first = run_leg(slot / "first", executable, case, width, budget // 2, deck, score, seed)
        parent = read_permutation(first[0] / "best.txt", case["n"])
        parent_score = read_json(first[0] / "metrics.json")["best_score"]
        for name in (("resume", "fresh") if i % 2 == 0 else ("fresh", "resume")):
            state = first[0] / "state.bin" if name == "resume" else None
            final = run_leg(slot / name, executable, case, width, budget // 2, parent, parent_score,
                            seed ^ plan["phase_two_seed_xor"], state)
            rows.append(result_row(directory, case, name, final, first))
        if i % 2:
            continuous = run_leg(slot / "continuous", executable, case, width, budget, deck, score, seed)
        rows.append(result_row(directory, case, "continuous", continuous))
        print(f"[{i + 1}/{len(cases)}] {case['case_id']} persistence", flush=True)
    write_summary(directory, rows)
    report(directory, "continuous")
    return 0
