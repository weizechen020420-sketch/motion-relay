"""Black-box comparisons of two static databases, including false all-clears."""
from collections import Counter
from contextlib import closing
from dataclasses import replace
from itertools import product
from pathlib import Path
from random import Random
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from outbox import Outbox
from receiver import Inbox
from reconcile import reconcile


class ReconcileTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.sender = self.root / "private sender #?%.sqlite"
        self.receiver = self.root / "private inbox #?%.sqlite"
        self.box = Outbox(self.sender, device="device_secret", session="run_secret")
        self.addCleanup(self.box.close)
        self.inbox = Inbox(self.receiver)
        self.addCleanup(self.inbox.close)

    def check(self, verdict, issued, stored, confirmed=0, awaiting_ack=0,
              unsent=0, missing=0, conflict=0, unexpected=0):
        actual = reconcile(self.sender, self.receiver)
        expected = dict(issued=issued, stored=stored, confirmed=confirmed,
                        awaiting_ack=awaiting_ack, unsent=unsent, missing=missing,
                        conflict=conflict, unexpected=unexpected, verdict=verdict)
        self.assertEqual(actual, expected)
        for key in expected.keys() - {"verdict"}:
            self.assertIs(type(actual[key]), int)
        self.assertEqual(issued, confirmed + awaiting_ack + unsent + missing + conflict)
        self.assertEqual(stored, confirmed + awaiting_ack + conflict + unexpected)

    def invalid(self, sender, receiver):
        with self.assertRaises(ValueError) as error:
            reconcile(sender, receiver)
        for secret in (str(self.root), "private", "device_secret", "run_secret", "climb_stairs"):
            self.assertNotIn(secret, str(error.exception))

    def test_ack_loss_retry_and_final_clear(self):
        self.check("EMPTY", 0, 0)
        event = self.box.enqueue("climb_stairs", 10)
        self.check("PENDING", 1, 0, unsent=1)
        self.assertEqual(self.inbox.accept(event, 12), 201)
        self.check("PENDING", 1, 1, awaiting_ack=1)
        self.assertEqual(self.inbox.accept(event, 15), 200)
        self.assertEqual(self.inbox.rows()[0][-1], 12)
        self.assertTrue(self.box.ack(event, 200))
        self.check("MATCHED", 1, 1, confirmed=1)

    def test_empty_queue_equal_totals_but_wrong_sequence(self):
        first, second = (self.box.enqueue("walk", t) for t in (5, 6))
        for msg in (first, second):
            self.assertTrue(self.box.ack(msg, 201))
        self.inbox.accept(first, 12)
        self.inbox.accept(replace(second, seq=3), 12)
        self.assertEqual(self.box.pending(), [])
        self.check("INVESTIGATE", 2, 2, confirmed=1, missing=1, unexpected=1)

    def test_device_and_session_are_both_required(self):
        row = self.box.enqueue("walk", 2)
        self.inbox.accept(replace(row, device="peer"), 3)
        self.inbox.accept(replace(row, session="other"), 3)
        self.check("INVESTIGATE", 1, 2, unsent=1, unexpected=2)

    def test_inbox_only_stream_cannot_report_empty(self):
        self.inbox.db.execute("INSERT INTO received VALUES ('old','run',1,0,'walk',1)")
        self.inbox.db.commit()
        self.check("INVESTIGATE", 0, 1, unexpected=1)

    def test_payload_conflicts_and_first_seen_semantics(self):
        a, b, c = (self.box.enqueue("walk", t) for t in (1, 2, 3))
        self.inbox.accept(replace(a, label="review"), 100)
        self.inbox.accept(replace(b, at=1), 100)
        self.inbox.accept(c, 100)
        self.check("INVESTIGATE", 3, 3, conflict=2, awaiting_ack=1)

    def test_independent_generated_oracle(self):
        # Choose a fate before inserting each event. No SQL joins or gap
        # arithmetic are used to derive the expected per-category counts.
        rng = Random(88)
        fates = ["confirmed", "awaiting_ack", "unsent", "missing", "conflict"]
        expected = Counter()
        for device, session in product(("east", "west"), ("day", "night")):
            with closing(Outbox(self.sender, device=device, session=session)) as stream:
                for tick in range(19):
                    fate = rng.choice(fates)
                    expected[fate] += 1
                    event = stream.enqueue("walk", tick)
                    if fate in ("confirmed", "awaiting_ack"):
                        self.inbox.accept(event, tick + 3)
                    elif fate == "conflict":
                        self.inbox.accept(replace(event, label="review"), tick + 3)
                    if fate in ("confirmed", "missing"):
                        self.assertTrue(stream.ack(event, 201))
        self.assertEqual(set(expected), set(fates))
        self.check("INVESTIGATE", 76, len(self.inbox.rows()), **expected)

    def test_sparse_ranges_exceeding_signed_sum(self):
        limit = 2**63 - 1
        with self.box.db:
            self.box.db.executemany("INSERT INTO outbox_streams VALUES (?, 'run', ?)",
                                    [("east", limit), ("west", limit)])
        with self.inbox.db:
            self.inbox.db.execute("INSERT INTO received VALUES ('east','run',?,0,'walk',1)",
                                  (limit,))
        self.check("INVESTIGATE", limit * 2, 1, confirmed=1, missing=limit * 2 - 1)

    def test_invalid_pending_without_stream_or_beyond_counter(self):
        self.box.enqueue("climb_stairs", 0)
        with self.box.db:
            self.box.db.execute("UPDATE outbox_pending SET seq=2")
        self.invalid(self.sender, self.receiver)
        with self.box.db:
            self.box.db.execute("DELETE FROM outbox_streams")
        self.invalid(self.sender, self.receiver)

    def test_missing_or_wrong_input_is_not_created_or_reported_as_empty(self):
        missing = self.root / "private absent.db"
        self.invalid(self.sender, missing)
        self.invalid(missing, self.receiver)
        self.assertFalse(missing.exists())
        self.invalid(self.receiver, self.sender)
        broken = self.root / "private corrupt.db"
        broken.write_bytes(b"This is not a database")
        self.invalid(self.sender, broken)

    def test_invalid_receiver_key_and_time(self):
        event = self.box.enqueue("walk", 7)
        self.inbox.accept(event, 8)
        with self.inbox.db:
            self.inbox.db.execute("UPDATE received SET first_seen=6")
        self.invalid(self.sender, self.receiver)
        with self.inbox.db:
            self.inbox.db.execute("DROP TABLE received")
            self.inbox.db.execute("""CREATE TABLE received(
                device TEXT NOT NULL, session TEXT NOT NULL, seq INTEGER NOT NULL,
                at INTEGER NOT NULL, label TEXT NOT NULL, first_seen INTEGER NOT NULL,
                PRIMARY KEY (device, seq))""")
        self.invalid(self.sender, self.receiver)

    def test_reads_do_not_mutate_either_store(self):
        event = self.box.enqueue("climb_stairs", 0)
        self.inbox.accept(event, 1)

        def capture():
            return (self.sender.read_bytes(), self.receiver.read_bytes(),
                    self.box.db.execute("PRAGMA data_version").fetchone(),
                    self.inbox.db.execute("PRAGMA data_version").fetchone())

        original = capture()
        for _ in range(2):
            self.check("PENDING", 1, 1, awaiting_ack=1)
        self.assertEqual(original, capture())
        self.assertEqual(self.box.pending(), [event])


if __name__ == "__main__":
    unittest.main()
