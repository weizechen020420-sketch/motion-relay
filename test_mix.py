"""Independent checks against published counts, using synthetic prevalence shifts."""
from copy import deepcopy
from fractions import Fraction
import json
from pathlib import Path
import unittest

from mix import evaluate


class MixTests(unittest.TestCase):
    def setUp(self):
        self.report = json.loads(Path(__file__).with_name("neural.json").read_text("utf-8"))

    def test_observed_trials(self):
        before = deepcopy(self.report)
        result = evaluate(self.report)
        self.assertEqual(self.report, before)
        self.assertEqual(result["cadence"], Fraction(552, 705))
        self.assertEqual(result["fp32"], Fraction(578, 705))
        self.assertEqual(result["delta"], Fraction(26, 705))
        self.assertEqual(result["weights"], [Fraction(n, 705)
                                            for n in (102, 100, 101, 100, 100, 102, 100)])

    def test_each_integer_mix_by_replication(self):
        # Construct a cohort of 60,500 trials. Each non-walk observation occurs
        # (100-p) times and each walk observation occurs 605*p/100 times in
        # expectation. Scale by 100 again to make both counts integers.
        for p in range(101):
            with self.subTest(p=p):
                result = evaluate(self.report, p)
                rest, walk = (100-p)*100, 605*p
                total = 605*rest + 100*walk
                base = 473*rest + 79*walk
                net = 502*rest + 76*walk
                for key, correct in [("cadence", base), ("fp32", net), ("delta", net-base)]:
                    self.assertIsInstance(result[key], Fraction)
                    self.assertEqual(result[key], Fraction(correct, total))
                weights = result["weights"]
                self.assertTrue(all(isinstance(w, Fraction) for w in weights))
                self.assertEqual(weights, [Fraction(n*rest, total)
                                           for n in (102, 100, 101, 100, 100, 102)] +
                                 [Fraction(100*walk, total)])

    def test_rank_reversal(self):
        # Three copies of the 605 non-walk trials gain 87 correct decisions.
        # Twenty-nine copies of the 100 walk trials lose exactly that many.
        tie = Fraction(2900, 2900 + 1815)
        for p in (None, 0, 61, 62, 100):
            self.assertEqual(evaluate(self.report, p)["crossing"], tie)
        self.assertGreater(evaluate(self.report, 61)["delta"], 0)
        self.assertLess(evaluate(self.report, 62)["delta"], 0)

    def test_identical_strict_dominance_and_endpoint_tie(self):
        candidate = self.report["fp32"]
        candidate["confusion"] = deepcopy(self.report["cadence"]["confusion"])
        self.assertIsNone(evaluate(self.report)["crossing"])
        candidate["confusion"][0][0] += 1
        candidate["confusion"][0][6] -= 1
        self.assertEqual(evaluate(self.report)["crossing"], Fraction(1))
        candidate["confusion"][6][6] += 1
        candidate["confusion"][6][0] -= 1
        self.assertIsNone(evaluate(self.report)["crossing"])
        candidate["confusion"][0] = self.report["cadence"]["confusion"][0][:]
        self.assertEqual(evaluate(self.report)["crossing"], Fraction(0))

    def test_percentage_contract(self):
        for invalid in (True, False, -1, 101, 2.0, "65", [], Fraction(10)):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                evaluate(self.report, invalid)

    def test_bad_cells_even_at_zero_weight(self):
        for bad in (True, 1.0, "1", -1, None):
            report = deepcopy(self.report)
            row = report["fp32"]["confusion"][3]
            row[4] = bad  # Originally one.
            if bad == -1:
                row[3] += 2  # Preserve row totals to isolate cell checks.
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                evaluate(report, 100)

    def test_bad_matrix_shape_and_labels(self):
        for mutation in (lambda r: r.pop("cadence"),
                         lambda r: r["fp32"].pop("confusion"),
                         lambda r: r["fp32"]["confusion"].pop(),
                         lambda r: r["cadence"]["confusion"][2].append(0),
                         lambda r: r["classes"].__setitem__(1, "walk"),
                         lambda r: r["classes"].__setitem__(2, "unknown"),
                         lambda r: r.update(recordings=704)):
            report = deepcopy(self.report)
            mutation(report)
            with self.assertRaises(ValueError):
                evaluate(report)

    def test_equal_totals_but_different_support(self):
        rows = self.report["fp32"]["confusion"]
        rows[0][0] -= 1
        rows[1][1] += 1
        with self.assertRaises(ValueError):
            evaluate(self.report)

    def test_absent_class_is_not_a_zero_rate(self):
        for model in ("cadence", "fp32"):
            rows = self.report[model]["confusion"]
            rows[0][0] += sum(rows[1])
            rows[1] = [0]*7
        with self.assertRaises(ValueError):
            evaluate(self.report, 100)

    def test_class_order_follows_report(self):
        initial = evaluate(self.report, 85)
        self.report["classes"].reverse()
        for model in ("cadence", "fp32"):
            rows = self.report[model]["confusion"]
            rows.reverse()
            for row in rows:
                row.reverse()
        initial["weights"].reverse()
        self.assertEqual(evaluate(self.report, 85), initial)
