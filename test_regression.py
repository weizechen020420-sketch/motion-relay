"""Check the decision and attainable loss counts without paired source trials."""
from copy import deepcopy
from itertools import product
import json
from pathlib import Path
import subprocess
import sys
import unittest

from regression import evaluate
from train import CLASSES

HERE = Path(__file__).resolve().parent


def synthetic(*counts):
    """Build two matrices from (support, baseline hits, candidate hits) rows."""
    rows = list(counts) + [(1, 1, 1)] * (len(CLASSES) - len(counts))
    report = dict(classes=CLASSES[:], recordings=sum(row[0] for row in rows))
    for k, name in enumerate(("cadence", "fp32"), 1):
        matrix = []
        for i, row in enumerate(rows):
            cells = [0] * len(CLASSES)
            cells[i] = row[k]
            cells[(i + 1) % len(cells)] = row[0] - row[k]
            matrix.append(cells)
        report[name] = dict(confusion=matrix)
    return report


class RegressionTests(unittest.TestCase):
    def setUp(self):
        self.report = json.loads((HERE / "neural.json").read_text("utf-8"))

    def test_public_counts_and_decision(self):
        before = deepcopy(self.report)
        result = evaluate(self.report)
        self.assertEqual(self.report, before)
        self.assertIs(result["passed"], False)
        for key, value in dict(limit=2, total=705, base=552, new=578, lo=4, hi=127).items():
            self.assertIs(type(result[key]), int)
            self.assertEqual(result[key], value)
        expected = [
            ("climb_stairs", 102, 64, 69, 0, 33, False),
            ("drink_glass", 100, 94, 97, 0, 3, False),
            ("getup_bed", 101, 76, 75, 1, 26, False),
            ("pour_water", 100, 66, 84, 0, 16, False),
            ("sitdown_chair", 100, 92, 96, 0, 4, False),
            ("standup_chair", 102, 81, 81, 0, 21, False),
            ("walk", 100, 79, 76, 3, 24, True),
        ]
        fields = ("label", "n", "base", "new", "lo", "hi", "blocked")
        self.assertEqual(result["rows"], [dict(zip(fields, row)) for row in expected])
        for row in result["rows"]:
            self.assertIs(type(row["blocked"]), bool)
            for field in fields[1:-1]:
                self.assertIs(type(row[field]), int)
        self.assertIs(evaluate(self.report, 3)["passed"], True)
        strict = evaluate(self.report, 0)
        self.assertEqual([r["label"] for r in strict["rows"] if r["blocked"]],
                         ["getup_bed", "walk"])

    def test_all_small_pairings(self):
        # Enumerate the actual trials that could have been right under each model.
        for n in range(1, 7):
            possible = {}
            outcomes = list(product((0, 1), repeat=n))
            for old, new in product(outcomes, repeat=2):
                lost = sum(a > b for a, b in zip(old, new))
                possible.setdefault((sum(old), sum(new)), set()).add(lost)
            for (a, b), losses in possible.items():
                with self.subTest(n=n, old=a, new=b):
                    result = evaluate(synthetic((n, a, b)))
                    for obj in (result, result["rows"][0]):
                        self.assertEqual((obj["lo"], obj["hi"]), (min(losses), max(losses)))

    def test_overall_loss_blocks_even_if_all_rows_allowed(self):
        result = evaluate(synthetic((1, 1, 0)), 100)
        self.assertFalse(any(row["blocked"] for row in result["rows"]))
        self.assertIs(result["passed"], False)

    def test_tie_and_exact_threshold(self):
        # Both drops round to 2.00 points. The second exceeds the limit by one trial.
        n = 10**18
        for loss, allowed in ((n // 50, True), (n // 50 + 1, False)):
            report = synthetic((n, n, n - loss), (n, 0, loss))
            result = evaluate(report, 2)
            self.assertEqual(result["base"], result["new"])
            self.assertIs(result["rows"][0]["blocked"], not allowed)
            self.assertIs(result["passed"], allowed)
        self.assertIs(evaluate(synthetic((2, 1, 1)), 0)["passed"], True)

    def test_labels_follow_both_matrix_axes(self):
        expected = evaluate(self.report)
        self.report["classes"].reverse()
        for name in ("cadence", "fp32"):
            matrix = self.report[name]["confusion"]
            self.report[name]["confusion"] = [row[::-1] for row in reversed(matrix)]
        expected["rows"].reverse()
        self.assertEqual(evaluate(self.report), expected)

    def test_invalid_limit(self):
        for bad in (-1, 101, True, False, "2", 2.0, None, []):
            with self.subTest(limit=bad), self.assertRaises(ValueError):
                evaluate(self.report, bad)

    def test_invalid_report_labels_or_total(self):
        for bad in (None, [], {}, "report"):
            with self.subTest(report=bad), self.assertRaises(ValueError):
                evaluate(bad)
        for bad in (None, CLASSES[:-1], CLASSES + ["other"], ["walk"] * 7,
                    CLASSES[:-1] + ["other"], CLASSES[:-1] + [[]]):
            with self.subTest(labels=bad), self.assertRaises(ValueError):
                evaluate(dict(self.report, classes=bad))
        for bad in (None, 704, 705.0, True, "705"):
            with self.subTest(total=bad), self.assertRaises(ValueError):
                evaluate(dict(self.report, recordings=bad))

    def test_invalid_matrices(self):
        for name in ("cadence", "fp32"):
            matrix = self.report[name]["confusion"]
            for bad in (None, {}, {"confusion": None}, {"confusion": matrix[:-1]},
                        {"confusion": matrix + [matrix[0]]},
                        {"confusion": matrix[:-1] + [None]},
                        {"confusion": matrix[:-1] + [matrix[-1][:-1]]}):
                with self.subTest(model=name, bad=bad), self.assertRaises(ValueError):
                    evaluate({**self.report, name: bad})
            for bad in (True, 1.0, "1", None, -1):
                report = synthetic((2, 1, 1))
                row = report[name]["confusion"][0]
                row[1] = bad
                if bad == -1:
                    row[0] += 2  # Preserve support and grand total.
                with self.subTest(model=name, cell=bad), self.assertRaises(ValueError):
                    evaluate(report)

    def test_support_mismatch_despite_equal_totals_and_empty_class(self):
        matrix = self.report["fp32"]["confusion"]
        matrix[0][0] -= 1
        matrix[1][0] += 1
        with self.assertRaises(ValueError):
            evaluate(self.report)
        with self.assertRaises(ValueError):
            evaluate(synthetic((0, 0, 0)))

    def test_cli_from_other_directory(self):
        command = [sys.executable, "-B", str(HERE / "regression.py")]
        for args, code in [([], 1), (["--limit", "2"], 1), (["--limit", "3"], 0),
                           (["--limit", "101"], 2), (["--limit", "2.5"], 2),
                           ([str(HERE / "model.json")], 2)]:
            with self.subTest(args=args):
                p = subprocess.run(command + args, cwd=HERE.parent, capture_output=True,
                                   text=True, timeout=10)
                self.assertEqual(p.returncode, code, p.stderr)
                if code == 2:
                    self.assertTrue(p.stderr)
                    self.assertNotIn("Traceback", p.stderr)
                else:
                    self.assertEqual(json.loads(p.stdout), evaluate(self.report, 3 if code == 0 else 2))


if __name__ == "__main__":
    unittest.main()
