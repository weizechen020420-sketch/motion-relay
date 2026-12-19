"""Check the published neural experiment offline, with no training dependency."""
import json
import unittest

import cadence
import neural
import train


class NeuralReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(neural.REPORT.read_text())
        cls.reference = json.loads(cadence.REPORT.read_text())

    def test_fixed_design_and_reference(self):
        self.assertEqual(self.report["design"], neural.design())
        self.assertEqual(self.report["design"]["widths"],
                         [len(train.NAMES) + len(cadence.LAGS), 16, len(train.CLASSES)])
        for k in ("source", "classes", "recordings", "participants"):
            self.assertEqual(self.report[k], self.reference[k])
        self.assertEqual(self.report["cadence"], self.reference["augmented"])

    def test_budget_counts_scaling_overhead(self):
        budget = neural.budget()
        self.assertEqual(self.report["budget"], budget)
        self.assertEqual(budget["weights"], 67 * 16 + 16 * 7)
        self.assertEqual(budget["biases"], 16 + 7)
        self.assertEqual(budget["standardization_values"], 67 * 2)
        self.assertEqual(budget["quantization_scales"], 16 + 7)
        self.assertEqual(budget["fp32_bytes"], (1184 + 23 + 134) * 4)
        self.assertEqual(budget["int8_bytes"], 1184 + (23 + 134 + 23) * 4)

    def test_flip_categories_even_if_accuracy_stays_constant(self):
        pairs = [(0, "a", 0, 0), (1, "b", 0, 1), (2, "b", 2, 1),
                 (3, "a", 1, 2), (4, "b", 1, 1)]
        self.assertEqual(neural.flip_counts(pairs),
                         dict(count=3, corrected=1, regressed=1, different_error=1))

    def test_aggregate_metrics_from_confusions(self):
        expected_counts = list(map(sum, self.reference["augmented"]["confusion"]))
        for name in ("fp32", "int8"):
            scores = self.report[name]
            matrix = scores["confusion"]
            self.assertEqual(list(map(sum, matrix)), expected_counts)
            self.assertTrue(all(len(row) == 7 and all(type(n) is int and n >= 0 for n in row)
                                for row in matrix))
            correct = sum(row[k] for k, row in enumerate(matrix))
            self.assertEqual(scores["accuracy"], round(correct / self.report["recordings"], 6))
            predicted = list(map(sum, zip(*matrix)))
            f1 = [2 * matrix[k][k] / (expected_counts[k] + predicted[k]) for k in range(7)]
            self.assertEqual(scores["macro_f1"], round(sum(f1) / 7, 6))
            self.assertTrue(0 <= scores["subject_accuracy"] <= 1)
            self.assertEqual(scores["pair_errors"], matrix[0][6] + matrix[6][0])
            self.assertEqual(scores["pair_correct"], matrix[0][0] + matrix[6][6])

    def test_paired_totals(self):
        flips = self.report["flips"]
        self.assertEqual(flips["count"], flips["corrected"] + flips["regressed"]
                         + flips["different_error"])
        before, after = self.report["fp32"], self.report["int8"]
        self.assertLessEqual(flips["count"], self.report["recordings"])
        def hits(scores):
            return sum(row[k] for k, row in enumerate(scores["confusion"]))
        self.assertEqual(hits(after) - hits(before), flips["corrected"] - flips["regressed"])
        if flips["count"] == 0:
            self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
