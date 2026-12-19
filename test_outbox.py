"""Check sender persistence, including abrupt exits inside real SQLite transactions."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from http import HTTPStatus
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from outbox import Outbox
import relay


# Exit in a TEMP trigger after the SQL change, before the transaction can commit.
# The trigger and callback exist only in the child process.
CRASH = """
import os, sys
from outbox import Outbox
box = Outbox(sys.argv[1])
action = sys.argv[2]
box.db.create_function('stop_now', 0, lambda: os._exit(87))
box.db.execute(f'''CREATE TEMP TRIGGER crash AFTER {action} ON outbox_pending
    BEGIN SELECT stop_now(); END''')
if action == 'INSERT':
    box.enqueue('review', 1)
else:
    box.ack(box.pending()[0], 201)
raise AssertionError("trigger did not stop the process")
"""


class TestOutbox(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "sender.sqlite"

    def open_box(self, **kwargs):
        box = Outbox(self.path, **kwargs)
        self.addCleanup(box.close)
        return box

    def test_pending_is_a_fifo_snapshot(self):
        box = self.open_box()
        self.assertEqual((box.pending(), box.next_seq()), ([], 1))
        # The sender's sequence determines order, even when the clock goes back.
        a = box.enqueue("walk", 20)
        b = box.enqueue("review", 7)
        self.assertEqual(a, relay.Message("unit", "run", 1, 20, "walk"))
        self.assertEqual(box.pending(0), [])
        self.assertEqual(box.pending(1), [a])
        self.assertEqual(box.pending(100), [a, b])
        box.pending().clear()
        self.assertEqual(box.pending(), [a, b])

    def test_reopen_before_and_after_ack(self):
        first = self.open_box()
        msg = first.enqueue("review", 0)
        first.close()
        second = self.open_box()
        self.assertEqual(second.pending(), [msg])
        self.assertTrue(second.ack(msg, HTTPStatus.OK))
        second.close()
        third = self.open_box()
        self.assertFalse(third.ack(msg, 200))
        self.assertEqual(third.pending(), [])
        self.assertEqual(third.enqueue("walk", 1).seq, 2)

    def test_capacity_refuses_without_eviction_or_skipped_number(self):
        box = self.open_box(capacity=2)
        a, b = box.enqueue("walk", 0), box.enqueue("review", 1)
        with self.assertRaises(BufferError):
            box.enqueue("walk", 2)
        other = self.open_box(capacity=2)
        self.assertEqual(other.pending(), [a, b])
        self.assertTrue(other.ack(a, 201))
        c = box.enqueue("walk", 2)
        self.assertEqual(c.seq, 3)
        self.assertEqual(other.pending(), [b, c])

    def test_device_and_session_isolation(self):
        boxes = [self.open_box(capacity=1), self.open_box(device="other", capacity=1),
                 self.open_box(session="new", capacity=1)]
        messages = [box.enqueue("walk", 1) for box in boxes]
        for box, msg in zip(boxes, messages):
            self.assertEqual(msg.seq, 1)
            self.assertEqual(box.pending(), [msg])
        for msg in messages[1:]:
            self.assertFalse(boxes[0].ack(msg, 201))
        self.assertTrue(boxes[0].ack(messages[0], 200))
        self.assertEqual([box.pending() for box in boxes], [[], [messages[1]], [messages[2]]])

    def test_failed_or_ambiguous_status_preserves_row(self):
        box = self.open_box()
        msg = box.enqueue("review", 0)
        for status in (None, "200", 200.0, 202, 204, 400, 409, 429, 500, 503):
            with self.subTest(status=status):
                self.assertFalse(box.ack(msg, status))
        self.assertEqual(box.pending(), [msg])

    def test_ack_requires_full_exact_payload(self):
        box = self.open_box()
        msg = box.enqueue("walk", 0)
        for fake in (msg.key, None, replace(msg, seq=2), replace(msg, at=1),
                     replace(msg, seq=True), replace(msg, at=False), replace(msg, at=0.0),
                     replace(msg, seq=2**63), replace(msg, label="review")):
            with self.subTest(fake=fake):
                self.assertFalse(box.ack(fake, 201))
        self.assertEqual(box.pending(), [msg])

    def test_ack_out_of_order_and_stale_snapshots(self):
        box = self.open_box()
        peer = self.open_box()
        a, b = box.enqueue("review", 0), peer.enqueue("walk", 1)
        self.assertTrue(box.ack(b, 201))
        self.assertFalse(peer.ack(b, 200))
        self.assertEqual(peer.pending(), [a])
        self.assertEqual(peer.next_seq(), 3)

    def test_validation_before_writes(self):
        for options in (dict(device=""), dict(device="A"), dict(session="s" * 33),
                        dict(capacity=0), dict(capacity=True), dict(capacity=1.5)):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.open_box(**options)
        box = self.open_box()
        for label, at in (("other", 0), (None, 1), ("review", -1), ("walk", 2**63),
                          ("walk", False), ("review", 0.0)):
            with self.subTest(label=label, at=at), self.assertRaises(ValueError):
                box.enqueue(label, at)
        for limit in (-1, False, 1.0, 2**63):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                box.pending(limit)
        self.assertEqual(box.pending(), [])
        self.assertEqual(box.enqueue("walk", 2**63 - 1).seq, 1)

    def test_sequence_exhaustion_never_wraps(self):
        box = self.open_box()
        with box.db:
            box.db.execute("INSERT INTO outbox_streams VALUES ('unit','run',?)", (2**63 - 2,))
        last = box.enqueue("walk", 0)
        self.assertEqual(last.seq, 2**63 - 1)
        with self.assertRaises(OverflowError):
            box.enqueue("review", 1)
        self.assertEqual(box.pending(), [last])

    def test_busy_writer_cannot_partially_change_state(self):
        box = self.open_box()
        msg = box.enqueue("walk", 0)
        box.db.execute("PRAGMA busy_timeout=0")
        holder = self.open_box()
        holder.db.execute("BEGIN IMMEDIATE")
        try:
            with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                box.enqueue("review", 1)
            with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                box.ack(msg, 200)
            self.assertEqual(box.pending(), [msg])
            self.assertEqual(box.next_seq(), 2)
        finally:
            holder.db.rollback()
        self.assertTrue(box.ack(msg, 201))
        self.assertEqual(box.enqueue("review", 1).seq, 2)

    def test_two_writers_compete_for_last_slot(self):
        box = self.open_box(capacity=1)
        start = Barrier(2, timeout=10)

        def send(label):
            with closing(Outbox(self.path, capacity=1)) as peer:
                start.wait()
                try:
                    return peer.enqueue(label, 0)
                except BufferError:
                    return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            attempts = list(pool.map(send, ("walk", "review")))
        winner, = [msg for msg in attempts if msg is not None]
        self.assertEqual(box.pending(), [winner])
        self.assertEqual(box.next_seq(), 2)

    def crash(self, action):
        result = subprocess.run([sys.executable, "-B", "-c", CRASH, str(self.path), action],
                                cwd=Path(__file__).resolve().parent, capture_output=True,
                                text=True, timeout=15)
        self.assertEqual(result.returncode, 87, result.stderr)

    def test_crash_during_enqueue_rolls_back_counter_and_row(self):
        box = self.open_box()
        saved = box.enqueue("walk", 0)
        box.close()
        self.crash("INSERT")
        recovered = self.open_box()
        self.assertEqual(recovered.pending(), [saved])
        self.assertEqual(recovered.enqueue("review", 1).seq, 2)

    def test_crash_during_ack_keeps_message_for_retry(self):
        box = self.open_box()
        saved = box.enqueue("walk", 0)
        box.close()
        self.crash("DELETE")
        recovered = self.open_box()
        self.assertEqual(recovered.pending(), [saved])
        self.assertTrue(recovered.ack(saved, 200))
        self.assertEqual(recovered.next_seq(), 2)


if __name__ == "__main__":
    unittest.main()
