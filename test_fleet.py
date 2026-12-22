"""Black-box CLI and handoff tests on synthetic inboxes."""
from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from fleet import holes, page
from fleet_demo import add, exercise, ROOT
from receiver import Inbox


class FleetTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)/"local name #1.db"

    def cli(self, expected, *args):
        result = subprocess.run([sys.executable, "-B", str(ROOT/"fleet.py"),
                                 str(self.path), *args], timeout=8, capture_output=True)
        self.assertEqual(result.returncode, expected, result.stderr)
        self.assertNotIn(str(self.path).encode(), result.stderr)
        return result.stdout.decode()

    def test_empty_and_missing_do_not_pass(self):
        self.assertEqual(self.cli(2), "")
        self.assertFalse(self.path.exists())
        with closing(Inbox(self.path)):
            pass
        self.assertEqual(json.loads(self.cli(1))["sessions"], [])
        self.assertIn("No evidence", self.cli(1, "--html"))
        self.assertEqual(self.cli(2, "--limit", "0"), "")

    def test_local_identifiers_are_opt_in(self):
        with closing(Inbox(self.path)) as inbox:
            add(inbox, "local_unit", [1], 1)
        for text in (self.cli(0), self.cli(0, "--html")):
            self.assertNotIn("local_unit", text)
            self.assertNotIn("walk", text)
            self.assertIn("COMPLETE", text)
        self.assertIn("local_unit / run", self.cli(0, "--html", "--local-keys"))

    def test_report_has_precise_counts_when_truncated(self):
        with closing(Inbox(self.path)) as inbox:
            add(inbox, "lab", [3, 5], 7)
        row, = json.loads(self.cli(1, "--limit", "1"))["sessions"]
        self.assertEqual(row["missing"], 5)
        self.assertEqual(holes(row), "1–2, …")

    def test_unsealed_with_zero_holes_still_needs_attention(self):
        with closing(Inbox(self.path)) as inbox:
            add(inbox, "lab", [1])
        self.assertIn("UNKNOWN", self.cli(1))

    def test_clock_fold_and_resolution(self):
        reports = exercise()
        a, b = [datetime.fromisoformat(item["observed"]["America/New_York"]) for item in reports]
        self.assertEqual(a.time(), b.time())
        self.assertEqual((b-a).total_seconds(), 3600)
        for item in reports:
            for instant in item["observed"].values():
                self.assertEqual(datetime.fromisoformat(instant), datetime.fromisoformat(item["observed"]["UTC"]))
        before, after = [{r["ref"]: r for r in item["sessions"]} for item in reports]
        self.assertEqual(before["S01"]["count"], before["S01"]["expected"])
        self.assertEqual(before["S01"]["status"], "CONFLICT")
        self.assertEqual(before["S01"], after["S01"])
        self.assertEqual(before["S02"]["ranges"], [[2, 3], [6, 6]])
        self.assertEqual(after["S02"]["missing"], 0)
        self.assertEqual(before["S03"]["status"], "UNKNOWN")
        self.assertEqual(after["S03"]["status"], "COMPLETE")
        self.assertEqual(after["S04"]["ranges"], [[1, 4]])
        doc = page(reports, demo=True)
        self.assertEqual(doc.count("<section>"), 2)
        self.assertNotIn("<script", doc)
        self.assertEqual((ROOT/"fleet.html").read_bytes(), doc.encode())
        self.assertIn('href="fleet.html"', (ROOT/"index.html").read_text(encoding="utf-8"))
