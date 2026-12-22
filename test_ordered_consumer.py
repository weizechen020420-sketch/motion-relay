"""Independent checks on synthetic streams and real SQLite transactions."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from ordered_consumer import drain
from receiver import Inbox
from relay import Message


STREAM = ("unit", "run")


def timeline(db):
    return db.execute("""SELECT device, session, seq, at, label, first_seen
                         FROM ordered_events ORDER BY device, session, seq""").fetchall()


class OrderedConsumerTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "receiver.db"
        self.inbox = Inbox(self.path)
        self.addCleanup(self.inbox.close)
        self.db = self.inbox.db

    def receive(self, seq, stream=STREAM, seen=10):
        label = "standup_chair" if seq == 1 else "walk"
        msg = Message(*stream, seq, 7, label)
        self.assertEqual(self.inbox.accept(msg, seen), 201)
        return msg

    def test_out_of_order_then_replay_across_connections(self):
        second = self.receive(2, seen=11)
        self.assertEqual(drain(self.db, *STREAM), [])
        self.assertEqual(timeline(self.db), [])
        self.receive(1, seen=15)
        original = self.inbox.rows()
        self.assertEqual([r[-1] for r in original], [15, 11])
        with closing(sqlite3.connect(self.path)) as peer:
            self.assertEqual(drain(peer, *STREAM), [1, 2])
        self.assertEqual(self.inbox.accept(second, 21), 200)
        self.assertEqual(drain(self.db, *STREAM), [])
        self.assertEqual(timeline(self.db), original)
        self.assertEqual(self.inbox.rows(), original)

    def test_gap_in_middle_and_distant_future(self):
        for seq in (1, 4, 3, 50000000):
            self.receive(seq)
        self.assertEqual(drain(self.db, *STREAM), [1])
        self.assertEqual(drain(self.db, *STREAM), [])
        self.receive(2)
        self.assertEqual(drain(self.db, *STREAM, batch=2), [2, 3])
        self.assertEqual(drain(self.db, *STREAM, batch=1000), [4])
        self.assertEqual(drain(self.db, *STREAM), [])
        self.assertEqual(timeline(self.db), self.inbox.rows()[:4])

    def test_blocked_session_does_not_block_other_streams(self):
        self.receive(2)
        for other in (("peer", "run"), ("unit", "new")):
            self.receive(1, other)
            self.assertEqual(drain(self.db, *other), [1])
            self.assertEqual(drain(self.db, *STREAM), [])
        self.receive(1)
        self.assertEqual(drain(self.db, *STREAM), [1, 2])
        self.assertEqual(timeline(self.db), self.inbox.rows())

    def test_limits_reject_boolean_and_noninteger_inputs(self):
        self.receive(1)
        for invalid in (0, -1, 1001, True, 1.0, "1", None):
            with self.subTest(batch=invalid), self.assertRaises(ValueError):
                drain(self.db, *STREAM, batch=invalid)
            self.assertFalse(self.db.in_transaction)
        self.assertEqual(drain(self.db, *STREAM, batch=1), [1])

    def test_guards_prevent_gap_and_edits_after_first_commit(self):
        self.receive(1)
        self.assertEqual(drain(self.db, *STREAM), [1])
        for statement in (
            "INSERT INTO ordered_events VALUES ('unit','run',3,7,'walk',15)",
            "UPDATE ordered_events SET first_seen=21 WHERE seq=1",
            "DELETE FROM ordered_events WHERE seq=1",
        ):
            with self.subTest(statement=statement), self.assertRaises(sqlite3.IntegrityError):
                with self.db:
                    self.db.execute(statement)
            self.assertEqual(timeline(self.db), self.inbox.rows())

    def test_commit_error_does_not_advance_watermark(self):
        self.receive(1)
        self.assertEqual(drain(self.db, *STREAM), [1])
        self.receive(2)

        def deny_commit(action, name, *_):
            if action == sqlite3.SQLITE_TRANSACTION and name == "COMMIT":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        self.db.set_authorizer(deny_commit)
        try:
            with self.assertRaises(sqlite3.DatabaseError):
                drain(self.db, *STREAM)
        finally:
            self.db.set_authorizer(None)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(timeline(self.db), self.inbox.rows()[:1])
        self.assertEqual(drain(self.db, *STREAM), [2])

    def test_outer_transaction_is_not_committed_or_rolled_back(self):
        self.receive(1)
        self.db.execute("BEGIN")
        self.db.execute("CREATE TABLE caller_work(value INTEGER)")
        with self.assertRaises(RuntimeError):
            drain(self.db, *STREAM)
        self.assertTrue(self.db.in_transaction)
        self.assertEqual(self.db.execute("SELECT * FROM caller_work").fetchall(), [])
        self.db.rollback()
        self.assertEqual(drain(self.db, *STREAM), [1])

    def test_contending_workers_commit_disjoint_batches(self):
        for seq in (3, 1, 4, 2):
            self.receive(seq)
        ready = Barrier(2, timeout=5)

        def worker():
            with closing(sqlite3.connect(self.path)) as peer:
                ready.wait()
                return drain(peer, *STREAM, batch=2)

        with ThreadPoolExecutor(max_workers=2) as pool:
            tasks = [pool.submit(worker) for _ in range(2)]
            self.assertCountEqual([task.result(timeout=10) for task in tasks],
                                  [[1, 2], [3, 4]])
        self.assertEqual(drain(self.db, *STREAM), [])
        self.assertEqual(timeline(self.db), self.inbox.rows())

    def test_busy_writer_leaves_pending_work_intact(self):
        self.receive(1)
        self.db.execute("PRAGMA busy_timeout=0")
        with closing(sqlite3.connect(self.path)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            with self.assertRaises(sqlite3.OperationalError):
                drain(self.db, *STREAM)
            self.assertFalse(self.db.in_transaction)
            self.assertTrue(writer.in_transaction)
        self.assertEqual(drain(self.db, *STREAM), [1])

    def test_sqlite_abort_rolls_back_entire_batch(self):
        self.assertEqual(drain(self.db, *STREAM), [])
        for seq in (1, 2, 3):
            self.receive(seq)
        self.db.execute("""CREATE TEMP TRIGGER injected AFTER INSERT ON ordered_events
                           WHEN NEW.seq=2 BEGIN SELECT RAISE(ABORT,'inject'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "inject"):
            drain(self.db, *STREAM)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(timeline(self.db), [])
        self.db.execute("DROP TRIGGER injected")
        self.assertEqual(drain(self.db, *STREAM), [1, 2, 3])

    def test_process_dies_after_two_inserts_before_commit(self):
        for seq in (1, 2, 3, 4):
            self.receive(seq)
        original = self.inbox.rows()
        self.assertEqual(drain(self.db, *STREAM, batch=1), [1])
        # This trigger lives only in the child. It bypasses Python cleanup.
        child = """
import os, sqlite3, sys
from ordered_consumer import drain
db = sqlite3.connect(sys.argv[1])
db.create_function("terminate_worker", 0, lambda: os._exit(78))
db.execute('''CREATE TEMP TRIGGER injected AFTER INSERT ON ordered_events
              WHEN NEW.seq=3 BEGIN SELECT terminate_worker(); END''')
drain(db, *sys.argv[2:4])
"""
        result = subprocess.run([sys.executable, "-B", "-c", child, str(self.path), *STREAM],
                                cwd=Path(__file__).resolve().parent, capture_output=True,
                                text=True, timeout=10)
        self.assertEqual(result.returncode, 78, result.stderr)
        with closing(sqlite3.connect(self.path)) as restart:
            self.assertEqual(restart.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(timeline(restart), original[:1])
            self.assertEqual(drain(restart, *STREAM), [2, 3, 4])
        self.assertEqual(drain(self.db, *STREAM), [])
        self.assertEqual(timeline(self.db), original)
        self.assertEqual(self.inbox.rows(), original)


if __name__ == "__main__":
    unittest.main()
