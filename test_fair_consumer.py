"""Check fair consumption against synthetic Inbox data and independent schedules."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from itertools import zip_longest
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from fair_consumer import drain_fair
from ordered_consumer import drain
from receiver import Inbox
from relay import Message


A = ("unit", "alpha")
B = ("unit", "bravo")
C = ("watch", "alpha")
STREAMS = (C, B, A)


def rounds(*queues):
    """Interleave known ready prefixes in key order, independent of batch cuts."""
    return [event for turn in zip_longest(*queues) for event in turn if event]


class FairConsumerTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "inbox.sqlite"
        self.reopen()
        self.seen = 100

    def reopen(self):
        self.inbox = Inbox(self.path)
        self.addCleanup(self.inbox.close)
        self.db = self.inbox.db

    def receive(self, stream, *numbers):
        for seq in numbers:
            self.seen += 1
            msg = Message(*stream, seq, seq % 7, "walk" if seq % 2 else "review")
            self.assertEqual(self.inbox.accept(msg, self.seen), 201)

    def events(self):
        return self.db.execute("""
            SELECT device, session, seq, at, label, first_seen
            FROM ordered_events ORDER BY device, session, seq
        """).fetchall()

    def cursor(self):
        rows = self.db.execute("SELECT * FROM fair_cursor").fetchall()
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_uneven_queues_across_batch_cuts_and_restarts(self):
        prefixes = []
        for key, size in [(A, 11), (B, 2), (C, 5)]:
            self.receive(key, *range(size, 0, -1))
            prefixes.append([(*key, n) for n in range(1, size + 1)])
        original = self.inbox.rows()
        expected = rounds(*prefixes)
        for batch in (1, 3, 1, 4, 2, 1000):
            self.inbox.close()
            self.reopen()
            roster = [C, A, B] if batch % 2 else STREAMS
            self.assertEqual(drain_fair(self.db, roster, batch), expected[:batch])
            expected = expected[batch:]
            self.assertFalse(self.db.in_transaction)
        self.assertEqual(expected, [])
        self.assertEqual(drain_fair(self.db, STREAMS), [])
        self.assertEqual(self.events(), original)
        self.assertEqual(self.inbox.rows(), original)

    def test_gaps_at_start_and_middle_then_backfill(self):
        self.receive(A, 4, 3, 1)
        self.receive(B, 2, 3)
        self.receive(C, 2, 1)
        ready = [(*A, 1), (*C, 1), (*C, 2)]
        self.assertEqual(drain_fair(self.db, STREAMS), ready)
        self.assertEqual([row[:3] for row in self.events()], ready)
        saved = self.cursor()
        self.assertEqual(drain_fair(self.db, STREAMS), [])
        self.assertEqual(self.cursor(), saved)
        self.receive(B, 1)
        self.receive(A, 2)
        self.assertEqual(drain_fair(self.db, STREAMS),
                         [(*A, 2), (*B, 1), (*A, 3), (*B, 2), (*A, 4), (*B, 3)])
        self.assertEqual(self.events(), self.inbox.rows())

    def test_roster_change_preserves_key_even_when_absent(self):
        for key in STREAMS:
            self.receive(key, 1, 2)
        self.assertEqual(drain_fair(self.db, [B], 1), [(*B, 1)])
        saved = self.cursor()
        self.assertEqual(drain_fair(self.db, [("idle", "empty")]), [])
        self.assertEqual(self.cursor(), saved)
        self.assertEqual(drain_fair(self.db, [A, C], 2), [(*C, 1), (*A, 1)])
        self.assertEqual(drain_fair(self.db, STREAMS), [(*B, 2), (*C, 2), (*A, 2)])
        self.assertEqual(self.events(), self.inbox.rows())

    def test_single_stream_drain_shares_prefix_but_does_not_move_cursor(self):
        for key in STREAMS:
            self.receive(key, 1, 2, 3)
        self.assertEqual(drain(self.db, *A, batch=1), [1])
        self.assertEqual(drain_fair(self.db, STREAMS, 1), [(*A, 2)])
        saved = self.cursor()
        self.assertEqual(drain(self.db, *B, batch=2), [1, 2])
        self.assertEqual(self.cursor(), saved)
        self.assertEqual(drain_fair(self.db, STREAMS, 3), [(*B, 3), (*C, 1), (*A, 3)])
        self.assertEqual(drain(self.db, *C), [2, 3])
        self.assertEqual(drain_fair(self.db, STREAMS), [])
        self.assertEqual(self.events(), self.inbox.rows())

    def test_full_roster_and_default_global_limit(self):
        keys = [("unit", f"s{i:03}") for i in range(128)]
        for key in reversed(keys):
            self.receive(key, 1)
        expected = [(*key, 1) for key in keys]
        self.assertEqual(drain_fair(self.db, keys[::-1]), expected[:100])
        self.assertEqual(drain_fair(self.db, keys, 1000), expected[100:])
        self.assertEqual(self.events(), self.inbox.rows())

    def test_invalid_inputs_do_not_consume_or_move_cursor(self):
        self.receive(A, 1, 2)
        self.assertEqual(drain_fair(self.db, [A], 1), [(*A, 1)])
        state = self.events(), self.cursor()
        for roster in (None, [], (), A, {A}, iter([A]), [A, A], [list(A)], ["ab"],
                       [A, None], [("x",)], [("x", "y", "z")], [("", "y")],
                       [("x", "")], [(True, "y")], [("x", 1)], [([], "y")],
                       [("unit", f"s{i}") for i in range(129)]):
            with self.subTest(roster=roster), self.assertRaises(ValueError):
                drain_fair(self.db, roster)
            self.assertFalse(self.db.in_transaction)
        for batch in (0, -1, 1001, True, False, 1.0, "1", None):
            with self.subTest(batch=batch), self.assertRaises(ValueError):
                drain_fair(self.db, [A], batch)
            self.assertFalse(self.db.in_transaction)
        self.assertEqual((self.events(), self.cursor()), state)
        self.assertEqual(drain_fair(self.db, [A]), [(*A, 2)])

    def test_caller_transaction_is_untouched(self):
        self.receive(A, 1)
        self.db.execute("BEGIN")
        self.db.execute("CREATE TABLE caller(value INTEGER)")
        self.db.execute("INSERT INTO caller VALUES (42)")
        with self.assertRaises(RuntimeError):
            drain_fair(self.db, STREAMS)
        self.assertTrue(self.db.in_transaction)
        self.assertEqual(self.db.execute("SELECT * FROM caller").fetchall(), [(42,)])
        self.db.rollback()
        self.assertEqual(drain_fair(self.db, STREAMS), [(*A, 1)])

    def test_mid_batch_abort_rolls_back_other_stream_and_cursor(self):
        for key in STREAMS:
            self.receive(key, 1, 2)
        self.assertEqual(drain_fair(self.db, STREAMS, 1), [(*A, 1)])
        state = self.events(), self.cursor()
        self.db.execute("""
            CREATE TEMP TRIGGER fail_second AFTER INSERT ON ordered_events
            WHEN NEW.device='watch' BEGIN SELECT RAISE(ABORT, 'injected'); END
        """)
        with self.assertRaisesRegex(sqlite3.IntegrityError, "injected"):
            drain_fair(self.db, STREAMS, 2)
        self.assertFalse(self.db.in_transaction)
        self.assertEqual((self.events(), self.cursor()), state)
        self.db.execute("DROP TRIGGER fail_second")
        self.assertEqual(drain_fair(self.db, STREAMS, 2), [(*B, 1), (*C, 1)])

    def test_failed_commit_rolls_back_cursor_and_events_together(self):
        for key in STREAMS:
            self.receive(key, 1, 2)
        self.assertEqual(drain_fair(self.db, STREAMS, 1), [(*A, 1)])
        state = self.events(), self.cursor()

        def deny_commit(action, name, *_):
            if action == sqlite3.SQLITE_TRANSACTION and name == "COMMIT":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        with closing(sqlite3.connect(self.path)) as peer:
            peer.set_authorizer(deny_commit)
            with self.assertRaises(sqlite3.DatabaseError):
                drain_fair(peer, STREAMS, 2)
            self.assertFalse(peer.in_transaction)
        self.assertEqual((self.events(), self.cursor()), state)
        self.assertEqual(drain_fair(self.db, STREAMS, 2), [(*B, 1), (*C, 1)])

    def test_cursor_write_failure_cannot_leave_committed_events(self):
        for key in STREAMS:
            self.receive(key, 1, 2)
        self.assertEqual(drain_fair(self.db, STREAMS, 1), [(*A, 1)])
        state = self.events(), self.cursor()
        with closing(sqlite3.connect(self.path)) as peer:
            for action in ("INSERT", "UPDATE"):
                peer.execute(f"""
                    CREATE TEMP TRIGGER stop_{action} BEFORE {action} ON fair_cursor
                    BEGIN SELECT RAISE(ABORT, 'cursor unavailable'); END
                """)
            with self.assertRaisesRegex(sqlite3.IntegrityError, "cursor unavailable"):
                drain_fair(peer, STREAMS, 2)
            self.assertFalse(peer.in_transaction)
        self.assertEqual((self.events(), self.cursor()), state)
        self.assertEqual(drain_fair(self.db, STREAMS, 2), [(*B, 1), (*C, 1)])

    def test_writer_lock_precedes_reads_and_busy_connection_can_retry(self):
        self.receive(A, 1)
        with closing(sqlite3.connect(self.path, timeout=0)) as peer:
            trace = []
            peer.set_trace_callback(trace.append)
            self.db.execute("BEGIN IMMEDIATE")
            try:
                with self.assertRaises(sqlite3.OperationalError):
                    drain_fair(peer, STREAMS)
                self.assertFalse(peer.in_transaction)
                self.assertTrue(self.db.in_transaction)
                self.assertTrue(trace[0].strip().upper().startswith("BEGIN IMMEDIATE"))
            finally:
                self.db.rollback()
            self.assertEqual(drain_fair(peer, STREAMS), [(*A, 1)])
        self.assertEqual(self.events(), self.inbox.rows())

    def test_two_writers_return_disjoint_serial_batches(self):
        for key in STREAMS:
            self.receive(key, 3, 1, 4, 2)
        expected = [(*key, seq) for seq in range(1, 5) for key in (A, B, C)]
        gate = Barrier(2, timeout=5)

        def worker(roster):
            with closing(sqlite3.connect(self.path)) as peer:
                gate.wait()
                return drain_fair(peer, roster, 5)

        with ThreadPoolExecutor(max_workers=2) as pool:
            tasks = [pool.submit(worker, roster) for roster in (STREAMS, [B, C, A])]
            batches = [task.result(timeout=10) for task in tasks]
        # Either connection may acquire the writer lock first.
        self.assertCountEqual(batches, [expected[:5], expected[5:10]])
        self.assertEqual(drain_fair(self.db, STREAMS), expected[10:])
        self.assertEqual(self.events(), self.inbox.rows())
        self.cursor()


if __name__ == "__main__":
    unittest.main()
