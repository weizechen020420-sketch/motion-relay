"""Keep CLI failure states distinct from actionable reports."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from ledger_watch import watch
import live_review
from receipt_demo import simulate, T


class ReviewCLI(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.expected = simulate(self.folder, "lost")
        self.a, self.b = self.folder/"sender.db", self.folder/"inbox.db"

    def invoke(self, *extra):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = live_review.main([str(self.a), str(self.b), "--at", str(T), *extra])
        for value in (str(self.folder), "west", "walk", "sender.db"):
            self.assertNotIn(value, out.getvalue() + err.getvalue())
        return code, out.getvalue(), err.getvalue()

    def test_success(self):
        code, output, error = self.invoke("--json")
        self.assertEqual((code, error), (0, ""))
        self.assertEqual(json.loads(output), dict(attempts=1, report=self.expected))
        self.assertIn("WAIT", self.invoke()[1])

    def test_hold_has_no_stdout(self):
        with patch("live_review.review", side_effect=live_review.UnstableReview("west")):
            code, output, error = self.invoke("--json")
        self.assertEqual((code, output), (3, ""))
        self.assertIn("UNSTABLE", error)

    def test_invalid_has_no_stdout(self):
        code, output, error = self.invoke("--attempts", "0")
        self.assertEqual((code, output), (2, ""))
        self.assertIn("INVALID", error)

    def test_replaced_path_forces_new_observation(self):
        copy = self.folder/"replace.db"
        copy.write_bytes(self.b.read_bytes())
        with watch(self.a, self.b) as changed:
            self.assertFalse(changed())
            try:
                copy.replace(self.b)
            except PermissionError:
                self.skipTest("OS disallows replacing an open database")
            self.assertTrue(changed())
