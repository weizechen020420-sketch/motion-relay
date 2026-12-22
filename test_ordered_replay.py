"""Cross-check the consumer against a small independent prefix model."""
from contextlib import closing
from html.parser import HTMLParser
from itertools import permutations
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from ordered_consumer import drain
from ordered_page import render
from receiver import Inbox
from relay import Message

ROOT = Path(__file__).resolve().parent


class ReplayTests(unittest.TestCase):
    def test_every_four_event_arrival_order(self):
        for order in permutations(range(1, 5)):
            with self.subTest(order=order), closing(Inbox(":memory:")) as box:
                # Deliberately reverse device time. Sequence alone defines order.
                seen, published = set(), []
                for t, seq in enumerate(order, 10):
                    msg = Message("unit", "run", seq, 5-seq, "walk")
                    self.assertEqual(box.accept(msg, t), 201)
                    seen.add(seq)
                    stop = next(i for i in range(1, 6) if i not in seen)
                    expected = list(range(1, stop))
                    while True:
                        batch = drain(box.db, "unit", "run", batch=2)
                        self.assertEqual(batch, expected[len(published):len(published)+2])
                        if not batch:
                            break
                        published.extend(batch)
                    self.assertEqual(published, expected)
                    self.assertEqual(box.accept(msg, t+1), 200)
                    self.assertEqual(drain(box.db, "unit", "run"), [])
                self.assertEqual(published, [1, 2, 3, 4])

    def test_exit_after_commit_before_reporting(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"receiver.db"
            with closing(Inbox(path)) as box:
                self.assertEqual(box.accept(Message("unit", "run", 1, 7, "walk"), 12), 201)
            program = """
import os, sqlite3, sys
from ordered_consumer import drain
db = sqlite3.connect(sys.argv[1])
os._exit(79 if drain(db, "unit", "run") == [1] else 80)
"""
            child = subprocess.run([sys.executable, "-B", "-c", program, str(path)],
                                   cwd=ROOT, timeout=10)
            self.assertEqual(child.returncode, 79)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(drain(db, "unit", "run"), [])
                self.assertEqual(db.execute("SELECT seq,first_seen FROM ordered_events").fetchall(),
                                 [(1, 12)])

    def test_replay_and_embedded_evidence(self):
        data = json.loads((ROOT/"ordered_results.json").read_bytes())
        html = (ROOT/"ordered.html").read_bytes().decode()
        self.assertEqual(html, render(data))
        parser = HTMLParser()
        parser.feed(html)
        parser.close()
        for marker in ("src=", "href=", "<script", "@import", "url("):
            self.assertNotIn(marker, html)
        for key in ("refused", "lost"):
            self.assertIn(f'for="{key}"', html)
            self.assertIn(f'#{key}:checked~.{key}', html)
            self.assertIn(f'<section class="{key}"', html)
            trace = data[key]["trace"]
            self.assertEqual([s["second"] for s in trace], [10, 11, 14, 15, 16])
            self.assertEqual(trace[-1]["added"], [])
            self.assertEqual(trace[-1]["visible"], [1, 2])
        self.assertEqual([s["held"] for s in data["refused"]["trace"]], [0, 1, 1, 0, 0])
        self.assertEqual([s["held"] for s in data["lost"]["trace"]], [0]*5)
        self.assertEqual([s["held_seconds"] for s in data["refused"]["events"]], [0, 4])
        self.assertIn("走路 → 起身", html)
        self.assertIn("起身 → 走路", html)
