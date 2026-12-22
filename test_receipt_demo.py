"""Check the final operator decision, redaction and independent demo replay."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import subprocess
import sys
import unittest
from unittest.mock import patch

import receipt_demo
from receipt_check import markdown, report

ROOT = Path(__file__).resolve().parent


class ReceiptReviewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = receipt_demo.outputs()
        cls.cases = json.loads(cls.files["receipts.json"])["cases"]

    def test_fresh_reports(self):
        for name, payload in self.files.items():
            self.assertEqual(payload, (ROOT / name).read_bytes())
        self.assertEqual(self.files["receipts.html"].count(b"<summary>"), 7)

    def test_equal_totals_do_not_hide_a_substitution(self):
        for kind in ("clean", "substitution"):
            item = self.cases[kind]
            self.assertEqual(item["shift"]["snapshot"]["action"], "CLEAR")
            self.assertEqual(item["ledger"]["issued"], 3)
            self.assertEqual(item["ledger"]["stored"], 3)
        self.assertEqual(self.cases["clean"]["decision"], "MATCHED")
        bad = self.cases["substitution"]
        self.assertEqual(bad["decision"], "INVESTIGATE")
        self.assertEqual((bad["ledger"]["missing"], bad["ledger"]["unexpected"]), (1, 1))
        self.assertNotIn("CLEAR", markdown(bad))

    def test_orphan_overrides_match(self):
        item = self.cases["orphan"]
        self.assertEqual(item["ledger"]["verdict"], "MATCHED")
        self.assertEqual(item["decision"], "INVESTIGATE")
        self.assertIn("暂停升级", markdown(item))

    def test_no_send_advice_on_conflict(self):
        item = self.cases["conflict"]
        self.assertEqual(item["shift"]["snapshot"]["action"], "SEND")
        self.assertEqual(item["decision"], "INVESTIGATE")
        self.assertNotIn("SEND", markdown(item))
        self.assertIn("暂停自动重试", markdown(item))

    def test_treat_lost_receipt_and_backlog_differently(self):
        waiting, ready = (self.cases[k] for k in ("lost", "backlog"))
        self.assertEqual(waiting["ledger"]["awaiting_ack"], 1)
        self.assertEqual(ready["ledger"]["unsent"], 1)
        self.assertIn("WAIT", markdown(waiting))
        self.assertIn("SEND", markdown(ready))
        self.assertEqual(self.cases["empty"]["decision"], "EMPTY")

    def test_changed_pending_count_fails_closed(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            item = receipt_demo.simulate(folder, "clean")
            with patch("receipt_check.reconcile", return_value=dict(item["ledger"], unsent=1)):
                with self.assertRaises(ValueError):
                    report(folder/"sender.db", folder/"inbox.db", receipt_demo.T)

    def test_cli_matches_and_redacts(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            expected = receipt_demo.simulate(folder, "lost")
            cmd = [sys.executable, "-B", str(ROOT/"receipt_check.py"), str(folder/"sender.db"),
                   str(folder/"inbox.db"), "--at", str(receipt_demo.T)]
            for extra in ([], ["--json"]):
                result = subprocess.check_output(cmd+extra, timeout=10, encoding="utf-8")
                if extra:
                    self.assertEqual(json.loads(result), expected)
                else:
                    self.assertEqual(result, markdown(expected))
                for secret in (tmp, "sender.db", "inbox.db", "walk", "west", "unit"):
                    self.assertNotIn(secret, result)
