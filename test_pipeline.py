"""Exercise the join offline with synthetic inputs and public aggregate counts."""
from contextlib import redirect_stderr
from io import StringIO
import json
import unittest
from unittest.mock import patch

import pipeline
import relay
import train


GOOD = ("walk", "correct_on_time")
BAD = ("walk", "wrong_on_time")
REVIEW = ("review", "review_on_time")


class PipelineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(pipeline.ARTIFACT.read_bytes())
        cls.cases = {item["id"]: item for item in cls.report["cases"]}

    def test_margin_boundary_and_abstention(self):
        walk = train.CLASSES.index("walk")
        self.assertEqual(pipeline.decision(walk, walk, 0.15), GOOD)
        self.assertEqual(pipeline.decision(0, walk, 0.15), BAD)
        self.assertEqual(pipeline.decision(0, walk, 0.14999), REVIEW)
        self.assertEqual(pipeline.decision(walk, walk, 0.0), REVIEW)

    def test_excluded_participant_and_reproducible_mix(self):
        data = [(k, person, (k, person)) for person in ("a", "b", "c") for k in range(7)]

        def fit(rows, limit):
            self.assertEqual(limit, 1)
            return {person for _, person, _ in rows}

        def predict(seen, features):
            k, person = features
            self.assertEqual(seen, {"a", "b", "c"} - {person})
            return k, 1

        expected = [(train.CLASSES[y], "correct_on_time") for y, _, _ in data]
        with patch.object(train, "fit", fit), patch.object(train, "predict", predict):
            first = pipeline.held_out(data)
            self.assertEqual(first, pipeline.held_out(data))
            self.assertCountEqual(first, expected)
            self.assertNotEqual(first, expected)

    def test_only_labels_enter_wire_and_final_batch_is_unpadded(self):
        with patch.object(relay, "simulate", wraps=relay.simulate) as simulate:
            totals = pipeline.replay([GOOD, BAD, REVIEW] * 24 + [BAD], "clean", "fifo")
        self.assertEqual([c.args[0] for c in simulate.call_args_list],
                         [["walk", "walk", "review"] * 24, ["walk"]])
        self.assertEqual([c.kwargs["session"] for c in simulate.call_args_list],
                         ["batch_0", "batch_1"])
        self.assertEqual(totals, dict(correct_on_time=24, wrong_on_time=25,
                                      review_on_time=24, late=0, missing=0, duplicates=0))

    def test_join_uses_sequence_instead_of_delivery_order(self):
        original = relay.simulate

        def reverse(*args, **kwargs):
            run = original(*args, **kwargs)
            run["events"].reverse()
            return run

        with patch.object(relay, "simulate", reverse):
            totals = pipeline.replay([GOOD] * 12 + [BAD], "outage", "fifo")
        self.assertEqual(totals, dict(correct_on_time=12, wrong_on_time=0,
                                      review_on_time=0, late=1, missing=0, duplicates=0))

    def test_aggregate_matches_selective_evaluation(self):
        metrics = json.loads((train.HERE / "metrics.json").read_bytes())
        run = self.cases["clean"]["fifo"]
        accepted = run["correct_on_time"] + run["wrong_on_time"]
        self.assertEqual(self.report["source_sha256"], metrics["source"]["sha256"])
        self.assertEqual(self.report["participants"], metrics["participants"])
        self.assertEqual(self.report["total"], metrics["recordings"])
        self.assertEqual(self.report["threshold"], metrics["selective"]["threshold"])
        self.assertEqual(accepted, metrics["selective"]["accepted"])
        self.assertEqual(round(run["correct_on_time"] / accepted, 6),
                         metrics["selective"]["accuracy"])
        self.assertEqual(run["review_on_time"], self.report["review_total"])

    def test_status_partition_and_aggregate_only(self):
        self.assertEqual(set(self.cases), set(relay.LINKS))
        outcomes = {"correct_on_time", "wrong_on_time", "review_on_time", "late", "missing"}
        for case in self.cases.values():
            self.assertEqual(set(case), {"id", "title", "fifo", "priority"})
            for policy in ("fifo", "priority"):
                run = case[policy]
                self.assertEqual(set(run), outcomes | {"duplicates"})
                self.assertTrue(all(type(x) is int and x >= 0 for x in run.values()))
                self.assertEqual(sum(run[k] for k in outcomes), self.report["total"])
                self.assertLessEqual(run["review_on_time"], self.report["review_total"])

    def test_retries_account_for_short_batch_without_inflating_counts(self):
        report = self.report
        self.assertEqual((report["batches"], report["batch_size"], report["last_batch"]),
                         (10, 72, 57))
        for policy in ("fifo", "priority"):
            self.assertEqual(self.cases["ack"][policy],
                             dict(self.cases["clean"][policy], duplicates=9 * 6 + 4))

    def test_measured_priority_tradeoffs_for_this_permutation(self):
        def delta(scenario, key):
            case = self.cases[scenario]
            return case["priority"][key] - case["fifo"][key]
        self.assertEqual(delta("outage", "review_on_time"), 36)
        self.assertEqual(delta("outage", "correct_on_time"), -11)
        self.assertEqual(delta("limited", "missing"), 11)

    def test_check_fails_on_drift(self):
        error = StringIO()
        with patch.object(pipeline, "build", return_value={}), redirect_stderr(error):
            with self.assertRaises(SystemExit) as failure:
                pipeline.main(["--zip", "unused", "--check"])
        self.assertNotEqual(failure.exception.code, 0)
        self.assertIn("differs", error.getvalue())


if __name__ == "__main__":
    unittest.main()
