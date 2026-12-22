"""Independent checks against the real SQLite inbox with synthetic events."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from gap_watch import inspect_gap
from ordered_consumer import drain
from receiver import Inbox
from relay import Message


STREAM = ("unit", "run")


class GapWatchTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "inbox.db"
        self.inbox = Inbox(self.path)
        self.addCleanup(self.inbox.close)
        self.db = self.inbox.db

    def receive(self, seq, seen, stream=STREAM):
        msg = Message(*stream, seq, 1, "walk")
        self.assertEqual(self.inbox.accept(msg, seen), 201)
        return msg

    def check(self, now, status, tail, first, since=None, *, db=None, **kw):
        actual = inspect_gap(db if db is not None else self.db, *STREAM, now, **kw)
        self.assertEqual(actual, dict(status=status, tail=tail, next_seq=tail+1,
                                     first_available=first, waiting_since=since,
                                     age=None if since is None else now-since))

    def test_read_only_before_first_drain(self):
        schema = self.db.execute("SELECT * FROM sqlite_master").fetchall()
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=ro", uri=True)) as reader:
            self.check(0, "IDLE", 0, None, db=reader)
            self.receive(2, 10)
            self.check(10, "WAIT", 0, 2, 10, db=reader)
            self.assertFalse(reader.in_transaction)
        self.assertEqual(self.db.execute("SELECT * FROM sqlite_master").fetchall(), schema)

    def test_boundary_and_duplicate_do_not_move_first_arrival(self):
        msg = self.receive(2, 10)
        self.assertEqual(self.inbox.accept(msg, 13), 200)
        self.check(14, "WAIT", 0, 2, 10)
        self.check(15, "ALERT", 0, 2, 10)
        self.check(15, "WAIT", 0, 2, 10, threshold=6)
        self.check(16, "ALERT", 0, 2, 10, threshold=6)

    def test_earliest_evidence_can_be_highest_number(self):
        self.receive(9, 10)
        self.receive(4, 12)
        self.receive(2, 14)
        self.check(15, "ALERT", 0, 2, 10)
        self.receive(1, 16)
        self.check(16, "READY", 0, 1)
        self.assertEqual(drain(self.db, *STREAM, batch=1), [1])
        self.check(17, "READY", 1, 2)
        self.assertEqual(drain(self.db, *STREAM), [2])
        self.check(18, "ALERT", 2, 4, 10)

    def test_a_new_gap_does_not_inherit_completed_wait(self):
        self.receive(2, 2)
        self.receive(1, 25)
        self.receive(4, 26)
        self.assertEqual(drain(self.db, *STREAM), [1, 2])
        self.check(27, "WAIT", 2, 4, 26)
        self.receive(3, 31)
        self.check(31, "READY", 2, 3)
        self.assertEqual(drain(self.db, *STREAM), [3, 4])
        self.check(32, "IDLE", 4, None)

    def test_ignores_other_devices_and_sessions(self):
        for stream in (("unit", "next"), ("other", "run")):
            self.receive(1, 2, stream)
            self.assertEqual(drain(self.db, *stream), [1])
            self.receive(2, 900, stream)
        self.receive(3, 8)
        self.check(10, "WAIT", 0, 3, 8)
        self.check(13, "ALERT", 0, 3, 8)

    def test_clock_must_cover_latest_receipt_even_when_ready(self):
        self.receive(3, 10)
        self.receive(4, 17)
        with self.assertRaises(ValueError):
            inspect_gap(self.db, *STREAM, 16)
        self.assertFalse(self.db.in_transaction)
        self.receive(1, 18)
        self.receive(5, 20)
        with self.assertRaises(ValueError):
            inspect_gap(self.db, *STREAM, 19)
        self.assertFalse(self.db.in_transaction)

    def test_invalid_times_and_keys(self):
        for bad in (-1, False, 2.0, "2", None):
            with self.subTest(clock=bad), self.assertRaises(ValueError):
                inspect_gap(self.db, *STREAM, bad)
            with self.subTest(threshold=bad), self.assertRaises(ValueError):
                inspect_gap(self.db, *STREAM, 10, threshold=bad)
        for bad in ("", None, False):
            with self.subTest(device=bad), self.assertRaises(ValueError):
                inspect_gap(self.db, bad, "run", 10)
            with self.subTest(session=bad), self.assertRaises(ValueError):
                inspect_gap(self.db, "unit", bad, 10)

    def test_preserves_caller_work_on_success_and_failure(self):
        self.db.execute("BEGIN")
        self.db.execute("INSERT INTO received VALUES ('unit','run',2,1,'walk',10)")
        self.check(15, "ALERT", 0, 2, 10)
        with self.assertRaises(ValueError):
            inspect_gap(self.db, *STREAM, 9)
        self.assertTrue(self.db.in_transaction)
        self.assertEqual(len(self.inbox.rows()), 1)
        self.db.rollback()
        self.check(15, "IDLE", 0, None)

    def test_snapshot_stays_stable_across_another_writers_commit(self):
        self.assertEqual(self.db.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
        self.receive(2, 10)
        self.assertEqual(drain(self.db, *STREAM), [])
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=ro", uri=True)) as reader:
            reader.execute("BEGIN")
            self.check(16, "ALERT", 0, 2, 10, db=reader)
            self.receive(1, 17)
            self.assertEqual(drain(self.db, *STREAM), [1, 2])
            self.check(18, "ALERT", 0, 2, 10, db=reader)
            self.assertTrue(reader.in_transaction)
            reader.rollback()
            self.check(18, "IDLE", 2, None, db=reader)
            self.assertFalse(reader.in_transaction)

    def test_first_drain_races_with_initial_read(self):
        self.db.execute("PRAGMA journal_mode=WAL")
        self.receive(1, 8)
        self.receive(3, 10)
        # Commit on another connection just before the reader's first SELECT
        # executes. The snapshot must use the newly created projection.
        committed = []
        with closing(sqlite3.connect(self.path)) as reader:
            def advance(sql):
                if not committed and "SELECT" in sql.upper():
                    committed.append(drain(self.db, *STREAM))
            reader.set_trace_callback(advance)
            self.check(17, "ALERT", 1, 3, 10, db=reader)
            self.assertEqual(committed, [[1]])
            self.assertFalse(reader.in_transaction)

    def test_sparse_stream_never_advances_on_timeout(self):
        self.receive(1, 10)
        far = 2**63-1
        self.receive(far, 11)
        self.assertEqual(drain(self.db, *STREAM), [1])
        source = self.inbox.rows()
        writes = self.db.total_changes
        self.check(500, "ALERT", 1, far, 11)
        self.check(9000, "ALERT", 1, far, 11)
        self.assertEqual(self.db.total_changes, writes)
        self.assertEqual(self.inbox.rows(), source)
        self.assertEqual(drain(self.db, *STREAM), [])


if __name__ == "__main__":
    unittest.main()
