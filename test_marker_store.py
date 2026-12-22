"""AI-assisted regression tests for synthetic session markers, without a network."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

import marker_store as store
from outbox import MAX_INT, Outbox
from receiver import Inbox
from session_seal import seal


KEY = ("unit", "run")
MARKER = dict(device="unit", session="run", final_seq=1)


class MarkerStoreTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.sender = Path(tmp.name) / "sender.db"
        self.receiver = Path(tmp.name) / "receiver.db"
        self.box = Outbox(self.sender)
        self.addCleanup(self.box.close)
        self.inbox = Inbox(self.receiver)
        self.addCleanup(self.inbox.close)
        self.tx, self.rx = self.box.db, self.inbox.db
        self.msg = self.box.enqueue("review", 1)

    def test_legacy_read_only_databases_need_no_upgrade(self):
        for path, read in ((self.sender, store.pending), (self.receiver, store.received)):
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                self.assertIsNone(read(db, *KEY))
                self.assertFalse(db.in_transaction)

    def test_receipt_must_match_an_existing_seal(self):
        self.assertFalse(store.confirm(self.tx, MARKER))
        self.assertEqual(seal(self.tx, *KEY), MARKER)
        for patch in (dict(session="other"), dict(device="other"), dict(final_seq=2)):
            self.assertFalse(store.confirm(self.tx, dict(MARKER, **patch)))
            self.assertEqual(store.pending(self.tx, *KEY), MARKER)
        self.assertTrue(store.confirm(self.tx, MARKER))
        self.assertTrue(store.confirm(self.tx, MARKER))
        self.assertIsNone(store.pending(self.tx, *KEY))

    def test_marker_can_arrive_before_the_event(self):
        seal(self.tx, *KEY)
        self.assertEqual(store.accept(self.rx, MARKER), 201)
        self.assertTrue(store.confirm(self.tx, MARKER))
        self.assertEqual(self.inbox.rows(), [])
        self.assertEqual(self.box.pending(), [self.msg])
        self.assertTrue(self.box.ack(self.msg, self.inbox.accept(self.msg, 2)))
        self.assertEqual(self.box.pending(), [])
        self.assertEqual(store.accept(self.rx, MARKER), 200)
        self.assertEqual(len(self.inbox.rows()), 1)
        self.assertEqual(store.received(self.rx, *KEY), MARKER)
        self.assertIsNone(store.pending(self.tx, *KEY))

    def test_same_number_on_distinct_streams(self):
        seal(self.tx, *KEY)
        for key in (("other", "run"), ("unit", "other")):
            with closing(Outbox(self.sender, *key)) as other:
                other.enqueue("review", 1)
                marker = seal(other.db, *key)
                self.assertEqual(store.accept(self.rx, marker), 201)
                self.assertTrue(store.confirm(self.tx, marker))
                self.assertIsNone(store.pending(self.tx, *key))
        self.assertIsNone(store.received(self.rx, *KEY))
        self.assertEqual(store.pending(self.tx, *KEY), MARKER)

    def test_exact_schema_and_integer_limits(self):
        seal(self.tx, *KEY)
        bad = [None, [], {}, dict(MARKER, seq=1), dict(MARKER, device="a"*33),
               dict(MARKER, session="A"), dict(MARKER, device="unit\n"),
               dict(MARKER, session=None)]
        bad.extend(dict(MARKER, final_seq=n) for n in (True, 1.0, "1", 0, -1, MAX_INT+1))
        for marker in bad:
            with self.subTest(marker=marker):
                self.assertRaises(ValueError, store.validate, marker)
                self.assertRaises(ValueError, store.accept, self.rx, marker)
                self.assertRaises(ValueError, store.confirm, self.tx, marker)
        self.assertIsNone(store.received(self.rx, *KEY))
        self.assertEqual(store.pending(self.tx, *KEY), MARKER)
        limit = dict(MARKER, device="a"*32, final_seq=MAX_INT)
        self.assertEqual(store.accept(self.rx, limit), 201)
        self.assertEqual(store.received(self.rx, limit["device"], "run"), limit)

    def test_competing_writers_cannot_replace_the_winner(self):
        gate = Barrier(2, timeout=5)

        def write(marker):
            with closing(sqlite3.connect(self.receiver)) as db:
                gate.wait()
                return store.accept(db, marker)

        choices = [MARKER, dict(MARKER, final_seq=2)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(write, choices))
        self.assertCountEqual(results, [201, 409])
        winner = choices[results.index(201)]
        self.assertEqual(store.accept(self.rx, choices[results.index(409)]), 409)
        self.assertEqual(store.accept(self.rx, winner), 200)
        self.assertEqual(store.received(self.rx, *KEY), winner)
        self.assertEqual(self.rx.execute("SELECT COUNT(*) FROM received_markers").fetchone(), (1,))

    def test_preserve_callers_transaction(self):
        seal(self.tx, *KEY)
        for db, write in ((self.rx, store.accept), (self.tx, store.confirm)):
            db.execute("BEGIN")
            db.execute("CREATE TABLE caller_work(x)")
            self.assertRaises(RuntimeError, write, db, MARKER)
            self.assertTrue(db.in_transaction)
            self.assertEqual(db.execute("SELECT * FROM caller_work").fetchall(), [])
            db.rollback()

    def test_commit_failure_rolls_back_both_stores(self):
        def deny_commit(action, name, *_):
            if action == sqlite3.SQLITE_TRANSACTION and name == "COMMIT":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        seal(self.tx, *KEY)
        for db, write in ((self.rx, store.accept), (self.tx, store.confirm)):
            trace = []
            db.set_trace_callback(trace.append)
            db.set_authorizer(deny_commit)
            try:
                self.assertRaises(sqlite3.DatabaseError, write, db, MARKER)
            finally:
                db.set_authorizer(lambda *_: sqlite3.SQLITE_OK)
                db.set_trace_callback(None)
            self.assertIn("BEGIN IMMEDIATE", trace)
            self.assertFalse(db.in_transaction)
        self.assertIsNone(store.received(self.rx, *KEY))
        self.assertEqual(store.pending(self.tx, *KEY), MARKER)
        self.assertEqual(store.accept(self.rx, MARKER), 201)
        self.assertTrue(store.confirm(self.tx, MARKER))

    def test_abrupt_exit_after_each_commit(self):
        # Exit before the receipt reaches the sender, then after recording it.
        seal(self.tx, *KEY)
        script = """
import os, sqlite3, sys
import marker_store as store
tx, rx = map(sqlite3.connect, sys.argv[1:3])
marker = store.pending(tx, 'unit', 'run')
status = store.accept(rx, marker)
if status == 201:
    os._exit(71)
if status == 200 and store.confirm(tx, marker):
    os._exit(72)
"""
        for expected, pending in ((71, MARKER), (72, None)):
            child = subprocess.run([sys.executable, "-B", "-c", script, str(self.sender),
                                    str(self.receiver)], cwd=Path(__file__).resolve().parent,
                                   capture_output=True, text=True, timeout=10)
            self.assertEqual(child.returncode, expected, child.stderr)
            self.assertEqual(store.pending(self.tx, *KEY), pending)
            self.assertEqual(store.received(self.rx, *KEY), MARKER)
            self.assertEqual(self.box.pending(), [self.msg])


if __name__ == "__main__":
    unittest.main()
