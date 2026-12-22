"""Rebuild the crash matrix. Use an independent reader for the guard state."""
from contextlib import closing
import json
import sqlite3
import unittest

import guard_demo
from lease_guard import set_guard
from leased_outbox import LeasedOutbox


class GuardDemoTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = guard_demo.render()
        cls.data = json.loads(cls.raw)

    def test_saved_report(self):
        self.assertEqual(self.raw, guard_demo.REPORT.read_bytes())

    def test_stale_ack(self):
        before, after = self.data["mixed"]
        self.assertEqual(before, dict(guard=False, old_delete=True, current_confirmed=False,
                                      orphan_leases=1, rollback="not requested"))
        self.assertEqual(after, dict(guard=True, old_delete=False, current_confirmed=True,
                                     orphan_leases=0, rollback="blocked until drained"))

    def test_interrupted_enable_and_disable(self):
        rows = self.data["crashes"]
        self.assertEqual(len(rows), 4)
        self.assertEqual({(r["operation"], r["exit"]): (r["recovered_guard"], r["retry_changed"])
                          for r in rows}, {
            ("enable", "before"): (False, True), ("enable", "after"): (True, False),
            ("disable", "before"): (True, True), ("disable", "after"): (False, False)})
        for row in rows:
            self.assertEqual((row["pending"], row["next_seq"]), ([1], 2))

    def test_row_factory_preserves_ack_and_leases(self):
        with closing(LeasedOutbox(":memory:")) as box:
            box.db.row_factory = sqlite3.Row
            box.enqueue("walk", 1)
            set_guard(box.db, True)
            lease = box.claim("alpha", 2, 10)
            self.assertTrue(box.complete(lease, 201, 3))
            self.assertFalse(box.complete(lease, 201, 4))
            self.assertEqual(box.pending(), [])
            self.assertTrue(set_guard(box.db, False)["changed"])

    def test_recheck_after_preview(self):
        with closing(LeasedOutbox(":memory:")) as box:
            set_guard(box.db, True)
            self.assertTrue(set_guard(box.db, False, dry_run=True)["changed"])
            box.enqueue("walk", 1)
            lease = box.claim("alpha", 2, 10)
            with self.assertRaises(guard_demo.GuardError):
                set_guard(box.db, False)
            self.assertTrue(box.complete(lease, 201, 3))
            self.assertTrue(set_guard(box.db, False)["changed"])

    def test_interactive_evidence_covers_each_exit(self):
        import lease_page
        section = lease_page.upgrade()
        self.assertEqual(section.count("<details>"), 4)
        for change in ("Install", "Remove"):
            for point in ("before", "after"):
                self.assertIn(f"{change} · exit {point} commit", section)
        self.assertEqual(section.count("remained in the queue"), 4)
        self.assertIn("Orphan leases</dt><dd>0", section)
        self.assertIn("Orphan leases</dt><dd>1", section)
