"""Synthetic input parity and rejection tests for the C99 inference path."""
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

import export_c
from features import extract
from train import predict

HERE = Path(__file__).resolve().parent
MODEL = json.loads((HERE / "model.json").read_text(encoding="utf-8"))


class ExportTests(unittest.TestCase):
    def test_invalid_model(self):
        for key, value in (
            ("classes", ['bad"'] + MODEL["classes"][1:]),
            ("classes", ["walk"] * 7),
            ("mean", [0] * 59),
            ("scale", [0] * 60),
            ("scale", [1e-200] * 60),
            ("centers", [[[0] * 60] * 4] * 7),
            ("centers", [[[float("nan")] * 60]] * 7),
            ("threshold", True),
            ("threshold", 1.1),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                export_c.header({**MODEL, key: value})


@unittest.skipUnless(shutil.which("cc"), "requires a C99 compiler named cc")
class EdgeTests(unittest.TestCase):
    @classmethod
    def build(cls, model):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        path = Path(tmp.name)
        source = path / "model.json"
        source.write_text(json.dumps(model), encoding="ascii")
        subprocess.run([sys.executable, "-B", HERE / "export_c.py", "--model", source,
                        "--out", path / "model.h"], check=True, timeout=15)
        binary = path / "edge"
        subprocess.run(["cc", "-std=c99", "-O2", "-ffp-contract=off", "-Wall", "-Wextra",
                        "-Werror", "-pedantic", "-I", path, HERE / "edge.c", "-lm",
                        "-o", binary], check=True, timeout=30)
        return binary

    @classmethod
    def setUpClass(cls):
        cls.binary = cls.build(MODEL)

    def compare(self, rows, model=MODEL, binary=None):
        data = "\r\n".join(" \t%d  %d %d" % row for row in rows).encode("ascii")
        result = subprocess.run([binary or self.binary], input=data, capture_output=True,
                                check=True, timeout=10)
        actual = json.loads(result.stdout)
        winner, margin = predict(model, extract(rows))
        review = margin < model["threshold"]
        self.assertEqual(actual["samples"], len(rows))
        self.assertEqual(actual["winner"], winner)
        self.assertEqual(actual["candidate"], model["classes"][winner])
        self.assertAlmostEqual(actual["margin"], margin, delta=1e-10)
        self.assertIs(actual["review"], review)
        self.assertEqual(actual["label"], "review" if review else model["classes"][winner])
        return actual

    def test_parity(self):
        rng = random.Random(12)
        for n in (64, 65, 66, 67, 325, 16384):
            with self.subTest(n=n):
                self.compare([(rng.randrange(64), rng.randrange(64), rng.randrange(64))
                              for _ in range(n)])
        self.compare([(0, 63, 31)] * 85)

    def test_multiple_prototypes_and_tie(self):
        rows = [(4, 52, 25)] * 64
        zero = [0.0] * 60
        one = [1.0] * 60
        model = {**MODEL, "mean": extract(rows), "scale": one,
                 "centers": [[one, zero, zero]] + [[one]] * 6}
        self.assertEqual(self.compare(rows, model, self.build(model))["margin"], 1)
        model["centers"][1] = [zero, one]
        actual = self.compare(rows, model, self.build(model))
        self.assertTrue(actual["review"])
        self.assertEqual(actual["winner"], 0)

    def test_bad_input(self):
        line = b"1 2 3\n"
        for data in (b"", line * 63, line * 16385, line * 64 + b"\n",
                     line * 64 + b"1 2 3 4", line * 64 + b"1 2 64", line * 64 + b"-1 2 3",
                     line * 64 + b"1 2", line * 64 + b"1 2 3\x00", line * 64 + b"1 2 3\r",
                     line * 64 + b"1 2 3.0", line * 64 + b" " * 96 + line):
            with self.subTest(length=len(data), tail=data[-10:]):
                result = subprocess.run([self.binary], input=data, capture_output=True, timeout=10)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")
                self.assertTrue(result.stderr)


if __name__ == "__main__":
    unittest.main()
