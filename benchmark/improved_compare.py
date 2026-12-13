"""Build and compare solver.zip and solver_improved.zip on matched cases."""

import argparse
import fcntl
from pathlib import Path
import subprocess
import tempfile
from zipfile import BadZipFile, ZipFile

from .analyze import analyze, html_report
from .benchmark import ROOT, prepare_variants, run
from .cases import generate
from .common import atomic_text, digest, integer, read_json, write_json
from .record_tune import load_starts
from .verify import read_permutation, verify

ARCHIVES = {"old": "solver.zip", "improved": "solver_improved.zip"}
SOURCES = ("topswops.cpp", "benchmark.hpp", "comparison.hpp", "terminal_chain.hpp")
FLAGS = ("-O3", "-std=c++17", "-DNDEBUG")
SIZES = [31, 39, 50, 63, 64, 100, 128, 256, 512]
SMALL = [31, 39, 50, 63]
COMMON = ["--algorithm", "fixed-point-beam", "--all-fixed-points", "--pivot-limit", "120"]


def build(root, archive_names=ARCHIVES, extra_files=None):
    dest = root / "build"
    extra_files = extra_files if extra_files is not None else {"improved": ("test_improvements.cpp",)}
    archives = {name: ROOT / path for name, path in archive_names.items()}
    hashes = {name: digest(path) for name, path in archives.items()}
    if dest.exists():
        for name, value in hashes.items():
            info = read_json(dest / name / "topswops.build.json")
            if (info["archive_sha256"] != value or digest(dest / name / "topswops") != info["binary_sha256"]
                    or any(digest(dest / name / file) != expected for file, expected in info["sources_sha256"].items())):
                raise ValueError("archive, frozen sources or binary changed; use a fresh --out")
        return dest
    with tempfile.TemporaryDirectory(dir=root) as temp:
        stage = Path(temp) / "build"
        for name, path in archives.items():
            source = stage / name
            source.mkdir(parents=True)
            with ZipFile(path) as archive:
                files = SOURCES + extra_files.get(name, ())
                for file in files:
                    (source / file).write_bytes(archive.read(f"solver/{file}"))
            if digest(path) != hashes[name]:
                raise ValueError(f"{path.name} changed during extraction")
            command = ["g++", *FLAGS, "topswops.cpp", "-o", "topswops"]
            subprocess.run(command, cwd=source, check=True)
            write_json(source / "topswops.build.json", {
                "archive": path.name, "archive_sha256": hashes[name], "argv": command,
                "compiler": subprocess.check_output(["g++", "--version"], text=True).strip(),
                "sources_sha256": {file: digest(source / file) for file in files},
                "binary_sha256": digest(source / "topswops"),
            })
        stage.rename(dest)
    return dest


def frozen_starts(root, sizes):
    path = root / "starts.json"
    if not path.exists():
        records = ROOT / "records.tsv"
        table_hash = digest(records)
        starts = {str(n): {"deck": deck, "score": score, "source": "records.tsv"}
                  for n, (deck, score) in load_starts(records, sizes).items()}
        if digest(records) != table_hash:
            raise ValueError("records.tsv changed while freezing the input")
        if "39" in starts and starts["39"]["score"] < 1347:
            deck = read_permutation(ROOT / "research/data/n39-1347.txt", 39)
            starts["39"] = {"deck": deck, "score": verify(deck, 39, 1347), "source": "research/data/n39-1347.txt"}
        write_json(path, {"records_sha256": table_hash, "starts": starts})
    saved = read_json(path)["starts"]
    if set(saved) != {str(n) for n in sizes}:
        raise ValueError("the frozen N list differs; use a fresh --out")
    for n in sizes:
        verify(saved[str(n)]["deck"], n, saved[str(n)]["score"], 120)
    return saved


def cases_for(starts, sizes, split, repeats, seed):
    inputs = {}
    for n in sizes:
        source = starts[str(n)]
        deck, reference = source["deck"].copy(), source["score"]
        # Include the known N=39 join in the recovery task. Else remove a
        # deterministic prefix of the record, retaining at least half its flips.
        cut = ((114 if n == 39 and source["source"] == "research/data/n39-1347.txt" else min(128, reference // 2))
               if split == "recovery" else 0)
        for _ in range(cut):
            k = deck[0]
            deck[:k] = reversed(deck[:k])
        verify(deck, n, reference - cut, 120)
        inputs[n] = {"initial_permutation": deck, "initial_score": reference - cut,
                     "reference_score": reference, "start_cut": cut}
    return [{**case, **inputs[case["n"]]} for case in generate(sizes, repeats, seed, f"improved-{split}")]


def settings(suite):
    if suite == "parity":
        return [("baseline", "old", 128, []), ("improved-control", "improved", 128, []),
                ("flat", "improved", 128, ["--flat-beam"])], []
    if suite == "core":
        return [("baseline", "old", 128, []), ("flat", "improved", 128, ["--flat-beam"]),
                ("old-wide", "old", 10000, []), ("flat-wide", "improved", 10000, ["--flat-beam"])], [
                    ["old-wide", "flat-wide"], ["flat", "flat-wide"],
                ]
    flat = ["--flat-beam"]
    carry = [*flat, "--history-beam", "--cut-policy", "carry"]
    return [
        ("baseline", "improved", 128, flat),
        ("proof", "improved", 128, [*flat, "--proof-nodes", "20000", "--proof-every", "8", "--proof-horizon", "64",
                                  "--proof-cache", "250000"]),
        ("split", "improved", 128, [*flat, "--split-bound"]),
        ("reachable", "improved", 128, [*flat, "--reachable-bound"]),
        ("carry", "improved", 128, carry),
        ("adaptive", "improved", 128, [*carry, "--adaptive-cuts"]),
    ], [["carry", "adaptive"]]


def verify_parity(directory, rows, description="old, improved with flags off, and flat"):
    reference = {}
    for row in rows:
        m = row["metrics"]
        value = (m["best_score"], m["stats"], m["stop_reason"],
                 [(event["generated_nodes"], event["score"]) for event in m["history"]],
                 (directory / row["attempt"] / "best.txt").read_bytes())
        if row["case_id"] in reference and reference[row["case_id"]] != value:
            raise ValueError(f"node-budget parity differs for {row['case_id']} / {row['variant']}")
        reference[row["case_id"]] = value
    print(f"{len(reference)} fixed-node cases matched for {description}", flush=True)


def compare(root, binaries, starts, suite, split, sizes, repeats, seed, budgets):
    settings_list, contrasts = settings(suite)
    config = root / f"variants-{suite}.json"
    write_json(config, {"variants": [
        {"name": name, "binary": str(binaries / binary / "topswops"),
         "args": [*COMMON, "--beam-width", str(width), *args]}
        for name, binary, width, args in settings_list
    ]})
    variants = prepare_variants(config)
    cases = cases_for(starts, sizes, split, repeats, seed)
    failed = False
    for time_ms in budgets:
        directory = root / suite / split / (f"{time_ms}ms" if time_ms else "100000nodes")
        directory.mkdir(parents=True, exist_ok=True)
        plan = {
            "preset": f"{suite}/{split}", "master_seed": seed,
            "budget": {"time_limit_ms": time_ms, "max_generated_nodes": None if time_ms else 100000},
            "jobs": 1, "process_grace_s": 2, "node_timeout_s": 30, "verification_timeout_s": 120,
            "variants": variants, "variant_order": "rotate-by-repeat", "additional_comparisons": contrasts,
        }
        print(f"{directory} ({len(cases) * len(variants)} trials)", flush=True)
        status = run(directory, plan, cases, resume=True, progress=True)
        failed |= bool(status)
        summary, manifest = (read_json(directory / file) for file in ("summary.json", "manifest.json"))
        if suite == "parity" and not status:
            verify_parity(directory, summary["trials"])
        result = analyze(summary, manifest, "baseline")
        write_json(directory / "analysis.json", result)
        atomic_text(directory / "report.html", lambda stream: stream.write(html_report(summary, manifest, cases, result)))
        print(directory / "report.html", flush=True)
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", choices=("core", "ablations"), default="core")
    parser.add_argument("--starts", choices=("both", "records", "recovery"), default="both")
    parser.add_argument("--smoke", action="store_true", help="regression, fixed-node parity and brief time trials")
    parser.add_argument("--repeats", type=int)
    parser.add_argument("--time-ms", type=int, nargs="+")
    parser.add_argument("--master-seed", type=int, default=20261213)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        sizes = [39, 63, 64, 100] if args.smoke else SIZES if args.suite == "core" else SMALL
        repeats = integer(args.repeats if args.repeats is not None else (1 if args.smoke else 12), "repeats", 1)
        seed = integer(args.master_seed, "master seed")
        budgets = args.time_ms or ([40] if args.smoke else [1000, 30000])
        if len(set(budgets)) != len(budgets):
            raise ValueError("duplicate time budgets")
        for budget in budgets:
            integer(budget, "time budget", 1)
        output_name = "smoke" if args.smoke else args.suite
        root = (args.out or ROOT / "benchmark/results/solver-improved" / output_name).resolve()
        root.mkdir(parents=True, exist_ok=True)
        with (root / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            binaries = build(root)
            starts = frozen_starts(root, sizes)
            groups = ("records", "recovery") if args.starts == "both" else (args.starts,)
            status = 0
            if args.smoke:
                with tempfile.TemporaryDirectory(dir=root) as temp:
                    executable = Path(temp) / "test-improvements"
                    subprocess.run(["g++", "-O2", "-std=c++17", "test_improvements.cpp", "-o", executable],
                                   cwd=binaries / "improved", check=True)
                    subprocess.run([executable], check=True)
                status |= compare(root, binaries, starts, "parity", "recovery", sizes, repeats, seed, [None])
                for suite in ("core", "ablations"):
                    for group in groups:
                        supported = sizes if suite == "core" else [n for n in sizes if n <= 63]
                        status |= compare(root, binaries, starts, suite, group, supported, repeats, seed, budgets)
            else:
                for group in groups:
                    status |= compare(root, binaries, starts, args.suite, group, sizes, repeats, seed, budgets)
            return status
    except KeyboardInterrupt:
        parser.exit(130, "Interrupted. Rerun the same command to continue.\n")
    except (OSError, ValueError, KeyError, BadZipFile, subprocess.CalledProcessError) as error:
        parser.exit(2, f"error: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
