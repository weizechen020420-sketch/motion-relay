"""Check cadence math, paired accounting and agreement with the deployed design."""
import json
import unittest

import cadence
import train


class CadenceTests(unittest.TestCase):
    def test_constant_magnitude_and_short_input(self):
        self.assertEqual(cadence.rhythm([[10, 20, 30], [30, 20, 10]] * 32), [0.0] * 7)
        with self.assertRaises(ValueError):
            cadence.rhythm([[1, 2, 3]] * 32)

    def test_eight_sample_period_and_full_energy_normalization(self):
        # Four low samples then four high samples, repeated eight times.
        rows = ([[32, 32, 32]] * 4 + [[48, 48, 48]] * 4) * 8
        self.assertEqual(cadence.LAGS, tuple(range(8, 33, 4)))
        for k, score in zip(cadence.LAGS, cadence.rhythm(rows)):
            sign = 1 if k % 8 == 0 else -1
            self.assertAlmostEqual(score, sign * (64 - k) / 64)

    def test_paired_accounting(self):
        rows = [(1, "a", 1, 1), (1, "a", 2, 1), (2, "b", 2, 3),
                (3, "c", 2, 1), (3, "c", 2, 2)]
        self.assertEqual(cadence.changes(rows),
                         dict(both_correct=1, corrected=1, regressed=1, same_error=1,
                              different_error=1, people_better=1, people_worse=1, people_tied=1))

    def test_extra_block_alone_separates_synthetic_classes(self):
        data = [(y, p, [0.0] * 60, [y / 8] + [0.0] * 6)
                for y in range(7) for p in ("p", "q") for _ in range(5)]
        report = cadence.compare(data)
        self.assertEqual(report["baseline"]["accuracy"], round(1 / 7, 6))
        self.assertEqual(report["augmented"]["accuracy"], 1.0)
        self.assertEqual(report["changes"]["corrected"], 60)
        self.assertIsNone(report["augmented"]["largest_error"])
        training = data[:]
        base = train.fit([(y, p, x) for y, p, x, _ in training])
        candidate = cadence.augment(base, training)
        self.assertEqual(len(base["mean"]), 60)
        self.assertEqual(candidate["mean"][60:], [0.375] + [0.0] * 6)
        self.assertEqual(candidate["scale"][60:], [0.25] + [1.0] * 6)

    def test_agreement_with_original_and_count_conservation(self):
        report = json.loads(cadence.REPORT.read_text())
        reference = json.loads((train.HERE / "metrics.json").read_text())
        for key in ("source", "recordings", "participants", "classes"):
            self.assertEqual(report[key], reference[key])
        for key, value in reference["model"].items():
            self.assertEqual(report["baseline"][key], value)
        for key, selection in (("changes", range(7)), ("stairs_and_walk", (0, 6))):
            changes = report[key]
            a, b = (report[k]["confusion"] for k in ("baseline", "augmented"))
            n = sum(sum(a[y]) for y in selection)
            self.assertEqual(sum(v for k, v in changes.items() if not k.startswith("people_")), n)
            self.assertEqual(sum(a[y][y] for y in selection),
                             changes["both_correct"] + changes["regressed"])
            self.assertEqual(sum(b[y][y] for y in selection),
                             changes["both_correct"] + changes["corrected"])


if __name__ == "__main__":
    unittest.main()
