"""End-to-end checks for the offline gap replay and read-only CLI."""
from contextlib import closing
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from gap_demo import exercise
from gap_page import render
from receiver import Inbox
from relay import Message

ROOT = Path(__file__).resolve().parent


class ReportTests(unittest.TestCase):
    def run_report(self, path, now):
        return subprocess.run([sys.executable, "-B", str(ROOT/"gap_report.py"),
                               str(path), "sensor", "shift", "--now", str(now)],
                              capture_output=True, text=True, timeout=10)

    def test_exit_codes_and_no_identifiers(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"sample?#.db"
            with closing(Inbox(path)) as box:
                box.accept(Message("sensor", "shift", 2, 7, "walk"), 11)
            before = path.read_bytes()
            for t, code, status in [(15, 0, "WAIT"), (16, 1, "ALERT")]:
                run = self.run_report(path, t)
                self.assertEqual(run.returncode, code)
                self.assertEqual(json.loads(run.stdout)["state"]["status"], status)
                for private in ("sensor", "shift", "walk", str(path)):
                    self.assertNotIn(private, run.stdout + run.stderr)
            self.assertEqual(path.read_bytes(), before)

    def test_missing_database_never_becomes_an_empty_success(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"absent.db"
            run = self.run_report(path, 100)
            self.assertEqual(run.returncode, 2)
            self.assertFalse(path.exists())
            self.assertEqual(run.stdout, "")
            self.assertNotIn(str(path), run.stderr)

    def test_read_after_new_york_fall_back(self):
        data = exercise()
        frames = data["trace"]
        self.assertEqual([f["state"]["age"] for f in frames], [0, 4, 5, 60, None, None])
        self.assertEqual([f["observed"]["America/New_York"] for f in frames[1:3]],
                         ["2026-11-01T01:59:59-04:00", "2026-11-01T01:00:00-05:00"])
        self.assertEqual(frames[2]["observed"]["Asia/Hong_Kong"], "2026-11-01T14:00:00+08:00")
        self.assertEqual(frames[-1]["released"], [1, 2, 3])
        self.assertEqual(data, json.loads((ROOT/"gap_results.json").read_bytes()))
        page = render(data)
        self.assertEqual(page.encode(), (ROOT/"gap.html").read_bytes())
        self.assertEqual(page.count("<summary>"), 6)
        for item in ("<script", "href=", "src=", "url(", "@import"):
            self.assertNotIn(item, page)

    def test_portfolio_entry_points(self):
        html = (ROOT/"index.html").read_text(encoding="utf-8")
        for stem in ("leases", "wire", "ordered", "gap", "handoff", "live", "receipts", "triage"):
            self.assertIn('href="'+stem+'.html"', html)
            self.assertTrue((ROOT/(stem+".html")).is_file())
