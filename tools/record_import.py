"""Recover verified records from the candidate ZIP and previous experiments."""

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

from benchmark.common import atomic_text, write_json, read_json
from . import records

ROOT = records.ROOT


def table_rows(path):
    with path.open(encoding="ascii") as stream:
        for line in stream:
            if not line.startswith("#") and line.strip():
                n, score, deck = line.split("\t")
                yield int(n), int(score), tuple(map(int, deck.split()))


def parse(raw):
    if len(raw) > 4096:
        raise ValueError("permutation exceeds size limit")
    deck = tuple(map(int, raw.decode("ascii").split()))
    records.validate_deck(deck, len(deck))
    return deck


def recover(out, path=ROOT / "records.tsv"):
    out.mkdir(parents=True, exist_ok=True)
    with records.update_lock(path):
        original = path.read_bytes()
        backup = out / ("records-before-" + hashlib.sha256(original).hexdigest()[:16] + ".tsv")
        if not backup.exists():
            atomic_text(backup, lambda stream: stream.write(original.decode("ascii")))
        elif backup.read_bytes() != original:
            raise ValueError("backup differs from the original table")
        verified = {}
        table = records.read_table(path, verified=verified)
        before = table.copy()
        queued = defaultdict(list)
        invalid = []
        zipped = []
        cache = {}

        def replay(deck):
            if deck not in cache:
                records.validate_deck(deck, len(deck))
                cache[deck] = records.replay(deck)
            return cache[deck][0]

        with ZipFile(ROOT / "topswops_record_candidates.zip") as archive:
            for item in json.loads(archive.read("manifest.json")):
                raw = archive.read(item["file"])
                if hashlib.sha256(raw).hexdigest() != item["sha256"]:
                    raise ValueError(f"candidate hash mismatch: {item['file']}")
                deck = parse(raw)
                actual = replay(deck)
                if len(deck) != item["n"] or actual != item["verified_score"]:
                    raise ValueError(f"candidate score mismatch: {item['file']}")
                zipped.append({"n": len(deck), "score": actual, "file": item["file"]})
                queued[len(deck)].append((actual, f"topswops_record_candidates.zip:{item['file']}", deck))

        for metrics in (ROOT / "benchmark/results").rglob("metrics.json"):
            try:
                doc = read_json(metrics)
                n, score = doc["n"], doc["best_score"]
                if n in table and type(score) is int and score > table[n][0]:
                    file = metrics.parent / "best.txt"
                    if file.is_file():
                        queued[n].append((score, str(file.relative_to(ROOT)), file))
            except (ValueError, OSError, KeyError, TypeError):
                continue
        work = ROOT / "work"
        for file in work.rglob("*.tsv"):
            if {"optuna-env", "record-18h"}.intersection(file.relative_to(work).parts):
                continue
            try:
                for n, score, deck in table_rows(file):
                    if n in table and score > table[n][0]:
                        queued[n].append((score, str(file.relative_to(ROOT)), deck))
            except (OSError, ValueError):
                continue
        files = set(work.rglob("best*.txt")) | set(work.rglob("N[0-9][0-9][0-9].txt"))
        files |= set((ROOT / "research/data").glob("n*-*.txt"))
        known = {deck for _, deck in table.values()}
        for file in sorted(files):
            if {"optuna-env", "record-18h"}.intersection(file.relative_to(ROOT).parts):
                continue
            try:
                deck = records.read_candidate(file)
                if deck in known:
                    continue
                known.add(deck)
                n = len(deck)
                if n > len(records.EXACT):
                    actual = replay(deck)
                    if actual > table[n][0]:
                        queued[n].append((actual, str(file.relative_to(ROOT)), deck))
            except (OSError, ValueError):
                continue
        adopted = {}
        for n in sorted(queued):
            for claimed, source, data in sorted(queued[n], key=lambda row: (-row[0], row[1])):
                if claimed <= table[n][0]:
                    break
                try:
                    deck = records.read_candidate(data) if isinstance(data, Path) else data
                    if len(deck) != n or replay(deck) != claimed:
                        raise ValueError("incorrect candidate size or score")
                    records.validate_score(n, claimed)
                except (OSError, ValueError) as error:
                    invalid.append({"n": n, "source": source, "error": str(error)})
                    continue
                table[n] = (claimed, deck)
                adopted[n] = source
                old_scores = {size: table[size][0] for size in range(n + 1, records.MAX_N + 1)}
                records.propagate(table, n)
                adopted.update({size: f"lift from N={n}" for size, old in old_scores.items() if table[size][0] > old})
                break
        changes = [{"n": n, "before": before[n][0], "after": row[0], "source": adopted[n]}
                   for n, row in table.items() if row[0] > before[n][0]]
        if changes:
            staged = out / "verified-import.tsv"
            records.write_table(staged, table)
            verified.update({n: (row, cache[row[1]][1]) for n, row in table.items() if row[1] in cache})
            records.read_table(staged, verified=verified)
            records.write_table(path, table)
        report = {"backup": str(backup), "verified_zip": zipped, "changes": changes, "invalid": invalid}
        write_json(backup.with_suffix(".json"), report)
        write_json(out / "import.json", report)
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "work/record-preflight")
    args = parser.parse_args()
    result = recover(args.out.resolve())
    print(f"{len(result['changes'])} sizes improved; backup {result['backup']}; {args.out / 'import.json'}")


if __name__ == "__main__":
    main()
