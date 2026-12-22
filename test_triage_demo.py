"""End-to-end tests for the blinded packet and its evaluation."""
import json
from pathlib import Path
import unittest

from triage_demo import outputs, policy

HERE = Path(__file__).resolve().parent


class TriageDemoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = outputs()
        cls.rows = json.loads(cls.files["triage_input.json"])
        cls.scores = json.loads(cls.files["triage_results.json"])["scores"]

    def test_reproduce_artifacts(self):
        for key, payload in self.files.items():
            self.assertEqual((HERE/key).read_bytes(), payload)
        self.assertEqual(self.files["triage.html"].count(b"<summary>"), 14)

    def test_no_action_labels_or_source_identities(self):
        self.assertEqual(len(self.rows), 14)
        fields = set("issued stored confirmed awaiting_ack unsent missing unexpected conflict ready active expired orphan".split())
        for row in self.rows:
            self.assertEqual(set(row), fields | {"id"})
            self.assertTrue(all(type(row[k]) is int and row[k] >= 0 for k in fields))
            self.assertEqual(row["issued"], sum(row[k] for k in
                             ("confirmed", "awaiting_ack", "unsent", "conflict", "missing")))
            self.assertEqual(row["stored"], sum(row[k] for k in
                             ("confirmed", "awaiting_ack", "conflict", "unexpected")))
        rows = self.files["triage_prompt.md"].decode().splitlines()[3:-1]
        self.assertEqual(rows, [" ".join(map(str, r.values())) for r in self.rows])

    def test_limited_policies_use_only_permitted_fields(self):
        for row in self.rows:
            keys = ["id","issued","active","expired","ready","orphan"]
            for mode in ("queue", "totals"):
                if mode == "totals":
                    keys.append("stored")
                self.assertEqual(policy(row, mode), policy({k: row[k] for k in keys}, mode))

    def test_controlled_blind_spots(self):
        records = {r["id"]: r for r in self.rows}
        for mode in ("queue", "totals"):
            self.assertEqual(policy(records["T05"], mode)["action"], "MATCH")
            self.assertEqual(policy(records["T12"], mode)["action"], "SEND")
        self.assertEqual(set(policy(records["T05"], "full")["evidence"]), {"missing","unexpected"})
        self.assertEqual(policy(records["T12"], "full")["action"], "INVESTIGATE")

    def test_regression_counts(self):
        for method, expected in {"queue": (9,3,1), "totals": (11,1,1),
                                 "full": (14,0,0), "agent": (14,0,0)}.items():
            r = self.scores[method]
            self.assertEqual((r["exact"],r["false_match"],r["unsafe_dispatch"]), expected)
