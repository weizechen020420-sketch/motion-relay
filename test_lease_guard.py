"""Exercise the optional SQLite guard using independent old and new clients."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from lease_guard import GuardError, set_guard
from leased_outbox import LeasedOutbox
from outbox import Outbox


class LeaseGuardTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "queue.db"
        # Keep the old connection open across the entire migration.
        self.old = self.open(Outbox)
        self.worker = self.open(LeasedOutbox)
        self.db = self.worker.db

    def open(self, cls, **kwargs):
        box = cls(self.path, **kwargs)
        self.addCleanup(box.close)
        return box

    def definition(self):
        return self.old.db.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND name='motion_relay_guard'"
        ).fetchone()

    def test_preview_apply_reopen_and_remove(self):
        row = self.old.enqueue("review", 2)
        for desired in (True, False):
            previous = self.definition()
            expected = dict(enabled=desired, changed=True, pending=1, leases=0)
            self.assertEqual(set_guard(self.db, desired, dry_run=True), expected)
            self.assertFalse(self.db.in_transaction)
            self.assertEqual(self.definition(), previous)
            self.assertEqual(set_guard(self.db, desired), expected)
            self.assertEqual(self.definition() is not None, desired)
            with closing(sqlite3.connect(self.path)) as check:
                self.assertEqual(set_guard(check, desired), dict(expected, changed=False))
            self.assertEqual(self.old.pending(), [row])
            self.assertEqual(self.old.next_seq(), 2)
        self.assertTrue(self.old.ack(row, 201))

    def test_prepared_legacy_ack_is_blocked_until_valid_handoff(self):
        # Warm the old connection's statement cache before installing the guard.
        self.assertTrue(self.old.ack(self.old.enqueue("walk", 0), 201))
        event = self.old.enqueue("walk", 1)
        ticket = self.worker.claim("first", 1, 5)
        self.assertEqual(set_guard(self.db, True),
                         dict(enabled=True, changed=True, pending=1, leases=1))
        with self.assertRaisesRegex(sqlite3.IntegrityError, "leased event"):
            self.old.ack(event, 201)
        self.assertFalse(self.worker.complete(ticket, 200, 6))
        with self.assertRaisesRegex(sqlite3.IntegrityError, "leased event"):
            self.old.ack(event, 200)
        backup = self.open(LeasedOutbox)
        replacement = backup.claim("second", 6, 3)
        self.assertEqual(replacement.generation, ticket.generation + 1)
        self.assertEqual(replacement.message, event)
        self.assertFalse(self.worker.complete(ticket, 201, 7))
        self.assertTrue(backup.complete(replacement, 200, 7))
        self.assertEqual(self.old.pending(), [])
        self.assertEqual(self.old.next_seq(), 3)

    def test_downgrade_refuses_any_stream_even_after_expiry(self):
        set_guard(self.db, True)
        peer = self.open(LeasedOutbox, session="other")
        msg = peer.enqueue("walk", 0)
        claim = peer.claim("sender", 0, 1)
        self.assertFalse(peer.complete(claim, 201, 1))
        for preview in (True, False):
            with self.assertRaises(GuardError):
                set_guard(self.db, False, dry_run=preview)
            self.assertFalse(self.db.in_transaction)
            self.assertIsNotNone(self.definition())
            self.assertEqual(peer.pending(), [msg])
        self.assertTrue(peer.complete(peer.claim("other", 1, 3), 200, 2))
        self.assertTrue(set_guard(self.db, False)["changed"])

    def test_key_includes_device_session_and_sequence(self):
        set_guard(self.db, True)
        first = self.old.enqueue("walk", 0)
        ticket = self.worker.claim("alpha", 0, 5)
        for other in (self.open(Outbox, device="peer"),
                      self.open(Outbox, session="other"), self.old):
            self.assertTrue(other.ack(other.enqueue("walk", 0), 201))
        self.assertEqual(self.old.pending(), [first])
        self.assertTrue(self.worker.complete(ticket, 201, 1))

    def test_old_ack_can_orphan_a_lease_before_installation(self):
        row = self.old.enqueue("walk", 0)
        self.worker.claim("alpha", 1, 4)
        self.assertTrue(self.old.ack(row, 200))
        for preview in (True, False):
            with self.assertRaises(GuardError):
                set_guard(self.db, True, dry_run=preview)
            self.assertFalse(self.db.in_transaction)
            self.assertIsNone(self.definition())
            self.assertEqual(self.db.execute("SELECT seq FROM outbox_leases").fetchall(), [(1,)])

    def test_reject_foreign_trigger_without_replacing_or_dropping_it(self):
        self.db.execute("""CREATE TRIGGER motion_relay_guard BEFORE DELETE ON outbox_pending
                         BEGIN SELECT 1; END""")
        original = self.definition()
        for enabled in (True, False):
            with self.assertRaises(GuardError):
                set_guard(self.db, enabled)
            self.assertEqual(self.definition(), original)
            self.assertFalse(self.db.in_transaction)

    def test_incompatible_schema_is_not_repaired_in_place(self):
        for table, replacement in (
            ("outbox_leases", None),
            ("outbox_pending", "CREATE VIEW outbox_pending AS SELECT 1 AS seq"),
            ("outbox_streams", """CREATE TABLE outbox_streams(
                device TEXT NOT NULL, session TEXT NOT NULL, last_seq INTEGER NOT NULL,
                PRIMARY KEY(session, device))"""),
            ("outbox_pending", """CREATE TABLE outbox_pending(
                device TEXT NOT NULL, session TEXT NOT NULL, seq INTEGER NOT NULL,
                at INTEGER NOT NULL, label INTEGER NOT NULL, PRIMARY KEY(device, session, seq))"""),
        ):
            with self.subTest(table=table, replacement=replacement), closing(LeasedOutbox(":memory:")) as box:
                box.db.execute("DROP TABLE " + table)
                if replacement:
                    box.db.execute(replacement)
                original = box.db.execute("SELECT * FROM sqlite_master").fetchall()
                with self.assertRaises(GuardError):
                    set_guard(box.db, True)
                self.assertEqual(box.db.execute("SELECT * FROM sqlite_master").fetchall(), original)
                self.assertFalse(box.db.in_transaction)

    def test_downgrade_preview_is_not_a_reservation(self):
        self.old.enqueue("walk", 0)
        set_guard(self.db, True)
        self.assertTrue(set_guard(self.db, False, dry_run=True)["changed"])
        other = self.open(LeasedOutbox)
        ticket = other.claim("second", 1, 3)
        with self.assertRaises(GuardError):
            set_guard(self.db, False)
        self.assertIsNotNone(self.definition())
        self.assertTrue(other.complete(ticket, 201, 2))

    def test_reject_shadowed_table(self):
        self.db.execute("CREATE TEMP TABLE OUTBOX_PENDING AS SELECT * FROM main.outbox_pending")
        with self.assertRaises(GuardError):
            set_guard(self.db, True)
        self.assertFalse(self.db.in_transaction)
        self.assertIsNone(self.definition())

    def test_caller_transaction_keeps_its_uncommitted_work(self):
        self.db.execute("BEGIN")
        self.db.execute("INSERT INTO outbox_streams VALUES ('demo','run',21)")
        with self.assertRaises(GuardError):
            set_guard(self.db, True)
        self.assertTrue(self.db.in_transaction)
        self.assertEqual(self.db.execute("SELECT last_seq FROM outbox_streams").fetchall(), [(21,)])
        self.assertEqual(self.old.db.execute("SELECT last_seq FROM outbox_streams").fetchall(), [])
        self.db.rollback()
        self.assertIsNone(self.definition())

    def test_busy_writer_blocks_migration_without_side_effects(self):
        self.db.execute("PRAGMA busy_timeout=0")
        self.old.db.execute("BEGIN IMMEDIATE")
        try:
            with self.assertRaises((sqlite3.OperationalError, GuardError)):
                set_guard(self.db, True)
            self.assertFalse(self.db.in_transaction)
            self.assertIsNone(self.definition())
        finally:
            self.old.db.rollback()
        self.assertTrue(set_guard(self.db, True)["changed"])

    def test_commit_failure_rolls_back_schema_change(self):
        def interrupt_commit(op, name, *rest):
            if op == sqlite3.SQLITE_TRANSACTION and name == "COMMIT":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        for enabled in (True, False):
            original = self.definition()
            self.db.set_authorizer(interrupt_commit)
            try:
                with self.assertRaises((sqlite3.DatabaseError, GuardError)):
                    set_guard(self.db, enabled)
            finally:
                self.db.set_authorizer(None)
            self.assertFalse(self.db.in_transaction)
            self.assertEqual(self.definition(), original)
            self.assertTrue(set_guard(self.db, enabled)["changed"])


if __name__ == "__main__":
    unittest.main()
