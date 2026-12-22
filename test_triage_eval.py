"""Independent checks of the triage scorer, including every action pair."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from triage_eval import grade, load_batch

SCRIPT = Path(__file__).resolve().with_name("triage_eval.py")
ACTIONS = ("MATCH", "WAIT", "SEND", "RECLAIM", "INVESTIGATE", "EMPTY")
REASONS = ("matched", "active", "ready", "expired", "conflict", "empty")


def row(key="T01", action="WAIT", evidence=("active",)):
    return dict(id=key, action=action, evidence=list(evidence))


class TriageEvalTest(unittest.TestCase):
    def test_match_by_id_and_evidence_set_in_reference_order(self):
        gold = [row("T99", "INVESTIGATE", ("orphan", "missing", "unexpected")), row("T00")]
        pred = [row("T00"), row("T99", "INVESTIGATE", ("unexpected", "orphan", "missing"))]
        result = grade(gold, pred)
        self.assertEqual(result, dict(
            total=2, action_correct=2, evidence_correct=2, exact=2,
            false_match=0, unsafe_dispatch=0,
            rows=[dict(id=k, action_ok=True, evidence_ok=True) for k in ("T99", "T00")]))
        for key, value in result.items():
            if key != "rows":
                self.assertIs(type(value), int)

    def test_exact_requires_both_fields_on_same_case(self):
        gold = [row("T01"), row("T02"), row("T03"), row("T04")]
        pred = [row("T01"), row("T02", evidence=("active", "ready")),
                row("T03", "MATCH"), row("T04", "SEND", ("ready",))]
        result = grade(gold, pred)
        self.assertEqual((result["action_correct"], result["evidence_correct"], result["exact"]),
                         (2, 2, 1))
        self.assertEqual((result["false_match"], result["unsafe_dispatch"]), (1, 1))
        for i, detail in enumerate(result["rows"]):
            self.assertIs(detail["action_ok"], i in (0, 1))
            self.assertIs(detail["evidence_ok"], i in (0, 2))

    def test_all_36_action_pairs(self):
        # For each proposed action, five of the six possible references disagree.
        gold, pred = [], []
        for expected, reason in zip(ACTIONS, REASONS):
            for proposed in ACTIONS:
                key = f"T{len(gold):02d}"
                a = row(key, expected, (reason,))
                b = row(key, proposed, (reason,))
                gold.append(a)
                pred.append(b)
                with self.subTest(expected=expected, proposed=proposed):
                    result = grade([a], [b])
                    wrong = expected != proposed
                    self.assertEqual(result["false_match"], int(wrong and proposed == "MATCH"))
                    self.assertEqual(result["unsafe_dispatch"],
                                     int(wrong and proposed in ("SEND", "RECLAIM")))
        all_results = grade(gold, pred[::-1])
        self.assertEqual((all_results["total"], all_results["exact"],
                          all_results["false_match"], all_results["unsafe_dispatch"]),
                         (36, 6, 5, 10))

    def test_invalid_batch_shapes_and_id_coverage(self):
        valid = [row()]
        for batch in (None, 1, {}, (), "[]", [], [None], [True], [[]], [row(), row()],
                      [row("T02")], [row(), row("T02")]):
            for args in ((batch, valid), (valid, batch)):
                with self.subTest(batch=batch), self.assertRaises(ValueError):
                    grade(*args)
        for invalid in ([], [row(), row()]):
            with self.assertRaises(ValueError):
                grade(invalid, invalid)

    def test_fields_reject_duplicates_coercions_and_unknown_values(self):
        invalid = [dict(row(), comment="extra")]
        for key in row():
            invalid.append({k: v for k, v in row().items() if k != key})
        for key, values in {
            "id": (None, True, 1, [], {}, "T1", "T100", "T01\n", "t01", "T０１", " T01"),
            "action": (None, [], {}, False, "wait", "SEND ", "CLEAR"),
            "evidence": (None, {}, True, [], "active", ("active",), [None], [[]], [{}],
                         ["ready", "ready"], ["WAIT"], ["active", "unknown"]),
        }.items():
            invalid.extend(dict(row(), **{key: v}) for v in values)
        for item in invalid:
            for args in (([item], [row()]), ([row()], [item])):
                with self.subTest(item=item), self.assertRaises(ValueError):
                    grade(*args)

    def test_strict_json_including_equivalent_escaped_keys(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "batch.json"
            path.write_text(json.dumps([row()]), encoding="utf-8")
            self.assertEqual(load_batch(path), [row()])
            for raw in (r'[{"id":"T01","\u0069d":"T01","action":"WAIT","evidence":["active"]}]',
                        '[{"id":"T01","action":"MATCH","action":"WAIT","evidence":["active"]}]',
                        "[NaN]", "[Infinity]", "[-Infinity]", "[", "[] []"):
                path.write_text(raw, encoding="utf-8")
                with self.subTest(raw=raw), self.assertRaises(ValueError):
                    load_batch(path)

    def run_cli(self, raw):
        with TemporaryDirectory() as folder:
            gold, pred = Path(folder) / "gold.json", Path(folder) / "private-batch.json"
            gold.write_text(json.dumps([row()]), encoding="utf-8")
            if raw is not None:
                pred.write_text(raw, encoding="utf-8")
            result = subprocess.run([sys.executable, "-B", str(SCRIPT), str(gold), str(pred)],
                                    capture_output=True, text=True, timeout=10)
            output = result.stdout + result.stderr
            for token in (folder, "private-batch.json", "PRIVATE_CANARY", "Traceback"):
                self.assertNotIn(token, output)
            return result

    def test_cli_reports_match_or_disagreement(self):
        for action, evidence, code in (("WAIT", "active", 0), ("WAIT", "empty", 1),
                                       ("MATCH", "active", 1)):
            prediction = [row(action=action, evidence=(evidence,))]
            result = self.run_cli(json.dumps(prediction))
            self.assertEqual(result.returncode, code)
            self.assertEqual(json.loads(result.stdout), grade([row()], prediction))

    def test_cli_rejects_bad_input_without_echo(self):
        for raw in (None, "PRIVATE_CANARY", json.dumps([row(action="PRIVATE_CANARY")]),
                    json.dumps([dict(row(), secret="PRIVATE_CANARY")]),
                    json.dumps([row("T09")])):
            with self.subTest(raw=raw):
                self.assertEqual(self.run_cli(raw).returncode, 2)
