"""Independent checks of cross-run alignment, scoring and the JSON command line."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from order_eval import compare


SCRIPT = Path(__file__).resolve().with_name("order_eval.py")


def row(key, action="WAIT", *reasons):
    return dict(id=key, action=action, evidence=list(reasons or ("active",)))


class OrderEvalTest(unittest.TestCase):
    def test_align_by_map_in_gold_order_without_mutating_inputs(self):
        # A three-cycle exposes accidentally using the inverse mapping.
        gold = [row("T08", "INVESTIGATE", "missing", "unexpected"),
                row("T01"), row("T04", "SEND", "ready")]
        original = [gold[2], gold[0], gold[1]]
        variant = [row("T04"), row("T08", "SEND", "ready"),
                   row("T01", "INVESTIGATE", "unexpected", "missing")]
        mapping = {"T04": "T01", "T01": "T08", "T08": "T04"}
        args = (gold, original, variant, mapping)
        before = deepcopy(args)
        result = compare(*args)
        self.assertEqual(args, before)
        self.assertEqual(result, dict(
            total=3, original_exact=3, variant_exact=3, both_exact=3,
            changed_action=0, changed_evidence=0,
            rows=[dict(id=key, alias=alias, original_ok=True, variant_ok=True,
                       action_changed=False, evidence_changed=False)
                  for key, alias in (("T08", "T01"), ("T01", "T04"), ("T04", "T08"))]))

    def test_equal_scores_hide_offsetting_errors(self):
        gold = [row("T01"), row("T02"), row("T03")]
        original = [row("T03"), row("T02", "WAIT", "active", "ready"), row("T01")]
        variant = [row("T99", "MATCH"), row("T98"), row("T97")]
        report = compare(gold, original, variant, {"T99": "T01", "T98": "T02", "T97": "T03"})
        self.assertEqual(report, dict(
            total=3, original_exact=2, variant_exact=2, both_exact=1,
            changed_action=1, changed_evidence=1,
            rows=[
                dict(id="T01", alias="T99", original_ok=True, variant_ok=False,
                     action_changed=True, evidence_changed=False),
                dict(id="T02", alias="T98", original_ok=False, variant_ok=True,
                     action_changed=False, evidence_changed=True),
                dict(id="T03", alias="T97", original_ok=True, variant_ok=True,
                     action_changed=False, evidence_changed=False),
            ]))

    def test_change_is_independent_of_correctness(self):
        gold = [row("T00"), row("T01")]
        original = [row("T00", "MATCH", "matched"), row("T01", "SEND", "ready")]
        variant = [row("T09", "MATCH", "matched"), row("T08", "RECLAIM", "expired")]
        report = compare(gold, original, variant, {"T09": "T00", "T08": "T01"})
        self.assertEqual((report["original_exact"], report["variant_exact"],
                          report["both_exact"]), (0, 0, 0))
        for field in ("action", "evidence"):
            self.assertEqual(report["changed_" + field], 1)
            self.assertEqual([r[field + "_changed"] for r in report["rows"]], [False, True])

    def test_validate_every_batch_and_require_matching_ids(self):
        valid = [row("T01")]
        invalid = (None, {}, [], [None], [row("T01"), row("T01")],
                   [row("T01"), row("T02")], [row("T02")],
                   [dict(row("T01"), extra=0)], [{"id": "T01", "action": "WAIT"}],
                   [row("T01", "wait")], [row("T01", "WAIT", "unknown")],
                   [row("T01", "WAIT", "active", "active")],
                   [dict(row("T01"), evidence=[])], [dict(row("T01"), evidence="active")])
        for index in range(3):
            for batch in invalid:
                args = [valid, valid, valid, {"T01": "T01"}]
                args[index] = batch
                with self.subTest(index=index, batch=batch), self.assertRaises(ValueError):
                    compare(*args)
        with self.assertRaises(ValueError):
            compare([], [], [], {})

    def test_invalid_ids_even_when_batches_and_map_agree(self):
        valid = [row("T01")]
        for key in (1, None, True, "T1", "t01", "T０１", "T01\n", "T001"):
            bad = [row(key)]
            with self.subTest(alias=key), self.assertRaises(ValueError):
                compare(valid, valid, bad, {key: "T01"})
            with self.subTest(reference=key), self.assertRaises(ValueError):
                compare(bad, bad, valid, {"T01": key})

    def test_require_bijection_over_both_id_sets(self):
        gold = [row("T01"), row("T02")]
        variant = [row("T98"), row("T99")]
        for mapping in (None, [], {}, {"T98": "T01"}, {"T98": "T01", "T99": "T01"},
                        {"T98": "T01", "T99": "T03"}, {"T98": "T01", "T97": "T02"},
                        {"T98": "T01", "T99": "T02", "T97": "T01"},
                        {"T01": "T98", "T02": "T99"}, {"T98": [], "T99": "T02"}):
            with self.subTest(mapping=mapping), self.assertRaises(ValueError):
                compare(gold, gold, variant, mapping)

    def run_cli(self, code, *documents):
        with TemporaryDirectory() as folder:
            paths = []
            for i, document in enumerate(documents):
                path = Path(folder) / f"private-{i}.json"
                paths.append(str(path))
                if document is not None:
                    raw = document if isinstance(document, str) else json.dumps(document)
                    path.write_text(raw, encoding="utf-8")
            proc = subprocess.run([sys.executable, "-B", str(SCRIPT), *paths],
                                  text=True, capture_output=True, timeout=10)
            self.assertEqual(proc.returncode, code, proc.stderr)
            self.assertEqual(proc.stderr, "")
            self.assertNotIn(folder, proc.stdout)
            self.assertNotIn("PRIVATE_CANARY", proc.stdout)
            return json.loads(proc.stdout)

    def test_cli_exit_depends_on_both_runs_being_exact(self):
        gold = [row("T01")]
        for left, right, code in (("WAIT", "WAIT", 0), ("SEND", "WAIT", 1),
                                  ("WAIT", "SEND", 1), ("SEND", "SEND", 1)):
            with self.subTest(left=left, right=right):
                result = self.run_cli(code, gold, [row("T01", left)], [row("T99", right)],
                                      {"T99": "T01"})
                self.assertEqual(result["original_exact"], int(left == "WAIT"))
                self.assertEqual(result["variant_exact"], int(right == "WAIT"))
                self.assertEqual(result["changed_action"], int(left != right))

    def test_cli_invalid_input_returns_error_without_echoing_data(self):
        batch = [row("T01")]
        mapping = {"T01": "T01"}
        for args in ((), (batch, batch, batch, None), (batch, batch, batch, "PRIVATE_CANARY"),
                     (batch, batch, batch, {"T01": "T09"}),
                     (batch, batch, batch, r'{"T01":"T01","\u005401":"T01"}'),
                     (batch, batch, '[{"id":"T01","id":"T01","action":"WAIT",'
                                    '"evidence":["active"]}]', mapping),
                     (batch, [row("T01", "PRIVATE_CANARY")], batch, mapping)):
            with self.subTest(args=args):
                self.assertEqual(set(self.run_cli(2, *args)), {"error"})


if __name__ == "__main__":
    unittest.main()
