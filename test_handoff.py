"""Independent civil-time checks, CLI privacy and offline report reproduction."""
from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from handoff import clocks, handoff, note
from handoff_demo import outputs
from leased_outbox import LeasedOutbox

ROOT = Path(__file__).resolve().parent
NY = "America/New_York"


class HandoffTest(unittest.TestCase):
    def test_fall_back_failure_and_correct_elapsed(self):
        t = 1793512798
        before, after = [clocks(s)[NY] for s in (t, t+5)]
        self.assertEqual(before, "2026-11-01T01:59:58-04:00")
        self.assertEqual(after, "2026-11-01T01:00:03-05:00")
        a, b = map(datetime.fromisoformat, (before, after))
        self.assertEqual((b.replace(tzinfo=None)-a.replace(tzinfo=None)).total_seconds(), -3595)
        self.assertEqual((b-a).total_seconds(), 5)

    def test_spring_forward(self):
        t = int(datetime.fromisoformat("2026-03-08T06:59:58+00:00").timestamp())
        self.assertEqual(clocks(t)[NY], "2026-03-08T01:59:58-05:00")
        self.assertEqual(clocks(t+5)[NY], "2026-03-08T03:00:03-04:00")

    def test_non_hour_offset_crosses_date(self):
        t = int(datetime.fromisoformat("2026-12-31T18:14:59+00:00").timestamp())
        zone = "Asia/Kathmandu"
        self.assertEqual(clocks(t+1, [zone, zone]), {
            "UTC": "2026-12-31T18:15:00+00:00", zone: "2027-01-01T00:00:00+05:45"})

    def test_bad_zone_or_time(self):
        for value, zones in [(1, ["Invalid/Place"]), (False, []), (2**63-1, []), (-1, [])]:
            with self.assertRaises(ValueError):
                clocks(value, zones)

    def test_command_line_json_and_bilingual_note(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "private-demo.db"
            with closing(LeasedOutbox(path, device="meter-abc", session="trial-xyz")) as box:
                box.enqueue("climb_stairs", 1793512797)
                box.claim("operator-test", 1793512798, 5)
            expected = handoff(path, 1793512799)
            self.assertEqual(expected["seconds_until_active_expiry"], 4)
            cmd = [sys.executable, "-B", str(ROOT / "handoff.py"), str(path), "--at", "1793512799"]
            for flag in ([], ["--json"]):
                out = subprocess.check_output(cmd + flag, encoding="utf-8", timeout=10)
                if flag:
                    self.assertEqual(json.loads(out), expected)
                else:
                    self.assertEqual(out, note(expected))
                    self.assertIn("等到最早到期时再查", out)
                for private in ("private-demo", "meter-abc", "trial-xyz", "operator-test", "climb_stairs"):
                    self.assertNotIn(private, out)

    def test_missing_db_fails_without_disclosing_path(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "private-missing.db"
            result = subprocess.run([sys.executable, "-B", str(ROOT / "handoff.py"),
                                     str(path), "--at", "0"], capture_output=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(result.stdout)
            self.assertNotIn(b"private-missing", result.stderr)
            self.assertFalse(path.exists())

    def test_rebuild_from_sqlite(self):
        built = outputs()
        for name, content in built.items():
            self.assertEqual(content, (ROOT / name).read_bytes())
        cases = json.loads(built["handoff.json"])["cases"]
        self.assertEqual([c["snapshot"]["action"] for c in cases],
                         ["SEND", "WAIT", "RECLAIM", "CLEAR", "INVESTIGATE"])
        self.assertEqual(cases[-1]["snapshot"]["pending"], 0)
        self.assertEqual(cases[-1]["snapshot"]["orphan"], 1)
        self.assertEqual(cases[1]["seconds_until_active_expiry"], 5)
        self.assertEqual(cases[2]["snapshot"]["now"], cases[1]["snapshot"]["next_expiry"])
        self.assertEqual(built["handoff.html"].count(b"<summary>"), 10)
