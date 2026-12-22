"""AI-assisted regression checks using synthetic observations and real SQLite."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from incident_store import history, record
from shift_brief import brief


class ShiftBriefTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "shift #1?.db"
        self.roster = [dict(ref=r, device="private", session=r.lower(), due=1)
                       for r in ("B02", "A01")]

    def observe(self, at, a, b="ACTIVE"):
        sessions = [dict(ref="B02", status=b), dict(ref="A01", status=a)]
        alerts = [s["ref"] for s in sessions
                  if s["status"] in ("SILENT", "STALLED", "CONFLICT")]
        return record(self.path, self.roster,
                      dict(observed=at, timeout=5, sessions=sessions, alerts=alerts))

    def test_adjacent_shifts_partition_the_journal(self):
        self.observe(0, "WAITING", "WAITING")
        self.observe(5, "ACTIVE", "SILENT")
        both = self.observe(10, "STALLED", "CONFLICT")
        self.observe(15, "ACTIVE", "COMPLETE")
        self.observe(20, "STALLED", "COMPLETE")
        left = brief(self.path, 0, 10)
        right = brief(self.path, 10, 20)
        self.assertEqual(left["changes"] + right["changes"], history(self.path))
        self.assertEqual([x["ref"] for x in left["carry_out"]], ["A01", "B02"])
        self.assertEqual(left["carry_out"], both)
        self.assertEqual(right["carry_in"], both)
        self.assertEqual(right["carry_out"], [
            dict(ref="A01", at=20, episode=2, kind="OPEN", status="STALLED")])

    def test_same_reason_across_quiet_shift_remains_outstanding(self):
        opened = self.observe(2, "SILENT")
        self.assertEqual(self.observe(17, "SILENT"), [])
        self.assertEqual(brief(self.path, 2, 17),
                         dict(start=2, end=17, carry_in=opened,
                              changes=[], carry_out=opened))

    def test_change_before_shift_replaces_original_reason(self):
        self.observe(1, "SILENT")
        change = self.observe(9, "STALLED")
        recovery = self.observe(13, "ACTIVE")
        self.assertEqual(brief(self.path, 10, 13),
                         dict(start=10, end=13, carry_in=change,
                              changes=recovery, carry_out=[]))

    def test_later_recovery_cannot_rewrite_past_report(self):
        self.observe(2, "SILENT")
        self.observe(8, "SILENT")
        before = brief(self.path, 1, 8)
        self.observe(9, "ACTIVE")
        self.observe(14, "STALLED", "STALLED")
        self.assertEqual(brief(self.path, 1, 8), before)
        self.assertEqual(brief(self.path, 9, 13)["carry_in"], [])
        self.assertEqual(brief(self.path, 9, 13)["changes"], [])

    def test_stale_quiet_observation_is_not_an_all_clear(self):
        self.observe(5, "ACTIVE")
        with self.assertRaises(ValueError):
            brief(self.path, 0, 6)
        self.observe(6, "ACTIVE")
        self.assertEqual(brief(self.path, 0, 6),
                         dict(start=0, end=6, carry_in=[], changes=[], carry_out=[]))

    def test_invalid_clock_or_range(self):
        self.observe(20, "ACTIVE")
        for start, end in ((-1, 1), (3, 3), (5, 1), (True, 3), (0, True),
                           (0.0, 3), (1, 3.5), ("1", 3), (1, None)):
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                brief(self.path, start, end)

    def test_missing_and_foreign_files_are_left_alone(self):
        with self.assertRaises(ValueError):
            brief(self.path, 1, 10)
        self.assertFalse(self.path.exists())
        self.path.write_bytes(b"other content")
        with self.assertRaises(ValueError):
            brief(self.path, 1, 10)
        self.assertEqual(self.path.read_bytes(), b"other content")

    def test_reader_ignores_uncommitted_recovery_and_leaves_bytes_intact(self):
        opened = self.observe(1, "SILENT")
        self.observe(10, "SILENT")
        before = self.path.read_bytes()
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""INSERT INTO incident_events(ref,episode,kind,status,at)
                          VALUES ('A01',1,'RECOVER','ACTIVE',10)""")
            self.assertEqual(brief(self.path, 1, 10)["carry_out"], opened)
            db.rollback()
        self.assertEqual(before, self.path.read_bytes())

    def test_unpaired_recovery_is_not_silently_accepted(self):
        self.observe(1, "SILENT")
        self.observe(4, "ACTIVE")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM incident_events WHERE kind='OPEN'")
        with self.assertRaises(ValueError):
            brief(self.path, 0, 4)
