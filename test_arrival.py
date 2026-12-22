"""Exercise the on-demand monitor across process restarts and invalid inputs."""
from contextlib import closing
from html.parser import HTMLParser
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from arrival import LIMIT
from arrival_demo import DUE, ROOT, exercise, page
from receiver import Inbox
from relay import Message


class Controls(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.targets = set()
        self.checked = []

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if "id" in data:
            self.ids.add(data["id"])
        if tag == "input" and "checked" in data:
            self.checked.append(data["id"])
        if tag == "label":
            self.targets.add(data["for"])


class ArrivalCLI(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name)/"lab.db"
        self.roster = Path(temp.name)/"local.json"
        self.roster.write_text('[{"device":"secretunit","session":"oldrun","ref":"A01","due":10}]')
        with closing(Inbox(self.db)):
            pass

    def cli(self, at, expected):
        result = subprocess.run([sys.executable, "-B", str(ROOT/"arrival.py"),
                                 str(self.db), str(self.roster), "--at", str(at)],
                                capture_output=True, timeout=8)
        self.assertEqual(result.returncode, expected, result.stderr)
        for value in [b"secretunit", b"oldrun", b"walk", str(self.db).encode()]:
            self.assertNotIn(value, result.stdout + result.stderr)
        if expected == 2:
            self.assertEqual(result.stdout, b"")
            self.assertIn(b"No decision", result.stderr)
        else:
            return json.loads(result.stdout)

    def test_restart_and_late_recovery(self):
        self.assertEqual(self.cli(9, 0)["counts"]["WAITING"], 1)
        self.assertEqual(self.cli(10, 1)["alerts"], ["A01"])
        self.assertEqual(self.cli(13, 1)["sessions"][0]["delay"], 3)
        with closing(Inbox(self.db)) as inbox:
            self.assertEqual(inbox.accept(Message("secretunit", "oldrun", 3, 9, "walk"), 14), 201)
        self.cli(13, 2)
        self.assertEqual(self.cli(18, 0)["sessions"][0]["delay"], 4)
        self.assertEqual(self.cli(21, 0)["counts"]["LATE"], 1)

    def test_ambiguous_or_oversize_json_has_no_verdict(self):
        original = self.roster.read_bytes()
        for raw in (original.replace(b'"due":10', b'"due":11,"due":10'),
                    b"\xff", original+b" "*LIMIT):
            self.roster.write_bytes(raw)
            self.cli(10, 2)

    def test_known_missing_session_is_detected(self):
        result = exercise()
        self.assertEqual([s["alerts"] for s in result["snapshots"]],
                         [[], ["A02", "A03"], ["A03"], []])
        self.assertEqual([s["delay"] for s in result["snapshots"][-1]["sessions"]],
                         [0, 12, 45, 0])
        self.assertEqual(result["known_incomplete"], 2)
        self.assertEqual(result, json.loads((ROOT/"arrival_results.json").read_bytes()))
        self.assertEqual(result["snapshots"][1]["observed"], DUE)

    def test_checkpoints_and_links(self):
        doc = page(exercise())
        parser = Controls()
        parser.feed(doc)
        self.assertEqual(parser.checked, ["t1"])
        self.assertEqual(parser.targets, {"t0", "t1", "t2", "t3"})
        for i in range(4):
            self.assertTrue({f"t{i}", f"p{i}"} <= parser.ids)
            self.assertIn(f"#t{i}:checked~#p{i}", doc)
        self.assertNotIn("<script", doc)
        self.assertEqual(doc.encode(), (ROOT/"arrival.html").read_bytes())
        self.assertIn('href="arrival.html"', (ROOT/"index.html").read_text(encoding="utf-8"))
