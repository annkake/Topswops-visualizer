"""Run a resumable, wall-time-limited Topswops production campaign."""

import argparse
from collections import Counter
import csv
import fcntl
import json
import math
import os
from pathlib import Path
import random
import re
import signal
import subprocess
import tempfile
import time

from benchmark.common import atomic_text, digest, read_json, write_json
from benchmark.improved_compare import build
from . import records
from .record_import import table_rows

ROOT = records.ROOT
DEFAULT = ROOT / "work/record-18h"
FLAGS = ("-O3", "-DNDEBUG", "-march=native", "-std=c++17")
TARGET = {"A": .30, "C": .20, "F": .10, "R": .20, "chain": .20}
PHASES = ("coverage", "adaptive", "diversify", "final")
ARCHIVE_SIZE = 3
STATE_BYTES = 256 * 1024 * 1024


def build_workers(out):
    source = build(out, {"learning": "solver_learning.zip"}, {"learning": (
        "chain_seeds.cpp", "test_learning.cpp", "test_improvements.cpp")}) / "learning"
    dest = out / "bin-production"
    inputs = {"archive": digest(ROOT / "solver_learning.zip"), "worker": digest(ROOT / "tools/record_worker.cpp"),
              "chain": digest(ROOT / "tools/record_chain.cpp"),
              "flags": list(FLAGS)}
    if dest.exists():
        metadata = read_json(dest / "build.json")
        if metadata["inputs"] != inputs or any(digest(dest / name) != key for name, key in metadata["binaries"].items()):
            raise ValueError("campaign build changed; choose a fresh --out")
        return dest
    commands = {
        "worker": ["g++", *FLAGS, "-I", str(source), str(ROOT / "tools/record_worker.cpp"), "-o", "worker"],
        "chain": ["g++", *FLAGS, "-I", str(source), str(ROOT / "tools/record_chain.cpp"), "-o", "chain"],
    }
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp) / "bin"
        stage.mkdir()
        for command in commands.values():
            subprocess.run(command, cwd=stage, check=True)
        write_json(stage / "build.json", {"inputs": inputs, "commands": commands,
                   "compiler": subprocess.check_output(["g++", "--version"], text=True).splitlines()[0],
                   "binaries": {name: digest(stage / name) for name in commands}})
        stage.rename(dest)
    return dest


def proc_token(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def archive_deck(path, deck):
    atomic_text(path, lambda stream: stream.write(" ".join(map(str, deck)) + "\n"))


def stats():
    return {"seconds": 0, "trials": 0, "hits": 0, "gain": 0, "relative": 0, "failures": 0, "last": 0,
            "last_hit": 0, "visits": 0, "unique_visits": 0, "proof_attempts": 0, "proof_incomplete": 0,
            "proof_nodes": 0, "proof_hits": 0, "depth_hits": 0, "cpu_seconds": 0, "peak_rss_kib": 0,
            "restored_visits": 0, "restored_proof_states": 0, "peak_proof_states": 0,
            "parents": [], "updated_sizes": []}


def statline(log, prefix):
    line = next((line for line in log.splitlines() if line.startswith(prefix)), "")
    return {key.strip(): int(value) for key, value in re.findall(r"([\w ]+?)=(\d+)", line.removeprefix(prefix))}


def usage_stats(directory):
    try:
        peak, user, system, wall = (directory / "usage.txt").read_text().splitlines()[-1].split()
        return int(peak), float(user) + float(system), float(wall)
    except (OSError, ValueError, IndexError):
        return None


def write_csv(path, rows):
    def write(stream):
        saver = csv.DictWriter(stream, fieldnames=list(rows[0]))
        saver.writeheader()
        saver.writerows(rows)
    if rows:
        atomic_text(path, write)


class Campaign:
    def __init__(self, out, args, lock):
        self.out, self.args, self.lock = out, args, lock
        self.sizes = list(range(args.min_n, args.max_n + 1))
        self.budget = args.hours * 3600
        self.rng = random.Random(18)
        self.order = self.sizes.copy()
        self.rng.shuffle(self.order)
        self.order.sort(key=lambda n: n != 512)
        self.children = {}
        self.stopping = False
        self.began = None
        self.dirty = False
        self.verified = {}
        self.table_path = out / "best.tsv"
        self.public = ROOT / "records.tsv"
        for name in ("slots", "learning-state", "improved"):
            (out / name).mkdir(exist_ok=True)
        config = {"min_n": args.min_n, "max_n": args.max_n, "seconds": self.budget, "publish": not args.private,
                  "smoke": args.smoke}
        state_file = out / "state.json"
        start_file = out / "start.tsv"
        self.state = read_json(state_file) if state_file.exists() else {
            "config": config, "elapsed": 0, "serial": 0, "mode": "prepared", "methods": {}, "sizes": {},
            "size_methods": {}, "coverage": {}, "active": {}, "updates": [], "errors": [],
            "sources": {}, "last_chain": -1e9, "last_gain": 0, "next_chain_input": 0,
        }
        if self.state["config"] != config:
            raise ValueError("campaign range, duration or publication mode changed; use a fresh --out")
        self.archive_path = out / "archive.json"
        self.archive = read_json(self.archive_path) if self.archive_path.exists() else self.state.get("archive", {})
        self.archive_dirty = bool(self.state.pop("archive", None))
        fresh_start = not start_file.exists() or (
            not args.private and self.state["serial"] == 0 and self.state["elapsed"] == 0)
        self.base = records.read_table(self.public if fresh_start else start_file, verified=self.verified)
        if fresh_start:
            records.write_table(start_file, self.base)
        self.table = records.read_table(self.table_path, verified=self.verified) if self.table_path.exists() else self.base.copy()
        if fresh_start:
            for n, row in self.base.items():
                if row[0] > self.table[n][0]:
                    self.table[n] = row
                    self.dirty = True
        if any(self.table[n][0] < score for n, (score, _) in self.base.items()):
            raise ValueError("working table regressed below the starting snapshot")
        self.public_hash = None
        self.binaries = build_workers(out)
        self.prior = self.state["elapsed"]
        if not self.table_path.exists():
            records.write_table(self.table_path, self.table)
        if not args.private:
            self.sync_public()
        self.save()
        self.persist("prepared")

    def elapsed(self):
        return min(self.budget, self.prior + (time.monotonic() - self.began if self.began is not None else 0))

    def phase(self):
        part = self.elapsed() / self.budget
        return PHASES[0 if part < .25 else 1 if part < .75 else 2 if part < .95 else 3]

    def persist(self, mode=None):
        self.state.update(elapsed=self.elapsed(), workers=self.args.workers)
        if mode is not None:
            self.state.update(mode=mode, pid=os.getpid() if mode == "running" else None,
                              process_token=proc_token(os.getpid()) if mode == "running" else None)
        if self.archive_dirty:
            write_json(self.archive_path, self.archive)
            self.archive_dirty = False
        write_json(self.out / "state.json", self.state)

    def report(self):
        rows = []
        for n in self.sizes:
            before, after = self.base[n][0], self.table[n][0]
            s = self.state["sizes"].get(str(n), stats())
            coverage = self.state["coverage"].get(str(n), [])
            rows.append({"n": n, "before": before, "best": after, "gain": after - before,
                         "gain_percent": 100 * (after - before) / max(1, before), "seconds": round(s["seconds"], 3),
                         "trials": s["trials"], "coverage_128": 128 in coverage, "coverage_10000": 10000 in coverage,
                         "source": self.state["sources"].get(str(n), "start")})
        methods = [{"method": m, **(row := self.state["methods"].get(m, stats())),
                    "distinct_updated_sizes": len(row["updated_sizes"])} for m in TARGET]
        write_csv(self.out / "results.csv", rows)
        write_csv(self.out / "methods.csv", methods)
        write_json(self.out / "report.json", {"elapsed_s": self.elapsed(),
                   "remaining_s": 0 if self.state["mode"] == "finished" else self.budget - self.elapsed(),
                   "phase": self.phase(), "mode": self.state["mode"], "updated_sizes": sum(row["gain"] > 0 for row in rows),
                   "covered_sizes": sum(row["coverage_128"] or row["coverage_10000"] for row in rows),
                   "rows": rows, "methods": methods, "size_methods": self.state["size_methods"],
                   "workers": list(self.state["active"].values()), "failures": self.state["errors"],
                   "publication_pending": self.state.get("publication_pending", False),
                   "recent_updates": self.state["updates"]})

    def sync_public(self):
        # Only the parent writes the public table, merging concurrent imports
        # under the standard records lock. A busy lock will be retried.
        try:
            with records.update_lock(self.public):
                seen = digest(self.public)
                if seen == self.public_hash:
                    external = self.public_rows
                else:
                    external = records.read_table(self.public, verified=self.verified)
                for n, row in external.items():
                    if row[0] > self.table[n][0]:
                        self.table[n] = row
                        self.state["sources"][str(n)] = "external import"
                        self.dirty = True
                if any(self.table[n][0] > external[n][0] for n in external):
                    records.write_table(self.public, self.table)
                    seen = digest(self.public)
                self.public_hash, self.public_rows = seen, self.table.copy()
        except FileExistsError:
            return False
        return True

    def save(self):
        if self.dirty:
            records.write_table(self.table_path, self.table)
        if not self.args.private:
            synced = self.sync_public()
            self.state["publication_pending"] = not synced
            if not synced:
                return
        if self.dirty:
            records.write_table(self.table_path, self.table)
            self.dirty = False

    def remember(self, n, deck, value, terminal):
        minimum = self.table[n][0] - max(96, self.table[n][0] // 25)
        if value < minimum:
            return
        pool = self.archive.setdefault(str(n), [])
        deck, terminal = list(deck), list(terminal)
        for entry in pool:
            if entry["terminal"] == terminal and entry["score"] >= value:
                return
        pool[:] = [entry for entry in pool if entry["terminal"] != terminal]
        pool.append({"score": value, "deck": deck, "terminal": terminal})
        pool.sort(key=lambda entry: -entry["score"])
        del pool[ARCHIVE_SIZE + 1:]
        self.archive_dirty = True

    def accept(self, deck, claimed, job):
        n = len(deck)
        if n not in self.sizes:
            return 0, 0.0
        before, old = self.table[n]
        if deck == old:
            if claimed is not None and claimed != before:
                raise ValueError(f"N={n}: reported {claimed} for unchanged {before}-move permutation")
            return 0, 0.0
        if claimed is not None and claimed < before - max(96, before // 25):
            return 0, 0.0
        records.validate_deck(deck, n)
        value, terminal = records.replay(deck)
        if claimed is not None and value != claimed:
            raise ValueError(f"N={n}: reported {claimed}, replayed {value}")
        records.validate_score(n, value)
        self.remember(n, deck, value, terminal)
        if value <= before:
            return 0, 0.0
        cached = self.verified.get(n)
        if cached and cached[0] == (before, old):
            self.remember(n, old, before, cached[1])
        prior = {size: self.table[size][0] for size in range(n, records.MAX_N + 1)}
        self.table[n] = (value, deck)
        self.verified[n] = (self.table[n], terminal)
        records.propagate(self.table, n)
        self.dirty = True
        total, ratio = 0, 0.0
        for size, initial in prior.items():
            best, permutation = self.table[size]
            if best <= initial:
                continue
            found = job["method"] if size == n else f"lift N={n} ({job['method']})"
            self.state["sources"][str(size)] = found
            event = {"elapsed": self.elapsed(), "id": job["id"], "seed": job["seed"],
                     "n": size, "before": initial, "after": best, "method": found, "parent": job.get("parent_hash")}
            self.state["updates"].append(event)
            self.state["updates"] = self.state["updates"][-256:]
            self.append_event("updates", event)
            archive_deck(self.out / "improved" / f"N{size:03d}.txt", permutation)
            counter = self.state["sizes"].setdefault(str(size), stats())
            counter["last_hit"] = self.elapsed()
            total += best - initial
            ratio += (best - initial) / max(1, initial)
        self.state["last_gain"] = self.elapsed()
        return total, ratio

    def append_event(self, name, event):
        path = self.out / f"{name}.jsonl"
        if path.exists() and path.stat().st_size >= 4 * 1024 * 1024:
            path.replace(path.with_suffix(".previous.jsonl"))
        with path.open("a", encoding="ascii") as stream:
            stream.write(json.dumps(event, separators=(",", ":")) + "\n")

    def choices(self):
        active = list(self.state["active"].values())
        busy = {job["n"] for job in active}
        free = [n for n in self.order if n not in busy]
        method_stats = self.state["methods"]
        phase, now = self.phase(), self.elapsed()
        coverage = self.state["coverage"]
        if self.args.smoke:
            rotation = ("A", "C", "F", "R", "chain")
            m = rotation[self.state["serial"] % len(rotation)]
            if m == "chain" and 0 not in busy:
                return 0, "chain", 0
            if free:
                return free[self.state["serial"] % len(free)], "A" if m == "chain" else m, 128
            return None
        chain = method_stats.get("chain", stats())["seconds"]
        spent = sum(row["seconds"] for row in method_stats.values())
        triggered = (now - self.state["last_chain"] >= 900 and
                     (now - self.state["last_chain"] >= 3600 or self.state["last_gain"] > self.state["last_chain"]
                      or now - self.state["last_gain"] >= 1800))
        final_chain = phase == "final" and not self.state.get("final_chain")
        # Keep the mandatory coverage budget intact while allowing chains to
        # work concurrently with the individual-size workers.
        if 0 not in busy and (self.state["last_chain"] < 0 or final_chain
                              or triggered and (phase != "coverage" or chain < .20 * max(1, spent))):
            return 0, "chain", 0
        if phase == "coverage" or any(not coverage.get(str(n)) for n in self.sizes):
            for width in (128, 10000):
                for n in free:
                    if width not in coverage.get(str(n), []):
                        return n, "A", width
        if not free:
            return None

        target = TARGET.copy()
        if phase == "diversify":
            target.update(A=.20, C=.15, F=.15, R=.30)
        for method, share in target.items():
            row = method_stats.get(method, stats())
            # Rate of successful trials and bounded relative gain keep large
            # raw improvements from monopolizing the future allocations.
            yield_rate = (1 + row["hits"]) / (5 + row["trials"])
            distinct = len(row["updated_sizes"]) / (1 + row["trials"])
            reward = min(.5, yield_rate + min(.25, 50 * row["relative"] / (1 + row["trials"])) + .15 * distinct)
            target[method] = share * (.8 + reward)
        reserved = Counter()
        for job in active:
            reserved[job["method"]] += job["seconds"]
        def deficit(method):
            return (method_stats.get(method, stats())["seconds"] + reserved[method]) / target[method]
        options = [m for m in TARGET if m != "chain" or (0 not in busy and now - self.state["last_chain"] >= 60)]
        method = min(options, key=deficit)
        if method == "chain":
            return 0, method, 0

        serial = self.state["serial"]
        if serial % 5 == 0:
            # Periodic least-served choice gives stalled sizes new attempts.
            n = min(free, key=lambda size: self.state["sizes"].get(str(size), stats())["last"])
        else:
            rng = random.Random(serial + 18)
            def priority(size):
                total = self.state["sizes"].get(str(size), stats())
                past = self.state["size_methods"].get(f"{size}:{method}", stats())
                fresh = 1 / math.sqrt(1 + total["seconds"] / 60)
                stale = min(1, (now - total["last"]) / 3600)
                recent = min(1, (now - total["last_hit"]) / 3600) if total["hits"] else 1
                rate = (past["hits"] + 1) / (past["trials"] + 4)
                absolute = min(.15, math.log1p(past["gain"]) / 55)
                relative = min(.2, 30 * past["relative"] / (past["trials"] + 1))
                reuse = .06 if len(past["parents"]) >= 2 and len(set(past["parents"][-3:])) == 1 else 0
                unexplored = .12 / math.sqrt(1 + past["visits"] / 100)
                preferred = .13 if size >= 100 and method == "C" or size == 512 and method == "F" else 0
                return fresh + stale + .2 * recent + rate + absolute + relative + preferred + unexplored - reuse + rng.random() * .35
            n = max(free, key=priority)
        if method in ("C", "F"):
            width = 128 if method == "C" or serial % 8 else 512
        elif method == "A" and n >= 256:
            width = 10000 if serial % 4 else 128
        else:
            width = (128, 10000, 128, 10000, 512, 2048)[serial % 6]
        return n, method, width

    def seconds(self, method):
        remaining = self.budget - self.elapsed()
        reserve = min(90, max(.75, self.budget * .01))
        available = remaining - reserve
        if method == "chain":
            if self.args.smoke:
                return min(self.args.slice_seconds, available)
            if self.phase() == "coverage":
                cap = min(240, self.budget * .055)
            elif self.phase() == "final":
                cap = min(1200, available)
            else:
                cap = 600
            return min(cap, available)
        if self.phase() == "coverage" and not self.args.smoke:
            duration = self.budget * .25 * self.args.workers * .72 / (2 * len(self.sizes))
        else:
            duration = self.args.slice_seconds
        return min(duration, self.args.slice_seconds, available)

    def launch(self, slot, selection):
        n, method, width = selection
        duration = self.seconds(method)
        if duration < .1:
            return False
        self.state["serial"] += 1
        seq = self.state["serial"]
        directory = self.out / "slots" / str(slot)
        directory.mkdir(exist_ok=True)
        for name in ("best.txt", "best.txt.tmp", "chain.tsv", "usage.txt", "solver.log", "stdout.log"):
            (directory / name).unlink(missing_ok=True)
        job = {"id": seq, "n": n, "method": method, "width": width, "seconds": duration,
               "seed": 18_000_000 + seq, "started": self.elapsed(), "recovery": 0}
        if method == "chain":
            self.state["last_chain"] = self.elapsed()
            self.state["final_chain"] = self.state.get("final_chain", False) or self.phase() == "final"
            self.state["next_chain_input"] += 1
            turn = self.state["next_chain_input"]
            chain_input = self.table.copy()
            archived = [int(size) for size, pool in self.archive.items()
                        if any(entry["deck"] != list(self.table[int(size)][1]) for entry in pool)]
            if turn % 3 == 0 and archived:
                rng = random.Random(seq)
                for size in rng.sample(archived, min(12, len(archived))):
                    pool = self.archive[str(size)]
                    alternate = [entry for entry in pool if tuple(entry["deck"]) != self.table[size][1]]
                    entry = rng.choice(alternate)
                    chain_input[size] = (entry["score"], tuple(entry["deck"]))
                job["archived_donors"] = min(12, len(archived))
            records.write_table(directory / "chain-input.tsv", chain_input)
            if turn % 4 in (1, 3) or self.phase() == "final" or self.args.smoke:
                recent = [event["n"] for event in reversed(self.state["updates"])]
                extras = random.Random(seq).sample(self.sizes, min(8, len(self.sizes)))
                donors = list(dict.fromkeys([*recent[:18], 18, 19, 20, 21, *archived[:8], *extras]))[:36]
                mode = ["--quick", *donors]
            else:
                mode = ["--long-tails"] if turn % 4 == 2 else ["4", "3", "--wide-chain"]
            job["chain_mode"] = mode[0]
            command = [self.binaries / "chain", "chain-input.tsv", *mode]
        else:
            value, deck = self.table[n]
            previous = self.state["size_methods"].get(f"{n}:{method}", {})
            if method == "R":
                pool = self.archive.get(str(n), [])
                alternatives = [entry for entry in pool if tuple(entry["deck"]) != deck]
                if alternatives and seq % 3 == 0:
                    parent = random.Random(seq).choice(alternatives)
                    value, deck = parent["score"], tuple(parent["deck"])
                elif seq % 13 == 0:
                    value, deck = self.base[n]
                cut = min(value, (128, 128, 128, 32, 64, 256, 512)[previous.get("trials", 0) % 7])
                for _ in range(cut):
                    k = deck[0]
                    deck = deck[:k][::-1] + deck[k:]
                job["recovery"] = cut
            archive_deck(directory / "parent.txt", deck)
            # Preserve the recent deck fingerprint with the task rather than
            # tying a checkpoint to a mutable public table row.
            job["parent_hash"] = digest(directory / "parent.txt")
            job["parent_score"] = value - job["recovery"]
            proof = previous.get("proof_attempts", 0)
            incomplete = previous.get("proof_incomplete", 0)
            reduce = proof >= 8 and incomplete / proof >= .8
            state_path = (self.out / "learning-state" / f"N{n:03d}-{method}-{width}.bin") if method in ("C", "F") else "-"
            if method in ("C", "F"):
                job["learning_state"] = str(state_path)
            job["proof_nodes"] = (2000 if reduce else 20000) if method == "F" else 0
            job["proof_every"] = 32 if reduce else 8
            command = [self.binaries / "worker", n, method, "parent.txt", "best.txt", job["seed"], width, state_path,
                       job["proof_nodes"], job["proof_every"]]
        self.state["active"][str(slot)] = job
        self.persist()
        with (directory / "solver.log").open("wb") as log:
            with (directory / ("chain.tsv" if method == "chain" else "stdout.log")).open("wb") as output:
                wrapped = ["timeout", "--preserve-status", "--signal=INT", "--kill-after=3s", f"{duration:.3f}s",
                           "prlimit", f"--as={self.args.memory_mib * 1024 * 1024}", "--fsize=67108864", "--",
                           "/usr/bin/time", "-o", "usage.txt", "-f", "%M %U %S %e", *map(str, command)]
                self.children[slot] = subprocess.Popen(wrapped, cwd=directory, stdout=output, stderr=log,
                                                       start_new_session=True, pass_fds=(self.lock.fileno(),))
        return True

    def error(self, job, code, detail):
        log = self.out / "failures"
        log.mkdir(exist_ok=True)
        atomic_text(log / f"last-{job['method']}.log", lambda stream: stream.write(detail[-16384:]))
        self.state["errors"].append({"id": job["id"], "n": job["n"], "method": job["method"],
                                     "code": code, "detail": detail[-1000:]})
        self.state["errors"] = self.state["errors"][-100:]

    def harvest(self, slot, job, chain=False):
        directory = self.out / "slots" / str(slot)
        path = directory / ("chain.tsv" if chain else "best.txt")
        if not path.exists() or chain and not path.stat().st_size:
            return
        changed = path.stat().st_mtime_ns
        if job.get("mtime") == changed:
            return
        job["mtime"] = changed
        try:
            if chain:
                entries = ((deck, score) for n, score, deck in table_rows(path)
                           if n in self.table and score > self.table[n][0])
            else:
                deck = records.read_candidate(path)
                if len(deck) != job["n"]:
                    raise ValueError("wrong checkpoint size")
                entries = [(deck, None)]
            updated = set(job.get("updated_sizes", []))
            for deck, score in entries:
                previous = self.table[len(deck)][0]
                gain, ratio = self.accept(deck, score, job)
                if gain:
                    updated.update(e["n"] for e in self.state["updates"] if e["id"] == job["id"])
                    job["gain"] = job.get("gain", 0) + gain
                    job["relative"] = job.get("relative", 0.0) + ratio
                    job["updated_sizes"] = sorted(updated)
                    self.save()
                    self.persist()
                    print(f"N={len(deck)} {previous} -> {self.table[len(deck)][0]} ({job['method']})", flush=True)
        except (OSError, ValueError) as error:
            self.error(job, "verification", str(error))

    def finished(self, slot, code):
        job = self.state["active"][str(slot)]
        n, method = job["n"], job["method"]
        directory = self.out / "slots" / str(slot)
        self.harvest(slot, job, chain=method == "chain")
        log_file = directory / "solver.log"
        with log_file.open("rb") if log_file.is_file() else open(os.devnull, "rb") as stream:
            stream.seek(max(0, os.fstat(stream.fileno()).st_size - 16384))
            log = stream.read(16384).decode(errors="replace")
        observed = max(0, self.elapsed() - job["started"])
        timeout = code in (-signal.SIGINT, -signal.SIGTERM, -signal.SIGKILL, 124, 130, 137, 143) and (
            self.stopping or observed >= max(.1, job["seconds"] - .5))
        failed = code not in (0, None) and not timeout
        if failed:
            self.error(job, code, log or "solver process failed")
            if job.get("learning_state") and "error:" in log and "learning state" in log:
                path = Path(job["learning_state"])
                if path.is_file():
                    path.replace(path.with_suffix(".rejected"))
        if code is None:
            self.error(job, "recovered", "recovered completed checkpoints from interrupted controller")
        elapsed = min(job["seconds"], observed) if code is None else observed
        recovered = statline(log, "learning state restored: matching reference,")
        learning, proof, reverse = (statline(log, name) for name in ("learning:", "proof ", "reverse bounds:"))
        rss, cpu, elapsed = usage_stats(directory) or (0, 0, elapsed)
        report = self.state["methods"].setdefault(method, stats())
        counters = [report]
        if n:
            counters += [self.state["sizes"].setdefault(str(n), stats()),
                         self.state["size_methods"].setdefault(f"{n}:{method}", stats())]
        for row in counters:
            for key, value in stats().items():
                row.setdefault(key, value)
            row["seconds"] += elapsed
            row["trials"] += 1
            row["gain"] += job.get("gain", 0)
            row["relative"] += job.get("relative", 0.0)
            row["hits"] += bool(job.get("gain"))
            row["failures"] += failed
            row["last"] = self.elapsed()
            if job.get("gain"):
                row["last_hit"] = self.elapsed()
            row["visits"] += max(0, learning.get("visits", 0) - recovered.get("visits", 0))
            # The native restore log supplies previous visits but not previous
            # distinct anchors. Sum distinct visits only on cold references.
            if not recovered:
                row["unique_visits"] += learning.get("unique_visits", 0)
            row["proof_attempts"] += proof.get("attempts", 0)
            row["proof_incomplete"] += proof.get("incomplete", 0)
            row["proof_nodes"] += proof.get("nodes", 0)
            row["proof_hits"] += proof.get("cache hits", 0)
            row["depth_hits"] += reverse.get("memo hits", 0)
            row["restored_visits"] += recovered.get("visits", 0)
            row["restored_proof_states"] += recovered.get("proof states", 0)
            row["peak_proof_states"] = max(row["peak_proof_states"], proof.get("cache states", 0))
            row["peak_rss_kib"] = max(row["peak_rss_kib"], rss)
            row["cpu_seconds"] += cpu
            if job.get("parent_hash"):
                row["parents"] = (row["parents"] + [job["parent_hash"]])[-4:]
            row["updated_sizes"] = sorted(set(row["updated_sizes"]) | set(job.get("updated_sizes", [])))
        if method == "A" and not failed and code is not None and (not self.stopping and elapsed >= .1):
            widths = self.state["coverage"].setdefault(str(n), [])
            if job["width"] not in widths:
                widths.append(job["width"])
        self.append_event("trials", {**job, "exit": code, "failure": failed,
                                    "wall_seconds": elapsed, "cpu_seconds": cpu, "rss_kib": rss,
                                    "learning": learning, "proof": proof, "restored": recovered})
        self.state["active"].pop(str(slot))
        self.persist()

    def trim_states(self):
        in_use = {job.get("learning_state") for job in self.state["active"].values()}
        files = [(file.stat().st_mtime, file.stat().st_size, file) for file in (self.out / "learning-state").glob("*.bin")]
        total = sum(size for _, size, _ in files)
        for _, size, file in sorted(files):
            if total <= STATE_BYTES:
                break
            if str(file) not in in_use:
                file.unlink()
                total -= size

    def run(self):
        # If the controller died but timeout let a worker finish, its saved
        # elapsed measurement recovers the missing part of the last heartbeat.
        for slot, job in self.state["active"].items():
            if usage := usage_stats(self.out / "slots" / slot):
                self.prior = min(self.budget, max(self.prior, job["started"] + usage[2]))
        for slot, job in list(self.state["active"].items()):
            self.finished(int(slot), None)
        if self.prior >= self.budget or self.state.get("completed"):
            self.persist("finished")
            self.report()
            return
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: setattr(self, "stopping", True))
        self.began = time.monotonic()
        deadline = self.began + self.budget - self.prior
        reserve = min(90, max(.75, self.budget * .01))
        self.persist("running")
        self.report()
        print(f"PID {os.getpid()} | {self.out}", flush=True)
        last_tick = time.monotonic()
        try:
            while not self.stopping and time.monotonic() < deadline - reserve:
                for slot, child in list(self.children.items()):
                    if (code := child.poll()) is not None:
                        del self.children[slot]
                        self.finished(slot, code)
                for slot in range(self.args.workers):
                    if slot not in self.children and not self.stopping:
                        selection = self.choices()
                        if selection:
                            self.launch(slot, selection)
                if time.monotonic() - last_tick >= 5:
                    self.persist()
                    for slot, job in self.state["active"].items():
                        if job["n"]:
                            self.harvest(slot, job)
                    self.trim_states()
                    self.save()
                    self.report()
                    last_tick = time.monotonic()
                time.sleep(.2)
        finally:
            finished = not self.stopping and time.monotonic() >= deadline - reserve
            for child in self.children.values():
                if child.poll() is None:
                    try:
                        os.killpg(child.pid, signal.SIGINT)
                    except ProcessLookupError:
                        pass
            end_wait = time.monotonic() + 3
            for slot, child in list(self.children.items()):
                try:
                    code = child.wait(timeout=max(.01, end_wait - time.monotonic()))
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    code = child.wait()
                self.finished(slot, code)
            self.save()
            self.trim_states()
            records.read_table(self.table_path, verified=self.verified)
            if finished:
                self.state["completed"] = True
            self.persist("finished" if finished else "paused")
            self.report()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--min-n", type=int, default=22)
    parser.add_argument("--max-n", type=int, default=512)
    parser.add_argument("--hours", type=float)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--slice-seconds", type=float)
    parser.add_argument("--memory-mib", type=int, default=1024)
    parser.add_argument("--private", action="store_true", help="publish only to the output directory")
    parser.add_argument("--smoke", action="store_true", help="short private campaign with method rotation")
    actions = parser.add_mutually_exclusive_group()
    for action in ("dry-run", "prepare", "status", "stop"):
        actions.add_argument(f"--{action}", action="store_true")
    args = parser.parse_args()
    if args.smoke:
        args.private = True
        if args.min_n == 22 and args.max_n == 512:
            args.min_n, args.max_n = 62, 68
    args.hours = args.hours if args.hours is not None else (20 / 3600 if args.smoke else 18)
    args.slice_seconds = args.slice_seconds if args.slice_seconds is not None else (2 if args.smoke else 90)
    if (not 22 <= args.min_n <= args.max_n <= 512 or not 1 <= args.workers <= 8 or args.memory_mib < 128
            or not all(math.isfinite(t) and t > 0 for t in (args.hours, args.slice_seconds))):
        parser.error("use N=22..512, 1..8 workers, at least 128 MiB, and positive finite durations")
    out = (args.out or (DEFAULT.with_name("record-18h-smoke") if args.smoke else DEFAULT)).resolve()
    if args.dry_run:
        count = args.max_n - args.min_n + 1
        slice_seconds = min(args.slice_seconds, args.hours * 3600 * .25 * args.workers * .72 / (2 * count))
        print(f"N={args.min_n}..{args.max_n} ({count} sizes), {args.workers} workers, {args.hours:g} active wall hours")
        detail = f"Private smoke slices of {args.slice_seconds:g} s" if args.smoke else f"Initial A slices: 2 x {count} x {slice_seconds:.1f} s"
        print(f"{detail}; worker cap {args.memory_mib} MiB; {out}")
        return 0
    try:
        if args.status or args.stop:
            state = read_json(out / "state.json")
            if args.stop:
                pid = state["pid"]
                if not pid or proc_token(pid) != state["process_token"]:
                    raise ValueError("no running controller in this output directory")
                os.kill(pid, signal.SIGTERM)
                return 0
            report = read_json(out / "report.json")
            print(f"{report['mode']}/{report['phase']} {report['elapsed_s']/3600:.3f} h elapsed, "
                  f"{report['remaining_s']/3600:.3f} h remaining; {report['updated_sizes']} updated N, "
                  f"{report['covered_sizes']} covered N")
            return 0
        out.mkdir(parents=True, exist_ok=True)
        with (out / "campaign.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            campaign = Campaign(out, args, lock)
            if args.prepare:
                campaign.save()
                campaign.report()
            else:
                campaign.run()
        return 0
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"error: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
