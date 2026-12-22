"""Independent checks of the AI-assisted scenario planner using aggregate data."""
from copy import deepcopy
from fractions import Fraction
from pathlib import Path
import json
import unittest

from novelty import project


class NoveltyTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(Path(__file__).with_name("open_set.json").read_text("utf-8"))

    def test_entire_integer_mix_against_analytic_regions(self):
        # With caps 66 and 18, guarded 0.15 requires n >= 134 for known
        # errors AND n <= 134 for false accepts. Margin 0.25 covers n <= 268,
        # margin 0.40 covers n <= 603. The remaining options are infeasible
        # or dominated for these caps. Use printed group review counts only.
        den = 705 * 134
        original = deepcopy(self.data)
        for n in range(840):
            result = project(self.data, n, 425, 66, 18)
            if n > 603:
                for field in ("choice", "leanest", "minimum", "shortfall"):
                    self.assertIsNone(result[field], (n, field))
                continue
            if n == 134:
                rule, threshold, held, deferred = "guarded", .15, 309, 116
            elif n <= 268:
                rule, threshold, held, deferred = "margin", .25, 433, 125
            else:
                rule, threshold, held, deferred = "margin", .4, 599, 130
            units = held * (839 - n) * 134 + deferred * n * 705
            needed = (units + den - 1) // den
            lean = result["leanest"]
            self.assertEqual((lean["rule"], lean["threshold"]), (rule, threshold), n)
            self.assertEqual(lean["reviews"], Fraction(units, den), n)
            self.assertEqual((result["minimum"], result["shortfall"]),
                             (needed, needed - 425), n)
            self.assertEqual(result["choice"], lean if n == 134 else None, n)
        self.assertEqual(self.data, original)

    def test_fractional_cap_excess_must_not_be_rounded_away(self):
        # At 133, known errors at guarded .15 exceed 66 by 66/705.
        # At 135, unfamiliar acceptances exceed 18 by 18/134.
        for n, minimum in ((133, 558), (134, 425), (135, 559)):
            self.assertEqual(project(self.data, n, 839, 66, 18)["minimum"], minimum)

    def test_fractional_reviews_ceil_once_after_summing(self):
        # 704 known + 135 unfamiliar. 558.318... reviews cannot fit 558 slots.
        low = project(self.data, 135, 558, 66, 18)
        self.assertEqual((low["choice"], low["shortfall"]), (None, 1))
        row = project(self.data, 135, 559, 66, 18)["choice"]
        self.assertEqual(row["correct"], Fraction(245 * 704, 705))
        self.assertEqual(row["wrong"], Fraction(27 * 704, 705))
        self.assertEqual(row["false_accept"], Fraction(9 * 135, 134))
        self.assertEqual(sum(row[k] for k in ("correct", "wrong", "false_accept", "reviews")), 839)
        # Here rounding the two groups up separately wastes one extra slot.
        self.assertIsNotNone(project(self.data, 133, 558, 66, 18)["choice"])

    def test_optimal_is_not_always_leanest(self):
        # Synthetic valid counts. Guarded .15 uses one more review but
        # labels one extra clip correctly by preventing two known errors.
        point = self.data["points"][3]
        point["margin"] = deepcopy(point["guarded"])
        point["margin"]["known"].update(correct=329, wrong=68, review=308)
        for slots, expected in ((424, "margin"), (425, "guarded")):
            result = project(self.data, 134, slots, 68, 18)
            self.assertEqual(result["leanest"]["rule"], "margin")
            self.assertEqual(result["choice"]["rule"], expected)
            self.assertEqual(result["minimum"], 424)

    def test_all_unfamiliar_zero_budget(self):
        result = project(self.data, 839, 0, 0, 839)
        self.assertEqual((result["minimum"], result["shortfall"]), (0, 0))
        self.assertEqual(result["choice"]["false_accept"], 839)
        self.assertEqual(result["choice"]["correct"], 0)

    def test_invalid_limits_or_mix(self):
        for i in range(4):
            for bad in (-1, True, False, 3.0, "2", None):
                args = [134, 425, 66, 18]
                args[i] = bad
                with self.subTest(args=args), self.assertRaises(ValueError):
                    project(self.data, *args)
        with self.assertRaises(ValueError):
            project(self.data, 840, 425, 66, 18)

    def test_contradictory_group_counts(self):
        policy = self.data["points"][-1]["guarded"]
        policy["known"]["review"] += 1
        policy["unknown"]["review"] -= 1
        with self.assertRaises(ValueError):
            project(self.data, 134, 425, 66, 18)

    def test_zero_denominator(self):
        self.data["unknown"] = 0
        for point in self.data["points"]:
            for rule in ("guarded", "margin"):
                point[rule]["unknown"].update(false_accept=0, review=0)
        with self.assertRaises(ValueError):
            project(self.data, 10, 425, 66, 18)
