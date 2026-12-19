"""Check pairing, order reproducibility and outcome accounting without a dataset."""
from contextlib import redirect_stderr
from io import StringIO
import json
import unittest
from unittest.mock import patch

import pipeline
import sensitivity as study


class SensitivityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(study.ARTIFACT.read_bytes())
        cls.cases = {c["id"]: c for c in cls.report["cases"]}
        cls.reference = json.loads(pipeline.ARTIFACT.read_bytes())

    def test_64_distinct_orders_of_the_same_positions(self):
        size = self.report["total"]
        base = list(range(size))
        self.assertEqual(study.permutation(size, 1), base)
        orders = set()
        for run in range(1, 65):
            order = study.permutation(size, run)
            self.assertEqual(sorted(order), base)
            self.assertEqual(order, study.permutation(size, run))
            orders.add(tuple(order))
        self.assertEqual(len(orders), 64)
        for run in (0, 65):
            with self.assertRaises(ValueError):
                study.permutation(size, run)

    def test_same_stream_for_all_four_comparisons(self):
        source = list(range(13))
        seen = []

        def record(values, scenario, policy):
            seen.append((tuple(values), scenario, policy))
            return dict(review_on_time=1)

        with patch.object(pipeline, "replay", record):
            study.experiment(source)
        self.assertEqual(len(seen), 64 * 4)
        for i in range(64):
            sample = seen[i * 4:(i + 1) * 4]
            self.assertEqual({t[0] for t in sample}, {tuple(study.permutation(13, i + 1))})
            self.assertEqual({t[1:] for t in sample},
                             {(s, p) for s in ("outage", "limited") for p in ("fifo", "priority")})
        self.assertEqual(source, list(range(13)))

    def test_first_run_reproduces_public_pipeline(self):
        self.assertEqual(self.report["runs"], 64)
        self.assertEqual(set(self.cases), {"outage", "limited"})
        for field in ("source_sha256", "total", "review_total", "threshold",
                      "batch_size", "synthetic_link", "deadline_s"):
            self.assertEqual(self.report[field], self.reference[field])
        self.assertEqual(self.report["first_order"], self.reference["order"])
        for previous in self.reference["cases"]:
            if previous["id"] in self.cases:
                first = self.cases[previous["id"]]["trials"][0]
                for policy in ("fifo", "priority"):
                    self.assertEqual(first[policy], previous[policy])

    def test_counts_cover_each_input_once(self):
        outcomes = {"review_on_time", "correct_on_time", "wrong_on_time", "late", "missing"}
        clean = next(c["fifo"] for c in self.reference["cases"] if c["id"] == "clean")
        for scenario, case in self.cases.items():
            self.assertEqual(len(case["trials"]), 64)
            for trial in case["trials"]:
                self.assertEqual(set(trial), {"fifo", "priority"})
                for r in trial.values():
                    self.assertEqual(set(r), outcomes | {"duplicates"})
                    self.assertTrue(all(type(v) is int and v >= 0 for v in r.values()))
                    self.assertEqual(sum(r[k] for k in outcomes), 705)
                    self.assertEqual(r["duplicates"], 0)
                    for field in ("review_on_time", "correct_on_time", "wrong_on_time"):
                        self.assertLessEqual(r[field], clean[field])
                    if scenario == "outage":
                        self.assertEqual(r["missing"], 0)
                # FIFO timing is independent of the order of review flags.
                counts = trial["fifo"]
                self.assertEqual((counts["late"], counts["missing"]),
                                 (290, 0) if scenario == "outage" else (50, 120))

    def test_pair_before_finding_the_median(self):
        trials = [dict(fifo={"n": a}, priority={"n": b}) for a, b in
                  [(1, 4), (5, 1), (8, 9), (10, 10)]]
        self.assertEqual(study.summarize(trials)["n"],
                         dict(min=-4, median=0.5, max=3, higher=2, equal=1, lower=1))

    def test_saved_deltas_and_decision_tradeoff(self):
        for scenario, case in self.cases.items():
            self.assertEqual(study.summarize(case["trials"]), case["delta"])
            self.assertEqual(case["delta"]["review_on_time"]["higher"], 64)
            self.assertEqual(case["delta"]["correct_on_time"]["lower"], 64)
            diffs = [sum(t["fifo"][k] - t["priority"][k] for k in ("late", "missing"))
                     for t in case["trials"]]
            stats = (sum(d > 0 for d in diffs), diffs.count(0), sum(d < 0 for d in diffs))
            self.assertEqual(stats, (64, 0, 0) if scenario == "outage" else (28, 6, 30))

    def test_stale_report_rejected(self):
        output = StringIO()
        with patch.object(study, "build", return_value={}), redirect_stderr(output):
            with self.assertRaises(SystemExit) as error:
                study.main(["--zip", "unused", "--check"])
        self.assertNotEqual(error.exception.code, 0)
        self.assertIn("differs", output.getvalue())


if __name__ == "__main__":
    unittest.main()
