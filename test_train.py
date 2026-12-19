"""Offline tests. Every sensor sequence and grouping key here is synthetic."""
import json
import tempfile
import unittest
from pathlib import Path

import train


def synthetic():
    return [(k, person, [float(k + offset)] + [0.0] * 59)
            for person, offset in (("a", 0), ("b", 0.1))
            for k in range(7) for _ in range(5)]


class SourceTests(unittest.TestCase):
    def test_group_repeated_sessions(self):
        stem = "HMP_Dataset/Walk/Accelerometer-0000-00-00-00-00-00-walk-f000"
        for suffix in ("", "_1", "_2", "_12"):
            self.assertEqual(train.identity(stem + suffix + ".txt"), ("walk", "f000"))
        self.assertIsNone(train.identity(stem.replace("/Walk/", "/Walk_MODEL/") + ".txt"))
        self.assertIsNone(train.identity("HMP_Dataset/Walk/MANUAL.txt"))
        with self.assertRaises(ValueError):
            train.identity(stem.replace("/Walk/", "/Sitdown_chair/") + ".txt")

    def test_discard_ambiguous_groups_even_after_more_duplicates(self):
        rows = [(0, "a", [[1, 1, 1]])] * 2
        rows.extend((k, p, [[2, 2, 2]]) for k, p in [(0, "b"), (1, "b"), (0, "b")])
        rows.extend((2, p, [[3, 3, 3]]) for p in ["a", "b"])
        kept, audit = train.clean(rows)
        self.assertEqual(kept, [rows[0]])
        self.assertEqual(audit, dict(duplicates_removed=1, ambiguous_removed=5))

    def test_reject_another_archive_before_parsing(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.zip"
            path.write_bytes(b"unexpected")
            with self.assertRaisesRegex(ValueError, "UCI"):
                train.raw_trials(path)


class EvaluationTests(unittest.TestCase):
    def test_folds_and_training_statistics(self):
        data = synthetic()
        tested = []
        for training, held in train.folds(data):
            self.assertTrue({p for _, p, _ in held}.isdisjoint(p for _, p, _ in training))
            self.assertEqual(len({p for _, p, _ in held}), 1)
            tested.extend(held)
            model = train.fit(training)
            self.assertEqual(model["mean"][0], 3.1 if held[0][1] == "a" else 3.0)
            self.assertEqual(model["scale"], [2.0] + [1.0] * 59)
            for y, _, x in held:
                self.assertEqual(train.predict(model, x)[0], y)
        self.assertCountEqual(tested, data)
        with self.assertRaises(ValueError):
            list(train.folds(data[:1]))

    def test_small_classes_and_invalid_inputs(self):
        with self.assertRaises(ValueError):
            train.prototypes([[1.0]] * 4, 1)
        self.assertEqual(train.prototypes([[1.0]] * 5, 3), [[1.0]])
        model = train.fit(synthetic())
        for x in ([1], [float("nan")] * 60, [float("inf")] * 60):
            with self.assertRaises(ValueError):
                train.predict(model, x)

    def test_distinct_runner_up_class_and_ties(self):
        model = dict(mean=[0], scale=[1], centers=[[[1], [1.5]], [[2]]])
        self.assertEqual(train.predict(model, [0]), (0, 0.75))
        self.assertEqual(train.predict(model, [1.75]), (0, 0))
        model["centers"] = [[[0]], [[0]]]
        self.assertEqual(train.predict(model, [0]), (0, 0))

    def test_person_weighting_and_inclusive_threshold(self):
        results = [(0, "a", 0, 0.15)] * 3 + [(1, "b", 0, 0.10)]
        scores = train.summary(results)
        self.assertEqual(scores["accuracy"], 0.75)
        self.assertEqual(scores["subject_accuracy"], 0.5)
        self.assertEqual(scores["confusion"][1][0], 1)
        self.assertAlmostEqual(scores["macro_f1"], 6 / 49, places=6)
        self.assertEqual(train.selective(results, 0.15),
                         dict(threshold=0.15, accepted=3, coverage=0.75, accuracy=1.0))
        self.assertIsNone(train.selective(results, 1)["accuracy"])

    def test_majority_uses_each_training_fold(self):
        data = synthetic() + [(0, "a", [0] * 60), (1, "b", [1] + [0] * 59)]
        report = train.evaluate(data)
        confusion = report["baseline"]["confusion"]
        self.assertEqual(confusion[0][:2], [5, 6])
        self.assertEqual(confusion[1][:2], [6, 5])
        self.assertEqual(report["model"]["macro_f1"], 1.0)

    def test_bundled_artifacts_agree(self):
        model = json.loads((train.HERE / "model.json").read_text())
        report = json.loads((train.HERE / "metrics.json").read_text())
        self.assertEqual(model["classes"], train.CLASSES)
        self.assertEqual(report["classes"], train.CLASSES)
        self.assertEqual(report["source"]["sha256"], train.ARCHIVE)
        self.assertEqual(model["threshold"], report["selective"]["threshold"])
        self.assertIn(report["selective"], report["margins"])
        self.assertEqual(len(model["centers"]), len(train.CLASSES))
        for k, group in enumerate(model["centers"]):
            self.assertEqual(len(group), 1)
            self.assertEqual(len(group[0]), len(train.NAMES))
            x = [m + z * s for m, z, s in zip(model["mean"], group[0], model["scale"])]
            self.assertEqual(train.predict(model, x), (k, 1.0))
        for key in ("model", "baseline", "multi"):
            matrix = report[key]["confusion"]
            n = sum(map(sum, matrix))
            self.assertEqual(n, report["recordings"])
            self.assertEqual(round(sum(r[k] for k, r in enumerate(matrix)) / n, 6),
                             report[key]["accuracy"])


if __name__ == "__main__":
    unittest.main()
