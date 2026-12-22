"""Check the shift handoff against independent observations of on-disk queues."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from leased_outbox import LeasedOutbox
from outbox import Outbox
from shift_snapshot import inspect_queue


class ShiftSnapshotTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "sender #1 %.db"
        self.primary = self.open_box()

    def open_box(self, **stream):
        box = LeasedOutbox(self.path, **stream)
        self.addCleanup(box.close)
        return box

    def check(self, now, action, *, ready=0, active=0, expired=0,
              orphan=0, next_expiry=None):
        snapshot = inspect_queue(self.path, now)
        expected = dict(now=now, action=action, pending=ready + active + expired,
                        ready=ready, active=active, expired=expired, orphan=orphan,
                        next_expiry=next_expiry)
        self.assertIs(type(snapshot), dict)
        self.assertEqual(snapshot, expected)
        # JSON distinguishes booleans from 0 and 1. Forbid raw identifiers.
        self.assertEqual(json.dumps(snapshot, sort_keys=True, allow_nan=False),
                         json.dumps(expected, sort_keys=True))

    def test_expiry_is_exclusive_and_reclaim_is_visible(self):
        box = self.primary
        self.check(0, "CLEAR")
        box.enqueue("walk", 1)
        self.check(1, "SEND", ready=1)
        first = box.claim("east", 2, 5)
        self.check(6, "WAIT", active=1, next_expiry=7)
        self.check(7, "RECLAIM", expired=1)
        self.assertFalse(box.complete(first, 201, 7))
        second = box.claim("west", 7, 10)
        self.assertEqual(second.generation, 2)
        self.check(7, "WAIT", active=1, next_expiry=17)
        self.assertTrue(box.complete(second, 200, 8))
        self.check(8, "CLEAR")

    def test_same_sequence_in_three_streams_and_priority(self):
        others = [self.open_box(device="other"), self.open_box(session="other")]
        for box in [self.primary, *others]:
            self.assertEqual(box.enqueue("review", 2).seq, 1)
        self.primary.claim("alpha", 3, 10)
        others[0].claim("beta", 3, 5)
        self.check(7, "SEND", ready=1, active=2, next_expiry=8)
        self.check(8, "RECLAIM", ready=1, active=1, expired=1, next_expiry=13)
        self.check(13, "RECLAIM", ready=1, expired=2)

    def test_orphan_is_incident_even_with_zero_pending(self):
        box = self.primary
        event = box.enqueue("walk", 1)
        box.claim("east", 1, 10)
        with closing(Outbox(self.path)) as legacy:
            self.assertTrue(legacy.ack(event, 201))
        self.check(2, "INVESTIGATE", orphan=1)
        self.check(11, "INVESTIGATE", orphan=1)

    def test_orphan_beats_eligible_work_and_excludes_expiry(self):
        abandoned = self.primary.enqueue("review", 0)
        self.primary.claim("east", 1, 5)
        with closing(Outbox(self.path)) as legacy:
            legacy.ack(abandoned, 201)
        peer = self.open_box(session="backup")
        for _ in range(3):
            peer.enqueue("walk", 1)
        peer.claim("north", 1, 2)
        peer.claim("south", 1, 15)
        self.check(4, "INVESTIGATE", orphan=1, expired=1, active=1, ready=1,
                   next_expiry=16)

    def test_uncommitted_writer_is_invisible(self):
        box = self.primary
        box.enqueue("review", 0)
        box.claim("east", 1, 3)
        box.db.execute("BEGIN IMMEDIATE")
        try:
            box.db.execute("DELETE FROM outbox_leases")
            self.check(2, "WAIT", active=1, next_expiry=4)
            self.assertTrue(box.db.in_transaction)
        finally:
            box.db.rollback()
        self.check(4, "RECLAIM", expired=1)

    def test_wal_commit_between_queries_cannot_mix_snapshots(self):
        # A concurrent completion removes both the pending row and its lease.
        # Trigger the commit after the reader has pinned a SQLite snapshot.
        box = self.primary
        self.assertEqual(box.db.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
        box.enqueue("review", 0)
        lease = box.claim("east", 1, 5)
        connect = sqlite3.connect
        committed = []

        def trace(sql):
            if "FROM main.outbox_leases" in sql and not committed:
                committed.append(box.complete(lease, 201, 3))

        def observe(*args, **kwargs):
            reader = connect(*args, **kwargs)
            reader.set_trace_callback(trace)
            return reader

        with patch("shift_snapshot.sqlite3.connect", side_effect=observe):
            self.check(3, "WAIT", active=1, next_expiry=6)
        self.assertEqual(committed, [True])
        self.check(3, "CLEAR")

    def test_invalid_lease_data_is_not_exposed_or_accepted(self):
        box = self.primary
        box.enqueue("walk", 1)
        box.claim("worker", 1, 3)
        for column, value in (("owner", "bad name"), ("owner", "hidden\0text"),
                              ("generation", 1.25), ("expires", "never")):
            with self.subTest(column=column):
                try:
                    box.db.execute(f"UPDATE outbox_leases SET {column}=?", (value,))
                    box.db.commit()
                    with self.assertRaises(ValueError) as error:
                        inspect_queue(self.path, 2)
                    self.assertNotIn(str(value), str(error.exception))
                finally:
                    box.db.execute("UPDATE outbox_leases SET generation=1, expires=4, owner='worker'")
                    box.db.commit()

    def test_repeated_checks_do_not_write_or_consume(self):
        box = self.primary
        msg = box.enqueue("review", 1)
        box.claim("worker", 1, 5)
        before = self.path.read_bytes()
        version = box.db.execute("PRAGMA data_version").fetchone()
        for tick in (6, 7, 8):
            self.check(tick, "RECLAIM", expired=1)
        self.assertEqual(version, box.db.execute("PRAGMA data_version").fetchone())
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual([msg], box.pending())
        self.assertEqual(box.claim("backup", 8, 1).generation, 2)

    def test_bad_clock_and_future_lease_are_rejected(self):
        for now in (-1, True, False, 0.5, "1", None, 2**63):
            with self.subTest(now=now), self.assertRaises((ValueError, TypeError, OverflowError)):
                inspect_queue(self.path, now)
        self.primary.enqueue("walk", 0)
        self.primary.claim("worker", 20, 3)
        with self.assertRaises((ValueError, RuntimeError)):
            inspect_queue(self.path, 19)

    def test_missing_database_is_not_created(self):
        path = self.path.with_name("missing.db")
        with self.assertRaises((OSError, sqlite3.Error, ValueError, RuntimeError)):
            inspect_queue(path, 1)
        self.assertFalse(path.exists())

    def test_missing_table_is_not_treated_as_an_empty_queue(self):
        with closing(Outbox(self.path.with_name("legacy.db"))) as old:
            old.enqueue("review", 1)
        legacy = self.path.with_name("legacy.db")
        saved = legacy.read_bytes()
        with self.assertRaises((sqlite3.Error, ValueError, RuntimeError)):
            inspect_queue(legacy, 2)
        self.assertEqual(saved, legacy.read_bytes())


if __name__ == "__main__":
    unittest.main()
