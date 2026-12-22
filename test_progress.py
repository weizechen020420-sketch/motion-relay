"""Black-box checks for alert routing, recovery and the synthetic HTTP replay."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from marker_store import accept
from progress_demo import ROOT, exercise, render
from receiver import Inbox
from relay import Message


class ProgressTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name)/"lab #1.db"
        self.roster = Path(folder.name)/"schedule.json"
        self.roster.write_text('[{"device":"onlylocal","session":"opaque","ref":"J12","due":5}]')
        self.inbox = Inbox(self.db)
        self.addCleanup(self.inbox.close)

    def cli(self, now, code, status=None):
        result = subprocess.run([sys.executable, "-B", str(ROOT/"progress.py"), str(self.db),
                                 str(self.roster), "--timeout", "10", "--at", str(now)],
                                timeout=8, capture_output=True)
        self.assertEqual(result.returncode, code, result.stderr)
        for value in (b"onlylocal", b"opaque", b"walk", str(self.db).encode()):
            self.assertNotIn(value, result.stdout+result.stderr)
        if code == 2:
            self.assertEqual(result.stdout, b"")
            self.assertIn(b"No decision", result.stderr)
            return
        out = json.loads(result.stdout)
        self.assertEqual(out["alerts"], ["J12"] if code else [])
        self.assertEqual(out["sessions"][0]["status"], status)

    def test_separate_processes_keep_stall_until_new_data(self):
        self.cli(4, 0, "WAITING")
        self.cli(5, 1, "SILENT")
        event = Message("onlylocal", "opaque", 1, 4, "walk")
        self.inbox.accept(event, 6)
        self.cli(15, 0, "ACTIVE")
        self.assertEqual(self.inbox.accept(event, 16), 200)
        self.cli(16, 1, "STALLED")
        self.inbox.accept(Message("onlylocal", "opaque", 2, 4, "walk"), 17)
        self.cli(17, 0, "ACTIVE")
        accept(self.inbox.db, dict(device="onlylocal", session="opaque", final_seq=2))
        self.cli(300, 0, "COMPLETE")

    def test_conflict_is_actionable(self):
        self.inbox.accept(Message("onlylocal", "opaque", 3, 2, "walk"), 8)
        accept(self.inbox.db, dict(device="onlylocal", session="opaque", final_seq=2))
        self.cli(8, 1, "CONFLICT")

    def test_invalid_snapshot_returns_no_decision(self):
        self.inbox.accept(Message("onlylocal", "opaque", 1, 2, "walk"), 8)
        self.cli(7, 2)
        self.roster.write_text(self.roster.read_text().replace('"due":5', '"due":5,"due":7'))
        self.cli(8, 2)

    def test_replay_and_thresholds(self):
        trace = exercise()
        self.assertEqual(trace["event_decisions"], [201, 200, 201, 201])
        for index, expected in enumerate([[9, 10, 19], [10], []]):
            self.assertEqual([f["seconds"] for f in trace["frames"] if f["checks"][index]["alerts"]],
                             expected)
        self.assertEqual(trace, json.loads((ROOT/"progress_results.json").read_bytes()))
        doc = render(trace)
        self.assertEqual(doc.encode(), (ROOT/"progress.html").read_bytes())
        self.assertEqual(doc.count("<article"), 21)
        self.assertNotIn("<script", doc)
        for i in range(3):
            self.assertIn(f'for="t{i}"', doc)
            self.assertIn(f'#t{i}:checked~#p{i}', doc)
            self.assertIn(f'id="p{i}"', doc)
        self.assertIn('href="progress.html"', (ROOT/"index.html").read_text(encoding="utf-8"))
