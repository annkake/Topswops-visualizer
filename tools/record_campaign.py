"""Run and resume a wall-time-limited Topswops record campaign on Linux/WSL."""
import argparse
import fcntl
import math
import os
import random
import shutil
import signal
import subprocess
import time
from pathlib import Path

from benchmark.common import atomic_text, digest, read_json, write_json
from tools import records

ROOT = records.ROOT
DEFAULT = ROOT / "work/record-30h"
BIN = ROOT / "work/bin"


def itinerary(sweep):
    sizes = [n for n in range(len(records.EXACT) + 1, records.MAX_N + 1) if n != 39]
    random.Random(1347 + sweep).shuffle(sizes)
    tasks = []
    for i, n in enumerate(sizes):
        if i % 32 == 0:
            tasks.append((39, ("fixed", "hybrid", "forward")[(i // 32 + sweep) % 3]))
        tasks.append((n, ("hybrid", "forward")[(n + sweep) % 2]))
    return tasks


def settings(method):
    if method == "fixed":
        return ["--algorithm", "fixed-point-beam", "--beam-width", "128", "--pivot-limit", "160", "--diverse-beam"]
    if method == "forward":
        return ["--beam-width", "128", "--beam-percent", "0", "--forward-percent", "100",
                "--forward-bound", "--nodes", "3000"]
    return ["--beam-width", "1800", "--nodes", "12000", "--diverse-beam"]


def recover(table):
    # Metrics are only a cheap filter. Replay any candidate before adopting it.
    candidates = []
    for p in (ROOT / "benchmark/results").glob("**/metrics.json"):
        try:
            m = read_json(p)
            n, s = m["n"], m["best_score"]
            if n in table and s > table[n][0]:
                candidates.append((s, n, p.parent / "best.txt"))
        except (ValueError, KeyError, OSError, TypeError):
            continue
    for s, n, path in sorted(candidates, reverse=True):
        if s <= table[n][0] or not path.is_file():
            continue
        try:
            deck = records.read_candidate(path)
        except (ValueError, OSError) as exc:
            print(f"Skipping {path}: {exc}", flush=True)
            continue
        if len(deck) != n or records.score(deck) != s:
            print(f"Skipping invalid result {path}", flush=True)
            continue
        records.offer(table, deck)
    for p in ("work/n39/best.txt", "work/n39/fixed-best.txt", "work/n50-day/best.txt"):
        path = ROOT / p
        if path.is_file():
            records.offer(table, records.read_candidate(path))


def save_best(out, table, baseline):
    records.write_table(out / "best.tsv", table)
    gains = {}
    for n, (score, deck) in table.items():
        if score > baseline[n][0]:
            gains[n] = score - baseline[n][0]
            path = out / "improved" / f"N{n:03d}.txt"
            content = " ".join(map(str, deck)) + "\n"
            if not path.exists() or path.read_text() != content:
                atomic_text(path, lambda stream: stream.write(content))
    write_json(out / "gains.json", {"updated_sizes": len(gains), "gains": gains, "n39_score": table[39][0]})


def prepare(out):
    for name in ("improved", "checkpoints"):
        (out / name).mkdir(exist_ok=True)
    cache = {}
    start = out / "start.tsv"
    baseline = records.read_table(start if start.exists() else ROOT / "records.tsv", verified=cache)
    if not start.exists():
        records.write_table(start, baseline)
    if (out / "best.tsv").exists():
        table = records.read_table(out / "best.tsv", verified=cache)
        if any(table[n][0] < baseline[n][0] for n in table):
            raise ValueError("private table is weaker than the starting snapshot")
    else:
        table = baseline.copy()
        recover(table)
    save_best(out, table, baseline)
    return baseline, table, cache


def status(out):
    gains = read_json(out / "gains.json")
    s = read_json(out / "state.json")
    print(f"{s['phase']}: {s['elapsed']/3600:.2f}/{s['hours']:g} h; "
          f"{s['sweep']} sweeps finished, {s['cursor']} tasks into next sweep; "
          f"{gains['updated_sizes']} improved sizes; N=39 {gains['n39_score']}", flush=True)


def campaign(args, out, lock):
    # Freeze both executables so rebuilding another solver during a 30 h run
    # cannot change the code used by later slices.
    binaries = out / "bin"
    binaries.mkdir(exist_ok=True)
    build = out / "build.json"
    if not build.exists():
        subprocess.run(["make", "all"], cwd=ROOT, check=True)
        hashes = {}
        for name in ("topswops", "chain_seeds"):
            shutil.copy2(BIN / name, binaries / name)
            hashes[name] = digest(binaries / name)
        write_json(build, hashes)
    elif any(digest(binaries / name) != value for name, value in read_json(build).items()):
        raise ValueError("campaign executable differs from its saved build")
    baseline, table, cache = prepare(out)
    path = out / "state.json"
    state = read_json(path) if path.exists() else {
        "elapsed": 0, "hours": args.hours, "sweep": 0, "cursor": 0,
        "next_chain": 600, "chains": 0, "chain_inputs": {}, "phase": "prepared",
    }
    state.update(hours=args.hours, jobs=args.jobs, slice_seconds=args.slice_seconds)
    write_json(path, state)
    if args.prepare or state["elapsed"] >= args.hours * 3600:
        status(out)
        return

    began = time.monotonic()
    prior = state["elapsed"]
    end = began + args.hours * 3600 - prior
    stopping = False
    children = []
    def stop(*_):
        nonlocal stopping
        stopping = True
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)

    def persist(phase):
        state.update(elapsed=prior + time.monotonic() - began, phase=phase)
        write_json(path, state)

    def launch(command, seconds, stdout=subprocess.DEVNULL):
        # The external timer bounds the child's lifetime even if the driver dies.
        child = subprocess.Popen(["timeout", "--preserve-status", "--signal=INT", "--kill-after=15s",
                                  f"{seconds:.3f}s", *map(str, command)], cwd=ROOT,
                                 stdout=stdout, stderr=log, start_new_session=True,
                                 pass_fds=(lock.fileno(),))
        children.append(child)

    def interrupt_children():
        for child in children:
            if child.poll() is None:
                try:
                    os.killpg(child.pid, signal.SIGINT)
                except ProcessLookupError:
                    pass

    def wait(phase):
        persist(phase)
        saved = time.monotonic()
        while any(child.poll() is None for child in children):
            if stopping or time.monotonic() >= end:
                interrupt_children()
                break
            if time.monotonic() - saved >= 10:
                persist(phase)
                saved = time.monotonic()
            time.sleep(0.25)
        return [child.wait() for child in children]

    with (out / "solvers.log").open("ab") as log:
        try:
            while not stopping and time.monotonic() < end:
                elapsed = prior + time.monotonic() - began
                if elapsed >= state["next_chain"]:
                    mode = "--long-tails" if state["chains"] % 2 == 0 else "--wide-chain"
                    key = digest(out / "best.tsv")
                    if state["chain_inputs"].get(mode) != key:
                        # Search workers have completed their wave. The input is stable.
                        with (out / "chain.partial.tsv").open("wb") as dst:
                            launch([binaries / "chain_seeds", out / "best.tsv", mode],
                                   min(1800, max(0.001, end - time.monotonic())), dst)
                            code, = wait("chain " + mode)
                        children.clear()
                        if code == 0:
                            merged = records.read_table(out / "chain.partial.tsv", verified=cache)
                            if any(merged[n][0] < table[n][0] for n in table):
                                raise ValueError("chain would decrease a record")
                            table = merged
                            save_best(out, table, baseline)
                            state["chain_inputs"][mode] = key
                        elif code not in (-signal.SIGINT, 130, 137, -signal.SIGKILL):
                            raise RuntimeError(f"chain failed ({code}); see solvers.log")
                    if not stopping:
                        state["chains"] += 1
                        state["next_chain"] = elapsed + 3 * 3600
                    persist("running")
                    continue

                tasks = itinerary(state["sweep"])
                cursor = state["cursor"]
                wave = tasks[cursor:cursor + args.jobs]
                seconds = min(args.slice_seconds, max(.001, end - time.monotonic()))
                state["launches"] = state.get("launches", 0) + 1
                persist("starting wave")
                for i, (n, method) in enumerate(wave):
                    checkpoint = out / "checkpoints" / f"N{n:03d}.txt"
                    seed = 1 + state["launches"] * 16 + i
                    launch([binaries / "topswops", n, "--records", out / "best.tsv", "--checkpoint", checkpoint,
                            "--forever", "--seed", seed, *settings(method)], seconds)
                codes = wait("search " + ",".join(str(n) for n, _ in wave))
                children.clear()
                changed = False
                for (n, _), code in zip(wave, codes):
                    checkpoint = out / "checkpoints" / f"N{n:03d}.txt"
                    if checkpoint.is_file():
                        deck = records.read_candidate(checkpoint)
                        if len(deck) != n:
                            raise ValueError(f"wrong size in {checkpoint}")
                        if deck != table[n][1]:
                            accepted, _ = records.offer(table, deck)
                            changed |= accepted
                if changed:
                    save_best(out, table, baseline)
                if not stopping and time.monotonic() < end and any(code != 0 for code in codes):
                    raise RuntimeError(f"solver failed {codes}; see {out}/solvers.log")
                if not stopping:
                    state["cursor"] += len(wave)
                    if state["cursor"] == len(tasks):
                        state["sweep"] += 1
                        state["cursor"] = 0
                persist("running")
                status(out)
        finally:
            interrupt_children()
            for child in children:
                child.wait()
            persist("finished" if time.monotonic() >= end else "paused")
    status(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT)
    parser.add_argument("--hours", type=float, default=30, help="total active campaign wall hours")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--slice-seconds", type=float, default=120)
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--prepare", action="store_true")
    actions.add_argument("--status", action="store_true")
    args = parser.parse_args()
    if (not 1 <= args.jobs <= 16 or not math.isfinite(args.hours) or args.hours <= 0 or
            not math.isfinite(args.slice_seconds) or args.slice_seconds <= 0):
        parser.error("use 1..16 workers and positive, finite durations")
    out = args.out.resolve()
    if args.status:
        status(out)
        return
    out.mkdir(parents=True, exist_ok=True)
    with (out / "campaign.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.exit(1, f"another campaign is active in {out}\n")
        campaign(args, out, lock)


if __name__ == "__main__":
    main()
