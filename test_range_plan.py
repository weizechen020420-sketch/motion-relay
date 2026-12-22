"""Independent exhaustive checks of fixed policies under simulated mix shifts."""
from copy import deepcopy
from fractions import Fraction
import json
from pathlib import Path
import unittest

from novelty import project
from range_plan import plan_range


def enumerate_mixes(report, low, high, slots, max_wrong, max_false):
    """Enumerate every integer mix using raw group counts and a common divisor."""
    k, u = report["known"], report["unknown"]
    denominator = k * u
    candidates = []
    for point in report["points"]:
        for rule in ("margin", "guarded"):
            known = point[rule]["known"]
            unknown = point[rule]["unknown"]
            observations = []
            for n in range(low, high + 1):
                a, b = (k + u - n) * u, n * k
                observations.append((known["correct"] * a, known["wrong"] * a,
                                     unknown["false_accept"] * b,
                                     known["review"] * a + unknown["review"] * b))
            correct, wrong, false, reviews = zip(*observations)
            if max(wrong) > max_wrong * denominator or max(false) > max_false * denominator:
                continue
            candidates.append(dict(rule=rule, threshold=point["threshold"],
                                   correct=Fraction(min(correct), denominator),
                                   wrong=Fraction(max(wrong), denominator),
                                   false_accept=Fraction(max(false), denominator),
                                   reviews=Fraction(max(reviews), denominator)))

    def rank(row):
        return (-row["correct"], row["reviews"], row["false_accept"], row["wrong"],
                row["rule"] != "margin", row["threshold"])

    candidates.sort(key=rank)
    leanest = min(candidates, key=lambda row: row["reviews"], default=None)
    minimum = None if not leanest else -(-leanest["reviews"] // 1)
    choice = next((row for row in candidates if row["reviews"] <= slots), None)
    return dict(leanest=leanest, choice=choice, minimum=minimum,
                shortfall=None if minimum is None else max(0, minimum - slots))


class RangePlanTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(Path(__file__).with_name("open_set.json").read_text("utf-8"))

    def test_exhaustive_reference(self):
        original = deepcopy(self.data)
        for args in ((0, 839, 839, 66, 18), (0, 839, 839, 66, 28),
                     (100, 200, 580, 66, 30), (133, 135, 425, 66, 18),
                     (0, 603, 786, 66, 18), (0, 604, 839, 66, 18),
                     (0, 839, 0, 839, 839), (12, 200, 459, 100, 50)):
            with self.subTest(args=args):
                self.assertEqual(plan_range(self.data, *args), enumerate_mixes(self.data, *args))
        self.assertEqual(self.data, original)

    def test_pointwise_feasible_but_no_single_setting_with_that_budget(self):
        pointwise = [project(self.data, n, 558, 66, 30) for n in range(100, 201)]
        self.assertTrue(all(p["choice"] for p in pointwise))
        self.assertEqual(max(p["minimum"] for p in pointwise), 558)
        fixed = plan_range(self.data, 100, 200, 558, 66, 30)
        self.assertIsNone(fixed["choice"])
        self.assertEqual((fixed["minimum"], fixed["shortfall"]), (580, 22))
        self.assertIsNone(plan_range(self.data, 100, 200, 579, 66, 30)["choice"])
        row = plan_range(self.data, 100, 200, 580, 66, 30)["choice"]
        self.assertEqual((row["rule"], row["threshold"]), ("margin", .25))
        self.assertEqual(row["reviews"], Fraction(639*433, 705) + Fraction(200*125, 134))
        self.assertEqual(row["wrong"], Fraction(739*27, 705))
        self.assertEqual(row["false_accept"], Fraction(200*9, 134))

    def test_single_mix_matches_existing_planner(self):
        for n in (0, 1, 133, 134, 135, 268, 269, 603, 604, 839):
            for limits in [(425, 66, 18), (839, 839, 839), (0, 0, 0)]:
                self.assertEqual(plan_range(self.data, n, n, *limits),
                                 project(self.data, n, *limits))

    def test_review_peak_at_low_end(self):
        # Synthetic reversal. A familiar clip always needs review, an unfamiliar
        # clip never does. Extremes of the columns need not occur at one mix.
        for point in self.data["points"]:
            for rule in ("margin", "guarded"):
                point[rule]["known"].update(correct=0, wrong=0, review=705)
                point[rule]["unknown"].update(false_accept=134, review=0)
        self.assertEqual(plan_range(self.data, 100, 200, 738, 0, 200)["shortfall"], 1)
        row = plan_range(self.data, 100, 200, 739, 0, 200)["choice"]
        self.assertEqual((row["reviews"], row["false_accept"]), (739, 200))
        self.assertEqual((row["rule"], row["threshold"]), ("margin", 0))

    def test_distinguish_minimum_from_highest_correct(self):
        point = self.data["points"][3]
        point["margin"] = deepcopy(point["guarded"])
        point["margin"]["known"].update(correct=329, wrong=68, review=308)
        result = plan_range(self.data, 133, 135, 426, 69, 19)
        self.assertEqual(result["leanest"]["rule"], "margin")
        self.assertEqual(result["choice"]["rule"], "guarded")
        self.assertEqual(result, enumerate_mixes(self.data, 133, 135, 426, 69, 19))

    def test_reject_invalid_intervals_and_limits(self):
        for i in range(5):
            for bad in (True, False, 1.0, "1", -1, None):
                args = [0, 839, 1, 1, 1]
                args[i] = bad
                with self.subTest(args=args), self.assertRaises(ValueError):
                    plan_range(self.data, *args)
        for bounds in ((1, 0), (0, 840), (840, 840)):
            with self.assertRaises(ValueError):
                plan_range(self.data, *bounds, 839, 66, 18)

    def test_reject_corrupt_and_empty_groups(self):
        counts = self.data["points"][-1]["guarded"]
        counts["known"]["review"] -= 1
        counts["unknown"]["review"] += 1
        with self.assertRaises(ValueError):
            plan_range(self.data, 134, 134, 425, 66, 18)
        counts["known"]["review"] += 1
        self.data["unknown"] = 0
        for point in self.data["points"]:
            for rule in ("margin", "guarded"):
                point[rule]["unknown"].update(false_accept=0, review=0)
        with self.assertRaises(ValueError):
            plan_range(self.data, 0, 0, 700, 66, 18)
