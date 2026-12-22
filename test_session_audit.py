"""Exercise the receiver and CLI with disposable synthetic records."""
from contextlib import closing
from itertools import combinations
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from receiver import Inbox
from relay import Message
from session_audit import audit
from session_demo import exercise
from session_page import render

ROOT = Path(__file__).resolve().parent
KEY = ("unit", "run")


def marker(n):
    return dict(device="unit", session="run", final_seq=n)


class AuditTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"lab?#.db"
        self.box = Inbox(self.path)
        self.addCleanup(self.box.close)

    def add(self, seq, key=KEY):
        return self.box.accept(Message(*key, seq, 1, "walk"), 2)

    def test_all_subsets_including_out_of_bounds(self):
        for size in range(7):
            for present in combinations(range(1, 7), size):
                self.box.db.execute("DELETE FROM received")
                self.box.db.commit()
                for seq in reversed(present):
                    self.add(seq)
                for final in range(1, 6):
                    wanted = set(range(1, final+1))
                    missing = wanted.difference(present)
                    extra = set(present)-wanted
                    tail = final-max(wanted.intersection(present), default=0)
                    expected = dict(status="CONFLICT" if extra else
                                    "INCOMPLETE" if missing else "COMPLETE",
                                    expected=final, covered=final-len(missing),
                                    missing_tail=tail, missing_inside=len(missing)-tail,
                                    unexpected=len(extra), first_missing=min(missing, default=None))
                    self.assertEqual(audit(self.box.db, *KEY, marker(final)), expected)

    def test_big_gap_is_not_expanded(self):
        self.add(2)
        state = audit(self.box.db, *KEY, marker(2**63-1))
        self.assertEqual(state["first_missing"], 1)
        self.assertEqual(state["missing_tail"], 2**63-3)
        self.assertEqual(state["missing_inside"], 1)

    def test_isolation_and_duplicate(self):
        self.add(2, ("unit", "other"))
        self.add(2, ("peer", "run"))
        self.assertEqual(self.add(1), 201)
        self.assertEqual(self.add(1), 200)
        self.assertEqual(audit(self.box.db, *KEY, marker(2))["missing_tail"], 1)

    def test_marker_must_bind_to_expected_stream(self):
        bad = [None, {}, dict(marker(1), device="other"), dict(marker(1), session="old"),
               dict(marker(1), label="walk")]
        for item in bad+[marker(n) for n in (None, 0, True, 2**63, "3", 1.0)]:
            with self.assertRaises(ValueError):
                audit(self.box.db, *KEY, item)

    def cli(self, raw):
        p = self.path.with_suffix(".json")
        p.write_bytes(raw)
        return subprocess.run([sys.executable, "-B", str(ROOT/"session_audit.py"),
                               str(self.path), *KEY, str(p)], capture_output=True,
                              timeout=8, text=True)

    def test_read_only_cli(self):
        self.add(1)
        before = self.path.read_bytes()
        for n, code in ((2, 1), (1, 0)):
            run = self.cli(json.dumps(marker(n)).encode())
            self.assertEqual(run.returncode, code, run.stderr)
            self.assertEqual(json.loads(run.stdout), audit(self.box.db, *KEY, marker(n)))
            for secret in ("unit", "run", "walk", str(self.path)):
                self.assertNotIn(secret, run.stdout+run.stderr)
        self.assertEqual(self.path.read_bytes(), before)

    def test_cli_invalid_is_not_success(self):
        duplicate = b'{"final_seq":3,'+json.dumps(marker(1)).encode()[1:]
        for raw in (duplicate, b"{", b" "*1025, b"\xff"):
            run = self.cli(raw)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(run.stdout, "")
            self.assertNotIn(str(self.path), run.stderr)

    def test_real_http_replay(self):
        data = exercise()
        frames = data["short"]+data["long"]
        self.assertEqual([r["receiver"] for r in frames], ["IDLE"]*4)
        self.assertEqual([r["status"] for r in frames],
                         ["COMPLETE", "INCOMPLETE", "COMPLETE", "COMPLETE"])
        self.assertEqual([r["pending"] for r in frames], [0, 1, 1, 0])
        self.assertEqual([r["added"] for r in frames], [[1, 2], [1, 2], [3], []])
        self.assertEqual(data, json.loads((ROOT/"session_results.json").read_bytes()))
        html = render(data)
        self.assertEqual(html.encode(), (ROOT/"session.html").read_bytes())
        self.assertIn('href="session.html"', (ROOT/"index.html").read_text(encoding="utf8"))
        for i in range(3):
            self.assertIn(f'for="s{i}"', html)
            self.assertIn(f'#s{i}:checked~.s{i}', html)
            self.assertIn(f'<section class="s{i}">', html)
        for remote in ("src=", "href=", "<script", "url(", "@import"):
            self.assertNotIn(remote, html)
