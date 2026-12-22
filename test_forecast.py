"""AI-assisted offline cross-checks for the browser planner and its Python model."""
from copy import deepcopy
import json
from pathlib import Path
import re
import subprocess
import unittest

from capacity import _rows
from novelty import project
from range_plan import plan_range

ROOT = Path(__file__).resolve().parent
DRIVER = """
const payload = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
const original = JSON.stringify(payload.rows);
const answers = payload.cases.map(args => {
    try {
        const evaluate = payload.boundary ? reviewBoundary : forecast;
        return evaluate(payload.rows, ...args);
    } catch (error) {
        return {rejected: true, message: String(error)};
    }
});
if (JSON.stringify(payload.rows) !== original) throw Error("input rows mutated");
process.stdout.write(JSON.stringify(answers));
"""


class ForecastTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = ROOT / "forecast.js"
        if source.exists():
            cls.engine = source.read_text("utf-8")
        else:
            html = (ROOT / "forecast.html").read_text("utf-8")
            cls.engine = re.search(r'<script id="engine">(.*?)</script>', html, re.S)[1]
        cls.report = json.loads((ROOT / "open_set.json").read_text("utf-8"))

    def run_cases(self, report, cases, *, boundary=False):
        data = {"rows": list(_rows(report)), "cases": cases, "boundary": boundary}
        run = subprocess.run(["node", "-e", self.engine + "\n" + DRIVER],
                             input=json.dumps(data), text=True, capture_output=True, timeout=10)
        self.assertEqual(run.returncode, 0, run.stderr)
        results = json.loads(run.stdout)
        self.assertEqual(len(results), len(cases))
        return results

    def compare(self, cases, report=None):
        if report is None:
            report = self.report
        answers = self.run_cases(report, cases)
        for args, result in zip(cases, answers):
            with self.subTest(args=args):
                self.assertNotIn("rejected", result)
                expected = plan_range(report, *args)
                low, high, slots, wrong, false = args
                curve = [project(report, n, slots, wrong, false)["minimum"]
                         for n in range(low, high + 1)]
                informed = None if None in curve else max(curve)
                extra = None if expected["minimum"] is None else expected["minimum"] - informed
                self.assertEqual(result["curve"], curve)
                self.assertEqual(result["informed"], informed)
                self.assertEqual(result["extra"], extra)
                for key in ("minimum", "shortfall"):
                    self.assertEqual(result[key], expected[key])
                for key in ("choice", "leanest"):
                    row = expected[key]
                    actual = result[key]
                    if row is None:
                        self.assertIsNone(actual)
                        continue
                    self.assertEqual(actual["rule"], row["rule"])
                    self.assertEqual(actual["threshold"], row["threshold"])
                    for field in ("correct", "wrong", "false_accept", "reviews"):
                        self.assertAlmostEqual(actual[field], float(row[field]), places=10)
        return answers

    def test_foreknowledge_and_budget_are_different(self):
        results = self.compare([(100, 200, slots, 66, 30) for slots in (558, 579, 580, 839)])
        self.assertEqual([r["extra"] for r in results], [22]*4)
        self.assertEqual([r["shortfall"] for r in results], [22, 1, 0, 0])

    def test_full_support_and_no_solution_tail(self):
        result, = self.compare([(0, 839, 839, 66, 18)])
        self.assertEqual(result["curve"][603:605], [786, None])
        self.assertIsNone(result["informed"])

    def test_fractional_caps_and_rounding(self):
        self.compare([(n, n, s, 66, 18) for n, s in
                      [(133, 558), (134, 424), (134, 425), (135, 558), (135, 559),
                       (268, 601), (269, 746), (603, 786), (604, 839)]])

    def test_extreme_inputs_and_ties(self):
        self.compare([(0, 0, 0, 839, 0), (839, 839, 0, 0, 839),
                      (0, 839, 0, 839, 839), (0, 839, 0, 0, 0)])

    def test_each_mix_feasible_but_no_common_policy(self):
        # A synthetic choice of accepting all known or all unfamiliar clips.
        # Either group can fit the cap on its own at a given mix.
        report = deepcopy(self.report)
        for point in report["points"]:
            point["margin"]["known"].update(correct=0, wrong=705, review=0)
            point["margin"]["unknown"].update(false_accept=0, review=134)
            point["guarded"]["known"].update(correct=0, wrong=0, review=705)
            point["guarded"]["unknown"].update(false_accept=134, review=0)
        result, = self.compare([(419, 420, 839, 419, 419)], report)
        self.assertEqual(result["informed"], 420)
        self.assertIsNone(result["minimum"])
        self.assertIsNone(result["extra"])
        boundary, = self.check_boundaries(report, [(419, 839, 419, 419)])
        self.assertEqual(boundary["end"], 419)
        self.assertIsNone(boundary["needed"])

    def test_low_endpoint_can_require_more_reviews(self):
        report = deepcopy(self.report)
        for point in report["points"]:
            for rule in ("guarded", "margin"):
                point[rule]["known"].update(correct=0, wrong=0, review=705)
                point[rule]["unknown"].update(false_accept=134, review=0)
        self.compare([(100, 200, 738, 0, 200), (100, 200, 739, 0, 200)], report)
        failed, exact = self.check_boundaries(report, [(100, 738, 0, 200), (100, 739, 0, 200)])
        self.assertIsNone(failed["end"])
        self.assertEqual(exact["end"], 200)

    def check_boundaries(self, report, cases):
        answers = self.run_cases(report, cases, boundary=True)
        for args, answer in zip(cases, answers):
            with self.subTest(boundary=args):
                low, slots, wrong, false = args
                # Sweep forward, permanently dropping policies at their first
                # failing mix. Compute reviews from each group's deferred count.
                survivors = list(_rows(report))
                end = first = None
                den = 705 * 134
                for n in range(low, 840):
                    a, b = (839 - n) * 134, n * 705
                    survivors = [
                        r for r in survivors
                        if r["wrong"] * a <= wrong * den
                        and r["false_accept"] * b <= false * den
                        and (705 - r["correct"] - r["wrong"]) * a
                        + (134 - r["false_accept"]) * b <= slots * den
                    ]
                    if not survivors:
                        first = n
                        break
                    end = n
                policy = needed = shortfall = None
                if end is not None:
                    best = plan_range(report, low, end, slots, wrong, false)["leanest"]
                    policy = dict(best)
                    for key in ("correct", "wrong", "false_accept", "reviews"):
                        policy[key] = float(policy[key])
                if first is not None:
                    failure = plan_range(report, low, first, slots, wrong, false)
                    self.assertIsNone(failure["choice"])
                    needed, shortfall = failure["minimum"], failure["shortfall"]
                self.assertEqual(answer, dict(end=end, firstFail=first, policy=policy,
                                              needed=needed, shortfall=shortfall))
        return answers

    def test_budget_boundary_and_jump_in_demand(self):
        results = self.check_boundaries(self.report, [
            (100, 558, 66, 30), (100, 579, 66, 30), (100, 580, 66, 30),
            (134, 425, 66, 18), (134, 424, 66, 18), (100, 558, 70, 30)
        ])
        self.assertEqual([r["end"] for r in results], [134, 199, 203, 134, None, 223])
        self.assertEqual([r["shortfall"] for r in results], [1, 1, 1, 134, 1, 29])

    def test_boundary_zero_full_and_impossible_ranges(self):
        results = self.check_boundaries(self.report, [
            (0, 0, 839, 0), (0, 839, 839, 839), (839, 0, 0, 839),
            (603, 839, 66, 18), (604, 839, 66, 18), (839, 839, 0, 0)
        ])
        self.assertEqual([r["end"] for r in results], [0, 839, 839, 603, None, None])
        self.assertTrue(all(r["needed"] is None for r in results))

    def test_boundary_validates_even_at_last_mix(self):
        cases = [[], [839, 0, 0]]
        for i in range(4):
            for invalid in (-1, 840, 1.5, "1", True, None):
                args = [839, 0, 0, 839]
                args[i] = invalid
                cases.append(args)
        for args, result in zip(cases, self.run_cases(self.report, cases, boundary=True)):
            self.assertTrue(result.get("rejected"), args)

    def test_invalid_limits_rejected_without_coercion(self):
        cases = [[200, 100, 580, 66, 30]]
        for index in range(5):
            for invalid in (-1, 840, 1.5, "1", True, None):
                args = [0, 839, 580, 66, 30]
                args[index] = invalid
                cases.append(args)
        for args, result in zip(cases, self.run_cases(self.report, cases)):
            self.assertTrue(result.get("rejected"), args)
