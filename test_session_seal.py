"""Exercise durable final sequence numbers against actual SQLite senders."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from leased_outbox import LeasedOutbox
from outbox import Outbox
from session_seal import seal


STREAM = ("unit", "run")


def expected(n):
    return dict(device="unit", session="run", final_seq=n)


class SessionSealTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"sender.db"
        self.box = Outbox(self.path)
        self.addCleanup(self.box.close)
        self.db = self.box.db

    def test_conflicting_trigger_cannot_silently_disable_guard(self):
        self.box.enqueue("walk", 1)
        self.db.execute("""CREATE TRIGGER seal_outbox_streams_update
            BEFORE UPDATE ON outbox_streams BEGIN SELECT 1; END""")
        with self.assertRaises(ValueError):
            seal(self.db, *STREAM)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.box.enqueue("walk", 2).seq, 2)

    def test_temporary_name_collision_blocks_migration(self):
        self.box.enqueue("walk", 1)
        self.db.execute("CREATE TEMP TABLE session_seals(dummy INTEGER)")
        with self.assertRaises(ValueError):
            seal(self.db, *STREAM)
        self.assertIsNone(self.db.execute("SELECT 1 FROM main.sqlite_master WHERE name='session_seals'").fetchone())

    def test_unallocated_and_invalid_streams(self):
        for bad in ("", None, True, "x y", "A", "a"*33):
            for stream in ((bad, "run"), ("unit", bad)):
                with self.subTest(stream=stream), self.assertRaises(ValueError):
                    seal(self.db, *stream)
                self.assertFalse(self.db.in_transaction)
        with self.assertRaises(ValueError):
            seal(self.db, *STREAM)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.box.enqueue("walk", 7).seq, 1)

    def test_empty_after_ack_retains_allocated_count(self):
        for t in (1, 2, 3):
            self.assertTrue(self.box.ack(self.box.enqueue("walk", t), 201))
        self.assertEqual(self.box.pending(), [])
        self.assertEqual(seal(self.db, *STREAM), expected(3))
        self.assertEqual(seal(self.db, *STREAM), expected(3))
        with self.assertRaises(sqlite3.IntegrityError):
            self.box.enqueue("walk", 4)
        self.assertEqual(self.box.next_seq(), 4)
        self.assertEqual(self.box.pending(), [])

    def test_preexisting_connection_and_other_streams(self):
        event = self.box.enqueue("walk", 1)
        with closing(Outbox(self.path)) as older:
            self.assertEqual(older.next_seq(), 2)
            self.assertEqual(seal(self.db, *STREAM), expected(1))
            with self.assertRaises(sqlite3.IntegrityError):
                older.enqueue("walk", 2)
            self.assertEqual(older.pending(), [event])
            self.assertTrue(older.ack(event, 200))
        for stream in (("unit", "other"), ("other", "run")):
            with closing(Outbox(self.path, *stream)) as peer:
                self.assertEqual(peer.enqueue("walk", 3).seq, 1)
                self.assertEqual(peer.enqueue("walk", 4).seq, 2)
        self.assertEqual(seal(self.db, *STREAM), expected(1))

    def test_lease_retry_completes_after_sealing(self):
        with closing(LeasedOutbox(self.path)) as sender:
            event = sender.enqueue("walk", 1)
            first = sender.claim("east", 2, 5)
            self.assertEqual(seal(self.db, *STREAM), expected(1))
            self.assertFalse(sender.complete(first, 503, 3))
        with closing(LeasedOutbox(self.path)) as backup:
            with self.assertRaises(sqlite3.IntegrityError):
                backup.enqueue("walk", 6)
            second = backup.claim("west", 7, 5)
            self.assertEqual(second.message, event)
            self.assertFalse(backup.complete(first, 201, 8))
            self.assertTrue(backup.complete(second, 200, 8))
            self.assertEqual(backup.pending(), [])
            self.assertEqual(seal(backup.db, *STREAM), expected(1))

    def test_process_exits_immediately_after_sealing(self):
        event = self.box.enqueue("walk", 1)
        self.box.close()
        child = """
import os, sqlite3, sys
from session_seal import seal
db = sqlite3.connect(sys.argv[1])
result = seal(db, 'unit', 'run')
os._exit(71 if result['final_seq'] == 1 else 72)
"""
        run = subprocess.run([sys.executable, "-B", "-c", child, str(self.path)],
                             cwd=Path(__file__).resolve().parent, timeout=10,
                             capture_output=True, text=True)
        self.assertEqual(run.returncode, 71, run.stderr)
        with closing(Outbox(self.path)) as restarted:
            with self.assertRaises(sqlite3.IntegrityError):
                restarted.enqueue("walk", 2)
            self.assertEqual(restarted.pending(), [event])
            self.assertEqual(seal(restarted.db, *STREAM), expected(1))

    def test_caller_transaction_survives_rejection(self):
        self.box.enqueue("walk", 1)
        self.db.execute("BEGIN")
        self.db.execute("CREATE TABLE caller_work(a INTEGER)")
        with self.assertRaises(RuntimeError):
            seal(self.db, *STREAM)
        self.assertTrue(self.db.in_transaction)
        self.assertEqual(self.db.execute("SELECT * FROM caller_work").fetchall(), [])
        self.db.rollback()
        self.assertEqual(self.box.enqueue("walk", 2).seq, 2)

    def test_rejected_commit_rolls_back_first_seal_and_guards(self):
        self.box.enqueue("walk", 1)
        before = self.db.execute("SELECT * FROM sqlite_master").fetchall()

        def auth(action, name, *_):
            if action == sqlite3.SQLITE_TRANSACTION and name == "COMMIT":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        self.db.set_authorizer(auth)
        try:
            with self.assertRaises(sqlite3.DatabaseError):
                seal(self.db, *STREAM)
        finally:
            self.db.set_authorizer(None)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(self.db.execute("SELECT * FROM sqlite_master").fetchall(), before)
        self.assertEqual(self.box.enqueue("walk", 2).seq, 2)
        self.assertEqual(seal(self.db, *STREAM), expected(2))

    def test_two_sealers_race_one_writer(self):
        self.box.enqueue("walk", 1)
        gate = Barrier(3, timeout=5)

        def compete(writer):
            with closing(Outbox(self.path)) as peer:
                gate.wait()
                if not writer:
                    return seal(peer.db, *STREAM)
                try:
                    return peer.enqueue("walk", 2).seq
                except sqlite3.IntegrityError:
                    return None

        with ThreadPoolExecutor(max_workers=3) as pool:
            a, b, added = pool.map(compete, (False, False, True))
        self.assertIn(added, (None, 2))
        self.assertEqual(a, b)
        self.assertEqual(a, expected(added or 1))
        self.assertEqual([m.seq for m in self.box.pending()], [1, 2] if added else [1])
        with self.assertRaises(sqlite3.IntegrityError):
            self.box.enqueue("walk", 3)

    def test_cannot_replace_or_rewind_final_counter(self):
        self.box.enqueue("walk", 1)
        self.assertEqual(seal(self.db, *STREAM), expected(1))
        for statement in (
            "UPDATE outbox_streams SET last_seq=2",
            "DELETE FROM outbox_streams",
            "INSERT OR REPLACE INTO outbox_streams VALUES('unit','run',4)",
        ):
            with self.subTest(sql=statement), self.assertRaises(sqlite3.IntegrityError):
                with self.db:
                    self.db.execute(statement)
            self.assertEqual(self.box.next_seq(), 2)


if __name__ == "__main__":
    unittest.main()
