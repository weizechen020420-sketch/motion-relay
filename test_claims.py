"""Use the published aggregates and handwritten challenge inputs. No model calls."""
import itertools
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

import claims


class ClaimTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = claims.load_facts()
        cls.report = json.loads(claims.ARTIFACT.read_bytes())
        cls.overall = dict(source="metrics.json", metric="accuracy", value=499,
                           denominator=705, scope="held_out_all")

    def test_snapshot_and_handwritten_expectations(self):
        self.assertEqual(self.report["fixture_origin"], "handwritten")
        self.assertEqual(claims.encode(claims.build(self.facts)), claims.ARTIFACT.read_bytes())
        cases = self.report["cases"]
        self.assertEqual(len({c["id"] for c in cases}), 20)
        self.assertEqual(sum(c["ok"] for c in cases), 10)
        allowed = set()
        for case in cases:
            with self.subTest(name=case["id"]):
                result = claims.from_bytes(claims.encode(case["input"]), self.facts)
                self.assertEqual(result, {k: case[k] for k in ("ok", "reason", "en", "zh")})
                if result["ok"]:
                    item = case["input"]
                    allowed.add((item["source"], item["metric"], item["scope"]))
        self.assertEqual(allowed, set(self.facts))

    def test_semantic_binding_of_all_enum_combinations(self):
        props = self.report["schema"]["properties"]
        enums = [props[k]["enum"] for k in ("source", "metric", "scope")]
        for key in itertools.product(*enums):
            source, metric, scope = key
            item = dict(self.overall, source=source, metric=metric, scope=scope)
            if key not in self.facts:
                self.assertFalse(claims.validate(item, self.facts)["ok"], key)
                continue
            fact = self.facts[key]
            item.update(value=fact.value, denominator=fact.denominator)
            self.assertTrue(claims.validate(item, self.facts)["ok"])
            for delta in (dict(value=fact.value - 1), dict(denominator=fact.denominator + 1),
                          dict(value=2 * fact.value, denominator=2 * fact.denominator)):
                self.assertFalse(claims.validate(dict(item, **delta), self.facts)["ok"], key)

    def test_meaning_and_denominators_in_both_languages(self):
        cases = {c["id"]: c for c in self.report["cases"]}
        for key, ratio in (("overall", "499/705 (70.78%)"), ("agreement", "705/705 (100.00%)"),
                           ("accepted", "339/405 (83.70%)"), ("coverage", "405/705 (57.45%)"),
                           ("review_priority", "225/300 (75.00%)"), ("local_retries", "6/78 (7.69%)")):
            for language in ("en", "zh"):
                self.assertIn(ratio, cases[key][language])
        self.assertNotIn("accuracy", cases["agreement"]["en"])
        self.assertNotIn("准确率", cases["agreement"]["zh"])
        self.assertIn("simulated", cases["review_priority"]["en"])
        self.assertIn("模拟", cases["review_priority"]["zh"])

    def test_input_cannot_select_a_file_or_inject_output_text(self):
        marker = "UNTRUSTED_TEXT"
        with patch.object(Path, "read_bytes", side_effect=AssertionError("Unexpected file read")):
            for field in (*claims.FIELDS, "comment"):
                item = dict(self.overall, **{field: "../" + marker})
                result = claims.validate(item, self.facts)
                self.assertFalse(result["ok"])
                self.assertNotIn(marker, json.dumps(result))
        for field in claims.FIELDS:
            incomplete = self.overall.copy()
            del incomplete[field]
            self.assertEqual(claims.validate(incomplete, self.facts)["reason"], "invalid_fields")

    def test_json_and_count_guards(self):
        valid = claims.encode(self.overall)
        self.assertTrue(claims.from_bytes(valid.ljust(4096), self.facts)["ok"])
        self.assertEqual(claims.from_bytes(valid.ljust(4097), self.facts)["reason"], "too_large")
        for invalid in (b"", b"\xff", valid + valid, b'{"value": 0,' + valid[1:],
                        b"NaN", b"Infinity", b"499.0"):
            self.assertEqual(claims.from_bytes(invalid, self.facts)["reason"], "invalid_json")
        # Some runtimes can parse this valid but deeply nested array. Others
        # hit the decoder recursion limit. Neither may treat it as an object.
        deep = claims.from_bytes(b"[" * 1600 + b"]" * 1600, self.facts)
        self.assertFalse(deep["ok"])
        self.assertIn(deep["reason"], {"invalid_json", "invalid_fields"})
        for invalid in ([], None, False, dict(self.overall, denominator=0),
                        dict(self.overall, value=-1), dict(self.overall, denominator=2**31),
                        dict(self.overall, value=True), dict(self.overall, scope={}),
                        dict(self.overall, value=706), dict(self.overall, source=["metrics.json"])):
            self.assertFalse(claims.validate(invalid, self.facts)["ok"])

    def test_inconsistent_evidence_fails_before_reporting(self):
        changes = [
            ("metrics.json", lambda d: d["model"]["confusion"][0].__setitem__(0, 0)),
            ("parity.json", lambda d: d.update(archive_sha256="different")),
            ("pipeline.json", lambda d: d.update(synthetic_link=False)),
            ("pipeline.json", lambda d: d.update(deadline_s=60)),
            ("receipt.json", lambda d: d.update(requests=72)),
            ("cadence.json", lambda d: d["augmented"].update(accuracy=1)),
        ]
        for filename, edit in changes:
            with self.subTest(filename=filename):
                docs = {name: json.loads((claims.HERE / name).read_bytes()) for name in claims.SOURCES}
                edit(docs[filename])
                with self.assertRaises(ValueError):
                    claims.evidence(*docs.values())

    def test_cli_accepts_one_claim_and_fails_closed(self):
        for payload, code, reason in ((claims.encode(self.overall), 0, "accepted"),
                                      (claims.encode(dict(self.overall, value=500)), 1, "value_mismatch"),
                                      (b"{}{}", 1, "invalid_json")):
            run = subprocess.run([sys.executable, "-B", str(claims.HERE / "claims.py"), "--stdin"],
                                 input=payload, capture_output=True, timeout=10)
            self.assertEqual(run.returncode, code, run.stderr)
            self.assertEqual(json.loads(run.stdout)["reason"], reason)
            self.assertEqual(run.stderr, b"")


if __name__ == "__main__":
    unittest.main()
