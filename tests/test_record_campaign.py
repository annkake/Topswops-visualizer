import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from benchmark.common import digest, read_json, write_json
from tools import record_campaign as campaign, records


class RecordCampaignTests(unittest.TestCase):
    def test_size_coverage_and_rotation(self):
        first, second = (campaign.itinerary(i) for i in (0, 1))
        self.assertEqual(set(n for n, _ in first), set(range(22, 513)))
        self.assertEqual(len([1 for n, _ in first if n == 39]), 16)
        for i, (n, mode) in enumerate(first):
            self.assertNotIn(n, [size for size, _ in first[i + 1:i + 16]])
            if n != 39:
                self.assertNotEqual(dict(second)[n], mode)

    def test_resume_budget_chain_and_independent_checkpoint_verification(self):
        # Cheap valid private table: preserve known maxima, then lift one card each time.
        table = {}
        with (records.ROOT / "records.tsv").open() as stream:
            for line in stream:
                if line.startswith("#"):
                    continue
                n, score, cards = line.split("\t")
                if int(n) > 21:
                    break
                table[int(n)] = int(score), tuple(map(int, cards.split()))
        for n in range(22, 513):
            score, deck = table[n - 1]
            table[n] = score + 1, records.lift(deck)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            for name in ("start.tsv", "best.tsv"):
                records.write_table(out / name, table)
            cmd = [sys.executable, "-m", "tools.record_campaign", "--out", tmp,
                   "--hours", "0.001", "--slice-seconds", "1", "--jobs", "2"]
            subprocess.run([*cmd, "--prepare"], check=True, capture_output=True)
            # A fast, deterministic chain fixture exercises the merge protocol.
            chain = out / "bin/chain_seeds"
            chain.write_text('#!/bin/sh\ncat "$1"\n')
            chain.chmod(0o755)
            build = read_json(out / "build.json")
            build["chain_seeds"] = digest(chain)
            write_json(out / "build.json", build)
            state = read_json(out / "state.json")
            state["next_chain"] = 0
            write_json(out / "state.json", state)
            with subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as proc:
                try:
                    timeout = time.monotonic() + 20
                    while not (out / "checkpoints/N039.txt").exists():
                        if proc.poll() is not None or time.monotonic() > timeout:
                            self.fail("first N=39 checkpoint missing")
                        time.sleep(.02)
                    os.kill(proc.pid, signal.SIGTERM)
                    _, err = proc.communicate(timeout=15)
                    self.assertEqual(proc.returncode, 0, err)
                finally:
                    if proc.poll() is None:
                        proc.terminate()
            paused = read_json(out / "state.json")
            self.assertEqual(paused["phase"], "paused")
            self.assertEqual(paused["chains"], 1)
            subprocess.run(cmd, check=True, capture_output=True, timeout=30)
            finished = read_json(out / "state.json")
            self.assertEqual(finished["phase"], "finished")
            self.assertGreaterEqual(finished["elapsed"], 3.6)
            self.assertGreater(finished["cursor"], 0)
            best = records.read_table(out / "best.tsv")
            gains = read_json(out / "gains.json")
            self.assertGreater(gains["updated_sizes"], 0)
            self.assertEqual(gains["updated_sizes"], sum(best[n][0] > table[n][0] for n in table))
            for p in (out / "improved").glob("*.txt"):
                n = int(p.stem[1:])
                self.assertEqual(records.read_candidate(p), best[n][1])
