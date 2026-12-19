"""Offline geometry and accounting checks using synthetic codes and aggregates."""
import json
import unittest

import features
import rotation
import train


class RotationTests(unittest.TestCase):
    def test_proper_signed_permutations(self):
        self.assertEqual(set(rotation.ROTATIONS),
                         {"identity", "x90", "x180", "y90", "y180", "z90", "z180"})
        for mapping in rotation.ROTATIONS.values():
            axes = list(map(abs, mapping))
            self.assertEqual(sorted(axes), [1, 2, 3])
            inversions = sum(a > b for i, a in enumerate(axes) for b in axes[i+1:])
            negatives = sum(n < 0 for n in mapping)
            self.assertEqual((-1) ** (inversions + negatives), 1)

    def test_positive_quarter_turns_and_range_limits(self):
        rows = [[0, 1, 63]]
        self.assertEqual(rotation.rotate(rows, "x90"), [[0, 0, 1]])
        self.assertEqual(rotation.rotate(rows, "y90"), [[63, 1, 63]])
        self.assertEqual(rotation.rotate(rows, "z90"), [[62, 0, 63]])
        codes = [[i, (i * 9) % 64, 63 - i] for i in range(64)]
        self.assertEqual(rotation.rotate(codes, "identity"), codes)
        for axis in "xyz":
            half = rotation.rotate(codes, axis + "180")
            quarter = rotation.rotate(codes, axis + "90")
            self.assertEqual(rotation.rotate(quarter, axis + "90"), half)
            self.assertEqual(rotation.rotate(half, axis + "180"), codes)

    def test_norm_matches_features_and_is_bitwise_stable(self):
        rows = [[i % 64, (3 * i) % 64, (i * 5) % 64] for i in range(131)]
        expected = [v for name, v in zip(features.NAMES, features.extract(rows)) if "_norm_" in name]
        vector = rotation.norm_features(rows)
        self.assertEqual(len(vector), 15)
        for a, b in zip(expected, vector):
            self.assertAlmostEqual(a, b, places=12)
        for key in rotation.ROTATIONS:
            self.assertEqual(rotation.norm_features(rotation.rotate(rows, key)), vector)

    def test_synthetic_held_out_people(self):
        trials = [(label, person, [[33 + label * 4, 32, 32]] * 64)
                  for person in ("a", "b") for label in range(7) for _ in range(5)]
        scores = rotation.compare(trials)
        self.assertEqual(scores["identity"]["full"]["correct"], 70)
        self.assertLess(scores["y180"]["full"]["correct"], 70)
        for models in scores.values():
            self.assertEqual(models["norm"]["correct"], 70)
            self.assertEqual(models["norm"]["flips"], 0)

    def test_published_identity_and_flip_counts(self):
        report = json.loads(rotation.REPORT.read_text())
        reference = json.loads((train.HERE / "metrics.json").read_text())
        for name in ("source", "recordings", "participants", "classes"):
            self.assertEqual(report[name], reference[name])
        scenarios = report["scenarios"]
        original = scenarios["identity"]
        for key, value in reference["model"].items():
            self.assertEqual(original["full"][key], value)
        self.assertEqual(set(scenarios), set(rotation.ROTATIONS))
        self.assertEqual(original["norm"]["flips"], 0)
        for models in scenarios.values():
            self.assertEqual(models["norm"], original["norm"])
            for name, stats in models.items():
                self.assertEqual(stats["flips"], stats["corrected"] + stats["regressed"]
                                 + stats["different_error"])
                self.assertEqual(stats["correct"], original[name]["correct"] +
                                 stats["corrected"] - stats["regressed"])
                matrix = stats["confusion"]
                self.assertEqual(sum(map(sum, matrix)), report["recordings"])
                self.assertEqual(sum(row[i] for i, row in enumerate(matrix)), stats["correct"])
                self.assertEqual(round(stats["correct"] / report["recordings"], 6),
                                 stats["accuracy"])


if __name__ == "__main__":
    unittest.main()
