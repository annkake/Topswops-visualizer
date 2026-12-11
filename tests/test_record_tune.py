import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from benchmark.common import read_json
from benchmark.record_tune import main


@unittest.skipUnless(importlib.util.find_spec("optuna"), "requires the dedicated Optuna environment")
class RecordTuningTests(unittest.TestCase):
    def test_sqlite_resume_and_two_budget_selection(self):
        def evaluation(root, inputs, cases, budget, args):
            return [{**c, "status": "ok", "initial": inputs[c["n"]][1],
                     "best": "fixture", "metrics": {"best_score": inputs[c["n"]][1],
                                                   "stats": {"forward_prunes": 0}}} for c in cases]

        with TemporaryDirectory() as temp, patch("benchmark.record_tune.evaluate", side_effect=evaluation) as ev:
            argv = ["tune", "--out", temp, "--trials", "1", "--repeats", "1", "--validation-repeats", "1",
                    "--n", "50", "--validation-n", "63", "128"]
            with patch("sys.argv", argv):
                main()
                first = ev.call_count
                main()
                self.assertEqual(ev.call_count - first, first - 2)
            for budget in (1000, 30000):
                report = read_json(Path(temp) / f"selection-{budget}ms.json")
                self.assertEqual(report["selected_args"], report["baseline_args"])
                self.assertEqual(report["comparison"]["ties"], 2)
                self.assertEqual({case["n"] for case in report["cases"]}, {63, 128})
