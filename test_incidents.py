"""Public interface, persistence and replay checks against a real local inbox."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from incident_demo import ROOT, exercise
from incident_page import page
from receiver import Inbox
from relay import Message


class IncidentCLI(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        self.roster = folder/"roster.json"
        self.roster.write_text('[{"ref":"K15","device":"labunit","session":"testrun","due":5}]')
        self.receiver = folder/"receiver.db"
        self.journal = folder/"journal.db"
        self.inbox = Inbox(self.receiver)
        self.addCleanup(self.inbox.close)

    def cli(self, code, *args):
        r = subprocess.run([sys.executable, "-B", str(ROOT/"incidents.py"), *map(str, args)],
                           capture_output=True, timeout=10)
        self.assertEqual(r.returncode, code, r.stderr)
        for key in (b"labunit", b"testrun", b"walk", bytes(self.receiver)):
            self.assertNotIn(key, r.stdout+r.stderr)
        if code == 2:
            self.assertFalse(r.stdout)
            self.assertIn(b"No decision", r.stderr)
            return
        return json.loads(r.stdout)

    def check(self, now, code, path=None):
        return self.cli(code, "check", self.receiver, self.roster, path or self.journal,
                        "--at", now, "--timeout", 5)

    def test_history_remains_readable_after_restart(self):
        self.assertEqual(self.check(5, 1)["changes"][0]["kind"], "OPEN")
        self.assertEqual(self.check(5, 1)["changes"], [])
        self.assertEqual(self.check(6, 1)["alerts"], ["K15"])
        self.check(4, 2)
        log = self.cli(0, "history", self.journal)
        self.assertIsNone(log["episodes"][0]["seconds"])
        self.inbox.accept(Message("labunit", "testrun", 1, 3, "walk"), 8)
        self.assertEqual(self.check(9, 0)["changes"][0]["kind"], "RECOVER")
        result = self.cli(0, "history", self.journal)
        self.assertEqual(result["episodes"][0]["seconds"], 4)
        self.assertEqual(len(result["events"]), 2)

    def test_missing_journal_and_aliases(self):
        self.cli(2, "history", self.journal)
        self.assertFalse(self.journal.exists())
        alias = self.receiver.with_name("same.db")
        os.link(self.receiver, alias)
        original = self.receiver.read_bytes()
        for path in (self.receiver, self.roster, alias, str(self.receiver)+"-wal"):
            self.check(5, 2, path)
        self.assertEqual(original, self.receiver.read_bytes())

    def test_invalid_observation_cannot_resolve(self):
        self.check(5, 1)
        self.inbox.accept(Message("labunit", "testrun", 1, 3, "walk"), 8)
        self.check(7, 2)
        self.assertIsNone(self.cli(0, "history", self.journal)["episodes"][0]["recovered"])

    def test_evidence(self):
        data = exercise()
        self.assertEqual(data["parallel_writes"], [0, 1])
        self.assertEqual(data["changes_after_restart"], 0)
        self.assertEqual([e["seconds"] for e in data["episodes"]], [4, 1])
        self.assertEqual([s["seconds"] for s in data["samples"] if s["alarm"]], [9, 10, 19])
        self.assertEqual(data, json.loads((ROOT/"incident_results.json").read_bytes()))
        self.assertEqual(page(data).encode(), (ROOT/"incidents.html").read_bytes())
        self.assertIn('href="incidents.html"', (ROOT/"index.html").read_text(encoding="utf-8"))
