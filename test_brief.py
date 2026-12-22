"""End-to-end tests with simulated clocks and real local SQLite storage."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from brief import instant
from brief_demo import CUT, simulate


class BriefCommand(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = simulate(Path(tmp.name))
        self.start = "2026-11-01T01:30:00-04:00"
        self.end = "2026-11-01T01:30:00-05:00"

    def invoke(self, *args):
        return subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("brief.py")),
                               str(self.path), self.start, self.end, *args],
                              capture_output=True, text=True, timeout=10)

    def test_fold(self):
        self.assertEqual(instant(self.start), CUT)
        self.assertEqual(instant(self.end), CUT+3600)
        result = self.invoke("--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual([e["ref"] for e in data["carry_out"]], ["B02"])
        self.assertEqual([e["kind"] for e in data["changes"]], ["RECOVER"])

    def test_localized_export(self):
        result = self.invoke("--zone", "Asia/Hong_Kong", "--zone", "America/New_York")
        self.assertEqual(result.returncode, 0, result.stderr)
        for text in ("01:30:00-04:00", "01:30:00-05:00", "13:30:00+08:00",
                     "14:30:00+08:00", "A01 #1 · ACTIVE", "B02 #1 · SILENT"):
            self.assertIn(text, result.stdout)
        for text in ("east", "west", "walk", "demo", str(self.path), "14:31:00"):
            self.assertNotIn(text, result.stdout)

    def test_bad_clock(self):
        for invalid in ("2026-11-01T01:30:00", "2026-11-01T01:30:00.5Z",
                        "2026-11-01T01:30:00+05:60", "2026-02-30T00:00:00Z"):
            with self.assertRaises(ValueError):
                instant(invalid)

    def test_no_partial_output(self):
        bad_zone = self.invoke("--zone", "Moon/Sea")
        self.end = "2026-11-01T07:30:01Z"
        for result in (bad_zone, self.invoke("--json")):
            self.assertEqual((result.returncode, result.stdout), (2, ""))
            self.assertNotIn(str(self.path), result.stderr)
