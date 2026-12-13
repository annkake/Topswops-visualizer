import json
import math
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from benchmark.analyze import analyze, auc, paired_comparison
from benchmark.benchmark import validate_metrics
from benchmark.cases import PRESETS, load_preset
from benchmark.results import summarize
from benchmark.verify import verify


ROOT = Path(__file__).resolve().parents[1]
SOLVER = ROOT / "work/bin/topswops"
RUNNER = ROOT / "benchmark/benchmark.py"


def run_solver(directory, n, *options, beam_width=32, solver=SOLVER):
    command = [solver, str(n), "--benchmark", "--initial-only", "--seed", str(2**64 - 1),
               "--metrics-json", "metrics.json", "--beam-width", str(beam_width), *options]
    return subprocess.run(command, cwd=directory, capture_output=True, text=True, timeout=5)


def metrics_at(directory):
    return json.loads((Path(directory) / "metrics.json").read_text())


class BenchmarkDataTests(unittest.TestCase):
    def test_verify_known_scores_and_invalid_decks(self):
        for deck, expected in [([1], 0), ([2, 1], 1), ([3, 1, 2], 2), ([2, 4, 1, 3], 4)]:
            self.assertEqual(verify(deck, len(deck)), expected)
        for invalid in ([1, 1], [0, 2], [1, 3], [1, 2, 3], [True, 2]):
            with self.subTest(deck=invalid), self.assertRaises(ValueError):
                verify(invalid, 2)
        with self.assertRaisesRegex(ValueError, "replayed score"):
            verify([2, 1], 2, expected_score=0)
        with self.assertRaises(TimeoutError):
            verify([2, 1], 2, timeout_seconds=0)

    def test_presets_and_deterministic_seed_splits(self):
        budget, quick = load_preset(PRESETS, "quick", 42)
        self.assertEqual(len(quick), 48)
        self.assertEqual(budget, {"time_limit_ms": 3000, "max_generated_nodes": None})
        self.assertEqual((budget, quick), load_preset(PRESETS, "quick", 42))
        _, smoke = load_preset(PRESETS, "smoke", 42)
        self.assertFalse({c["seed"] for c in quick} & {c["seed"] for c in smoke})
        self.assertEqual(load_preset(PRESETS, "quick", 42, node_override=2)[0],
                         {"time_limit_ms": None, "max_generated_nodes": 2})

    def test_auc_step_function_and_early_stop(self):
        zero = {"time_ms": 0, "generated_nodes": 0, "score": 0}
        history = [zero, {"time_ms": 2, "generated_nodes": 4, "score": 3},
                   {"time_ms": 3, "generated_nodes": 4, "score": 7}]
        self.assertEqual(auc([zero], "time_ms", 10), 0)
        self.assertEqual(auc([zero], "generated_nodes", 0), 0)
        self.assertAlmostEqual(auc(history, "time_ms", 10), (math.log(4) + 7 * math.log(8)) / 10)
        self.assertAlmostEqual(auc(history, "generated_nodes", 10), 6 * math.log(8) / 10)

    def test_paired_statistics_and_equal_weight(self):
        def trial(name, n, repeat, score=None, status="ok", stopped="exhausted"):
            history = [{"time_ms": 0, "generated_nodes": 0, "score": 0}]
            if score:
                history.append({"time_ms": 1, "generated_nodes": 2, "score": score})
            row = {"variant": name, "n": n, "repeat_id": repeat, "seed": 100 * n + repeat, "status": status,
                   "failure_reason": status if status != "ok" else None}
            if status == "ok":
                row["metrics"] = {"best_score": score, "search_elapsed_ms": 2, "stop_reason": stopped,
                                  "stats": {"generated_nodes": 10, "expanded_nodes": 3}, "history": history}
            return row

        a = [trial("a", 1, 0, 0), trial("a", 7, 0, 0), trial("a", 7, 1, 0),
             trial("a", 8, 0, 1), trial("a", 8, 1, 1), trial("a", 8, 2, 1), trial("a", 8, 3, 1)]
        b = [trial("b", 1, 0, 0), trial("b", 7, 0, 3), trial("b", 7, 1, 3),
             trial("b", 8, 0, 1), trial("b", 8, 1, status="error"), trial("b", 8, 2, status="unsupported")]
        comparison = paired_comparison(a, b, draws=100)
        self.assertEqual(comparison, paired_comparison(a, b, draws=100))
        self.assertEqual(comparison["improvement_percent"], 100)
        self.assertEqual(comparison["ci95_percent"], [100, 100])
        self.assertEqual((comparison["wins"], comparison["ties"], comparison["losses"]), (2, 1, 0))
        self.assertEqual([pair["candidate"] for pair in comparison["missing_pairs"]], ["error", "unsupported", "missing"])
        tied = paired_comparison(a, a, draws=100)
        self.assertEqual((tied["ties"], tied["ci95_percent"]), (6, [0, 0]))
        won = paired_comparison(a[:2], b[:2], draws=100)
        self.assertEqual((won["wins"], won["ties"], won["losses"]), (1, 0, 0))
        self.assertAlmostEqual(won["improvement_percent"], 300)
        varied = paired_comparison(a[:3], [b[1], trial("b", 7, 1, 1)], draws=100)
        self.assertLess(*varied["ci95_percent"])
        self.assertEqual(varied, paired_comparison(a[:3], [b[1], trial("b", 7, 1, 1)], draws=100))
        no_pairs = paired_comparison(a, [trial("b", 7, 0, status="error")], draws=100)
        self.assertIsNone(no_pairs["improvement_percent"])
        self.assertEqual(summarize(a)["a"]["mean_log1p_by_n_equal_weight"], math.log(2) / 2)
        self.assertEqual(summarize(b)["b"]["success_rate"], 4 / 5)
        details = analyze({"trials": [*a, *b]}, {"plan": {"budget":
                          {"time_limit_ms": 10, "max_generated_nodes": None}}}, "a", draws=100)
        self.assertAlmostEqual(details["curves"]["b"]["7"]["mean_auc"], 9 * math.log(4) / 10)
        self.assertEqual(details["curves"]["b"]["7"]["median"][-1], 3)


@unittest.skipUnless(SOLVER.is_file(), "build the C++ solver with make")
class BenchmarkSolverTests(unittest.TestCase):
    def assert_valid(self, directory, process, n, time_limit=None, node_limit=None):
        self.assertEqual(process.returncode, 0, process.stderr)
        m = metrics_at(directory)
        deck = list(map(int, process.stdout.split()))
        self.assertEqual(deck, list(map(int, (Path(directory) / "best.txt").read_text().split())))
        self.assertEqual(verify(deck, n), m["best_score"])
        validate_metrics(m, {"n": n, "seed": 2**64 - 1},
                         {"time_limit_ms": time_limit, "max_generated_nodes": node_limit}, m["config"])
        return deck, m

    def test_initial_pool_ignores_records_and_checkpoint(self):
        for n in range(1, 5):
            with self.subTest(n=n), TemporaryDirectory() as directory:
                records = Path(directory) / "records.tsv"
                checkpoint = Path(directory) / "checkpoint.txt"
                records.write_text("this record table would fail if read")
                checkpoint.write_text("this checkpoint would fail if read")
                run = run_solver(directory, n, "--max-generated-nodes", "0")
                deck, m = self.assert_valid(directory, run, n, node_limit=0)
                self.assertEqual(deck, list(range(1, n + 1)))
                self.assertEqual(m["history"], [{"time_ms": 0, "generated_nodes": 0, "score": 0}])
                # Reusing the directory cannot overwrite the last benchmark output.
                self.assertNotEqual(run_solver(directory, n, "--max-generated-nodes", "1").returncode, 0)
                self.assertEqual(records.read_text(), "this record table would fail if read")
                self.assertEqual(checkpoint.read_text(), "this checkpoint would fail if read")

    def test_small_maxima_match_existing_exact_mode(self):
        for n, maximum in enumerate((0, 1, 2, 4), 1):
            with self.subTest(n=n), TemporaryDirectory() as directory:
                reference = subprocess.run([SOLVER, str(n), "--exact"], cwd=directory,
                                           capture_output=True, text=True, timeout=5, check=True)
                _, m = self.assert_valid(directory, run_solver(directory, n, "--max-generated-nodes", "1000"),
                                         n, node_limit=1000)
                self.assertEqual(verify(list(map(int, reference.stdout.split())), n), maximum)
                self.assertEqual(m["best_score"], maximum)

    def test_node_fixed_reproducibility_in_every_mode(self):
        for algorithm in ("hybrid", "fixed-point-beam", "reverse-beam", "wildcard-beam", "forward-dfs", "backward-dfs",
                          "forward-led", "forward-focused", "chain-dfs", "terminal-dfs", "random", "hill-climb", "annealing", "simple-beam"):
            with self.subTest(algorithm=algorithm):
                outputs = []
                for _ in range(2):
                    with TemporaryDirectory() as directory:
                        run = run_solver(directory, 15, "--algorithm", algorithm, "--max-generated-nodes", "539")
                        deck, m = self.assert_valid(directory, run, 15, node_limit=539)
                        self.assertEqual(m["stop_reason"], "node_limit")
                        self.assertEqual(m["stats"]["generated_nodes"], 539)
                        self.assertEqual(m["config"]["algorithm"], algorithm)
                        outputs.append((deck, m["best_score"], m["stats"],
                                        [(event["generated_nodes"], event["score"]) for event in m["history"]]))
                self.assertEqual(*outputs)

    def test_fixed_point_anchor_returns_to_record_in_one_flip(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            parent = [2, 1, 3, 4, 5, 6]
            (root / "parent.txt").write_text("2 1 3 4 5 6")
            subprocess.run([SOLVER, "6", "--benchmark", "--record-start", "parent.txt",
                            "--algorithm", "fixed-point-beam", "--beam-width", "8", "--pivot-limit", "0",
                            "--max-generated-nodes", "1", "--metrics-json", "metrics.json"], cwd=root,
                           capture_output=True, check=True, timeout=5)
            child = list(map(int, (root / "best.txt").read_text().split()))
            k = child[0]
            self.assertIn(k, (4, 5, 6))
            self.assertEqual(child[:k][::-1] + child[k:], parent)
            self.assertEqual(verify(child, 6), verify(parent, 6) + 1)

    def test_small_only_fixed_point_is_an_optional_anchor(self):
        parent = [1, 2, 4, 5, 6, 3]  # Only position 2 admits a concrete inverse move.
        for flags, expected in (([], parent), (["--all-fixed-points"], [2, 1, 4, 5, 6, 3])):
            with self.subTest(flags=flags), TemporaryDirectory() as directory:
                root = Path(directory)
                (root / "parent.txt").write_text(" ".join(map(str, parent)))
                subprocess.run([SOLVER, "6", "--benchmark", "--record-start", "parent.txt",
                                "--algorithm", "fixed-point-beam", "--beam-width", "8", "--pivot-limit", "0",
                                "--max-generated-nodes", "1", "--metrics-json", "metrics.json", *flags],
                               cwd=root, capture_output=True, check=True, timeout=5)
                self.assertEqual(list(map(int, (root / "best.txt").read_text().split())), expected)
                self.assertEqual(metrics_at(root)["best_score"], verify(expected, 6))

    def test_history_beam_both_deck_representations(self):
        for n in (39, 64):
            outputs = []
            for _ in range(2):
                with TemporaryDirectory() as directory:
                    run = run_solver(directory, n, "--algorithm", "fixed-point-beam", "--history-beam",
                                     "--all-fixed-points", "--max-generated-nodes", "2000", beam_width=8)
                    deck, m = self.assert_valid(directory, run, n, node_limit=2000)
                    self.assertTrue(m["config"]["history_beam"] and m["config"]["all_fixed_points"])
                    self.assertGreater(m["stats"]["beam_prunes"], 0)
                    outputs.append((deck, m["stats"]))
            self.assertEqual(*outputs)

    def test_cut_parents_keep_local_suffix_and_global_record(self):
        from benchmark.fixed_history import flip_sequence
        start = list(map(int, (ROOT / "research/data/n39-1347.txt").read_text().split()))
        for n in (39, 64):
            deck = start + list(range(40, n + 1))
            original = flip_sequence(deck)
            positions = []
            for mode in ("restart", "carry"):
                with self.subTest(n=n, mode=mode), TemporaryDirectory() as directory:
                    root = Path(directory)
                    (root / "start").write_text(" ".join(map(str, deck)))
                    subprocess.run([SOLVER, str(n), "--benchmark", "--record-start", "start",
                                    "--algorithm", "fixed-point-beam", "--all-fixed-points", "--history-beam",
                                    "--cut-policy", mode, "--pivot-limit", "160", "--beam-width", "8",
                                    "--seed", "41", "--max-generated-nodes", "100000", "--metrics-json", "metrics.json"],
                                   cwd=root, capture_output=True, check=True, timeout=10)
                    metrics = metrics_at(root)
                    cuts = metrics["cuts"]
                    positions.append([c["cut"] for c in cuts])
                    self.assertEqual([int((t - 1) // 20) for t in positions[-1]], list(range(8)))
                    self.assertEqual(metrics["config"]["cut_policy"], mode)
                    self.assertEqual(metrics["stats"]["generated_nodes"], 100000)
                    self.assertEqual(len(original), metrics["initial_score"])
                    best = list(map(int, (root / "best.txt").read_text().split()))
                    self.assertEqual(verify(best, n), metrics["best_score"])
                    self.assertGreaterEqual(metrics["best_score"], len(original))
                    for c in cuts:
                        moves = flip_sequence(c["best_permutation"])
                        self.assertEqual(verify(c["best_permutation"], n), c["best_score"])
                        self.assertEqual(c["start_score"], len(original) - c["cut"])
                        self.assertGreaterEqual(c["best_score"], c["start_score"])
                        self.assertEqual(moves[c["best_score"] - c["start_score"]:], original[c["cut"]:])
                        self.assertLessEqual(c["best_score"], metrics["best_score"])
                    self.assertEqual(any(c["subrecord_parent_uses"] for c in cuts), mode == "carry")
            self.assertEqual(*positions)

    def test_cut_policy_without_a_positive_cut(self):
        with TemporaryDirectory() as directory:
            run = run_solver(directory, 9, "--algorithm", "fixed-point-beam", "--cut-policy", "carry",
                             "--pivot-limit", "0", "--max-generated-nodes", "2000")
            _, metrics = self.assert_valid(directory, run, 9, node_limit=2000)
            self.assertEqual([(c["cut"], c["start_score"]) for c in metrics["cuts"]], [(0, 0)])
            self.assertEqual(metrics["cuts"][0]["best_score"], metrics["best_score"])

    def test_terminal_beam_matches_full_replay_at_width_one(self):
        # Independent oracle: score each child from its original start. The
        # native solver instead scores only the extension from the saved end.
        for n in range(2, 8):
            parents = {1: ([1], 0)}
            count = 0
            best_score = 0
            for m in range(1, n):
                for tail in ([m+3, 1, m+2, m+1], [m+3, m+2, 1, m+1], [m+2, 1, m+1], [m+1, 1]):
                    size = m + len(tail) - 1
                    if size > n:
                        continue
                    count += 1
                    start = [tail[0] if card == 1 else card for card in parents[m][0]] + tail[1:]
                    score = verify(start, size)
                    if size not in parents or score > parents[size][1]:
                        parents[size] = (start, score)
                    best_score = max(best_score, score)
            with self.subTest(n=n), TemporaryDirectory() as directory:
                run = run_solver(directory, n, "--algorithm", "terminal-dfs", "--max-generated-nodes", str(count))
                _, metrics = self.assert_valid(directory, run, n, node_limit=count)
                self.assertEqual(metrics["best_score"], best_score)

    def test_compact_forward_matches_int_storage_across_card_width_boundaries(self):
        for n in (63, 64, 255, 256, 999, 1000):
            with self.subTest(n=n):
                outputs = []
                for args in ((), ("--compact-forward",)):
                    with TemporaryDirectory() as directory:
                        run = run_solver(directory, n, "--algorithm", "forward-dfs", "--max-generated-nodes", "2000",
                                         *args)
                        deck, metrics = self.assert_valid(directory, run, n, node_limit=2000)
                        self.assertEqual(metrics["config"].get("compact_forward", False), bool(args))
                        outputs.append((deck, metrics["stats"], [(e["generated_nodes"], e["score"])
                                                                 for e in metrics["history"]]))
                self.assertEqual(*outputs)

    def test_historical_binaries_start_at_identity_and_obey_budget(self):
        binaries = [SOLVER.with_name(name) for name in ("legacy-f682990", "legacy-499c7f1")]
        if not all(binary.is_file() for binary in binaries):
            self.skipTest("build historical benchmark binaries with make research-bench")
        for binary in binaries:
            for limit in (0, 50):
                with self.subTest(binary=binary.name, limit=limit), TemporaryDirectory() as directory:
                    (Path(directory) / "records.tsv").write_text("old solver must not read this")
                    run = run_solver(directory, 64, "--max-generated-nodes", str(limit), solver=binary)
                    deck, m = self.assert_valid(directory, run, 64, node_limit=limit)
                    self.assertEqual(m["stats"]["generated_nodes"], limit)
                    if not limit:
                        self.assertEqual(deck, list(range(1, 65)))
                    else:
                        self.assertGreater(m["best_score"], 0)

    def test_time_limit_and_first_budget(self):
        for n in (63, 64, 999, 1000):
            with self.subTest(n=n), TemporaryDirectory() as directory:
                run = run_solver(directory, n, "--time-limit-ms", "8", "--max-generated-nodes", "100000000")
                _, m = self.assert_valid(directory, run, n, time_limit=8, node_limit=100000000)
                self.assertEqual(m["stop_reason"], "time_limit")
                self.assertGreaterEqual(m["search_elapsed_ms"], 8)
                self.assertLessEqual(m["search_elapsed_ms"], 58)
        with TemporaryDirectory() as directory:
            run = run_solver(directory, 63, "--time-limit-ms", "500", "--max-generated-nodes", "1")
            _, m = self.assert_valid(directory, run, 63, time_limit=500, node_limit=1)
            self.assertEqual(m["stop_reason"], "node_limit")
            self.assertEqual(m["best_score"], 1)

    def test_wildcard_boundary_and_empty_beam_budget(self):
        with TemporaryDirectory() as directory:
            run = run_solver(directory, 63, "--algorithm", "wildcard-beam", "--max-generated-nodes", "1")
            self.assert_valid(directory, run, 63, node_limit=1)
        with TemporaryDirectory() as directory:
            run = run_solver(directory, 64, "--algorithm", "wildcard-beam", "--max-generated-nodes", "1")
            self.assertEqual(run.returncode, 2)
            self.assertIn("unsupported", run.stderr)
            self.assertFalse((Path(directory) / "metrics.json").exists())
        with TemporaryDirectory() as directory:
            run = run_solver(directory, 64, "--algorithm", "reverse-beam", "--beam-extra-depth", "0",
                             "--max-generated-nodes", "1")
            _, m = self.assert_valid(directory, run, 64, node_limit=1)
            self.assertEqual(m["stop_reason"], "exhausted")
            self.assertEqual(m["best_score"], 0)


@unittest.skipUnless(SOLVER.is_file(), "build the C++ solver with make")
class BenchmarkRunnerTests(unittest.TestCase):
    def run_with(self, root, *options):
        return subprocess.run([
            sys.executable, RUNNER, "--preset", "tiny", "--presets", root / "presets.json",
            "--variants", root / "variants.json", "--node-timeout-seconds", "0.25",
            "--out", root / "run", *options,
        ], cwd=ROOT, text=True, capture_output=True, timeout=10)

    def fixture(self, root, variants):
        (root / "presets.json").write_text(json.dumps({
            "presets": {"tiny": {"n": [7, 64], "repeats": 1, "max_generated_nodes": 3}},
        }))
        (root / "variants.json").write_text(json.dumps({"variants": variants}))

    def test_statuses_and_verified_results(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            variants = [
                {"name": "baseline", "binary": str(SOLVER)},
                {"name": "wildcard", "binary": str(SOLVER), "args": ["--algorithm", "wildcard-beam", "--beam-width", "4"]},
            ]
            for name, script in {
                "crash": "raise SystemExit(5)",
                "bad": "from pathlib import Path\nPath('metrics.json').write_text('{}')",
                "slow": "import time\ntime.sleep(5)",
            }.items():
                binary = root / name
                binary.write_text(f"#!{sys.executable}\n{script}\n")
                binary.chmod(0o755)
                variants.append({"name": name, "binary": name})
            self.fixture(root, variants)
            run = self.run_with(root)
            self.assertEqual(run.returncode, 1, run.stderr)
            summary = json.loads((root / "run" / "summary.json").read_text())
            indexed = {(row["variant"], row["n"]): row for row in summary["trials"]}
            for name, n, status, reason in [
                ("baseline", 7, "ok", None), ("baseline", 64, "ok", None), ("wildcard", 7, "ok", None),
                ("wildcard", 64, "unsupported", "wildcard_size_limit"), ("crash", 7, "error", "nonzero_exit"),
                ("bad", 7, "error", "invalid_metrics"), ("slow", 7, "timeout", "process_timeout"),
            ]:
                row = indexed[name, n]
                self.assertEqual((row["status"], row["failure_reason"]), (status, reason))
                self.assertEqual("metrics" in row, status == "ok")
            report = subprocess.run([sys.executable, ROOT / "benchmark/analyze.py", "--run", root / "run"],
                                    text=True, capture_output=True, timeout=5)
            self.assertEqual(report.returncode, 0, report.stderr)
            self.assertIn("wildcard_size_limit", (root / "run" / "report.html").read_text())
            self.assertIn("process_timeout", (root / "run" / "summary.csv").read_text())

    def test_resume_requires_matching_hashes_and_clean_artifacts(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / "test-solver"
            binary.write_bytes(SOLVER.read_bytes())
            binary.chmod(0o755)
            self.fixture(root, [{"name": "baseline", "binary": binary.name}])
            run = self.run_with(root)
            self.assertEqual(run.returncode, 0, run.stderr)
            resumed = self.run_with(root, "--resume")
            self.assertEqual(resumed.returncode, 0, resumed.stderr)
            self.assertIn("2 reused", resumed.stdout)
            target = root / "run" / "runs" / "baseline" / "n7-r0"
            (target / "attempt-001" / "best.txt").write_text("corrupted")
            repaired = self.run_with(root, "--resume")
            self.assertEqual(repaired.returncode, 0, repaired.stderr)
            self.assertIn("1 reused", repaired.stdout)
            self.assertTrue((target / "attempt-002" / "best.txt").is_file())
            with binary.open("ab") as output:
                output.write(b"new hash")
            changed = self.run_with(root, "--resume")
            self.assertEqual(changed.returncode, 2)
            self.assertIn("binary hash changed", changed.stderr)
