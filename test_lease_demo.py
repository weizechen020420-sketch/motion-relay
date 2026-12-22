"""Independent expected ledgers and a rollback test for the two-table deletion."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

import lease_demo
from leased_outbox import LeasedOutbox


class ProcessTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = lease_demo.render()
        cls.trials = json.loads(cls.report)["cases"]

    def test_report_matches_process_observations(self):
        self.assertEqual(self.report, lease_demo.REPORT.read_bytes())

    def test_duplicate_selection_has_a_cost(self):
        old, new, _ = self.trials
        self.assertEqual((old["selected"], old["codes"], old["stored"], old["cleared"],
                          old["pending"]), ([1, 1], [200, 201], [1], 1, [2]))
        self.assertEqual((new["selected"], new["codes"], new["stored"], new["cleared"],
                          new["pending"]), ([1, 2], [201, 201], [1, 2], 2, []))

    def test_post_commit_crash_preserves_first_arrival(self):
        crash = self.trials[2]
        self.assertEqual(crash["stored"], [1, 2])
        self.assertEqual(crash["cleared"], 1)
        self.assertEqual(crash["pending"], [1])
        self.assertEqual(crash["recovery"], dict(blocked_at=14, reclaimed_at=15, seq=1,
                                                  generation=2, code=200, first_seen=10, remaining=0))

    def test_failure_during_delete_rolls_back_both_tables(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "db"
            with closing(LeasedOutbox(path)) as box:
                msg = box.enqueue("review", 0)
                ticket = box.claim("worker", 1, 10)
                box.db.execute("""CREATE TEMP TRIGGER fail_delete BEFORE DELETE ON outbox_pending
                                BEGIN SELECT RAISE(ABORT, 'injected failure'); END""")
                with self.assertRaisesRegex(sqlite3.IntegrityError, "injected failure"):
                    box.complete(ticket, 201, 2)
            with closing(LeasedOutbox(path)) as other:
                self.assertEqual(other.pending(), [msg])
                self.assertIsNone(other.claim("backup", 3, 10))
                self.assertTrue(other.complete(ticket, 200, 4))
                self.assertEqual(other.pending(), [])
                self.assertEqual(other.db.execute("SELECT COUNT(*) FROM outbox_leases").fetchone(), (0,))

    def test_page_rebuilds_from_report(self):
        import lease_page
        actual = lease_page.build()
        self.assertEqual(actual, lease_page.PAGE.read_bytes())
        self.assertIn(b"#1 + #1", actual)
        self.assertIn(b"#1 + #2", actual)
        self.assertIn(b"Try at 15 s", actual)
        self.assertIn(b"Pending after confirmation: 0", actual)
