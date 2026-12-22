"""Independent aggregate-count checks for the review capacity planner."""
from copy import deepcopy
from itertools import product
import json
from pathlib import Path
import unittest

from capacity import plan


# Transcribed known hits, known errors and unfamiliar acceptances. Infer
# reviews by conservation of the original 839 clips, without reading deferrals.
COUNTS = [
    (0, (499, 206, 134), (465, 194, 50)),
    (.05, (453, 149, 59), (428, 141, 40)),
    (.10, (397, 96, 38), (381, 94, 28)),
    (.15, (339, 66, 21), (330, 66, 18)),
    (.25, (245, 27, 9), (242, 27, 9)),
    (.40, (95, 11, 4), (95, 11, 4)),
]
EXPECTED = [
    dict(rule=rule, threshold=t, correct=c, wrong=w, false_accept=f, reviews=839-c-w-f)
    for t, m, g in COUNTS
    for rule, (c, w, f) in (("margin", m), ("guarded", g))
]


class CapacityTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(Path(__file__).with_name("open_set.json").read_text("utf-8"))

    def test_rows_match_manual_counts_and_input_unchanged(self):
        original = deepcopy(self.data)
        self.assertEqual(plan(self.data, 425, 66, 18)["rows"], EXPECTED)
        self.assertEqual(self.data, original)

    def test_last_review_slot(self):
        # Margin 0.15 fits 424 slots but exceeds the false-acceptance limit.
        for slots, choice, deficit in ((424, None, 1), (425, EXPECTED[7], 0)):
            with self.subTest(slots=slots):
                result = plan(self.data, slots, 66, 18)
                self.assertEqual(result["minimum"], 425)
                self.assertEqual(result["shortfall"], deficit)
                self.assertEqual(result["choice"], choice)

    def test_unreachable_caps_even_with_unlimited_review_capacity(self):
        for wrong, false in ((10, 134), (705, 3), (0, 0)):
            result = plan(self.data, 10000, wrong, false)
            for field in ("minimum", "shortfall", "choice"):
                self.assertIsNone(result[field])

    def test_zero_review_and_tie_preference(self):
        self.assertEqual(plan(self.data, 0, 206, 134)["choice"], EXPECTED[0])
        self.assertEqual(plan(self.data, 729, 11, 4)["choice"], EXPECTED[10])

    def test_all_published_policy_boundaries(self):
        # For this particular dataset, descending hits match the printed
        # order, with margin first at the only tied threshold.
        slots = {max(0, row["reviews"]-i) for row in EXPECTED for i in (0, 1)}
        wrong = {row["wrong"] for row in EXPECTED}
        false = {row["false_accept"] for row in EXPECTED}
        for s, w, f in product(slots, wrong, false):
            allowed = [r for r in EXPECTED if r["wrong"] <= w and r["false_accept"] <= f]
            minimum = min(r["reviews"] for r in allowed)
            choice = next((r for r in allowed if r["reviews"] <= s), None)
            result = plan(self.data, s, w, f)
            self.assertEqual((result["choice"], result["minimum"], result["shortfall"]),
                             (choice, minimum, max(0, minimum-s)), (s, w, f))

    def test_limits_require_nonnegative_whole_counts(self):
        for index, value in product(range(3), (-1, False, True, 1.0, "1", None)):
            args = [425, 66, 18]
            args[index] = value
            with self.subTest(args=args), self.assertRaises(ValueError):
                plan(self.data, *args)

    def test_missing_or_duplicated_operating_point(self):
        for invalid in ("missing", "duplicate", "extra", "wrong", "bool", "rule"):
            data = deepcopy(self.data)
            points = data["points"]
            if invalid == "missing":
                points.pop()
            elif invalid == "duplicate":
                points[-1] = points[0]
            elif invalid == "extra":
                points.append(points[0])
            elif invalid == "rule":
                del points[-1]["guarded"]
            else:
                points[0]["threshold"] = False if invalid == "bool" else .01
            with self.subTest(case=invalid), self.assertRaises(ValueError):
                plan(data, 0, 206, 134)

    def test_wrong_group_totals_even_if_combined_count_is_preserved(self):
        rule = self.data["points"][3]["guarded"]
        rule["known"]["review"] += 1
        rule["unknown"]["review"] -= 1
        with self.assertRaises(ValueError):
            plan(self.data, 425, 66, 18)

    def test_bad_counts_are_rejected_even_on_unused_rules(self):
        for bad in (False, 0.0, -1, "0", None):
            data = deepcopy(self.data)
            known = data["points"][0]["margin"]["known"]
            known["review"] = bad
            if bad == -1:
                known["correct"] += 1
            with self.subTest(count=bad), self.assertRaises(ValueError):
                plan(data, 729, 11, 4)

    def test_source_totals_must_match_all_rules(self):
        for field in ("known", "unknown"):
            data = deepcopy(self.data)
            data[field] += 1
            with self.subTest(field=field), self.assertRaises(ValueError):
                plan(data, 425, 66, 18)
