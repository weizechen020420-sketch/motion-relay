"""Black-box tests for a shared sender database. All times are virtual seconds."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from leased_outbox import Lease, LeasedOutbox
from outbox import Outbox


class TestLeasedOutbox(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "sender.db"

    def connect(self, **options):
        client = LeasedOutbox(self.path, **options)
        self.addCleanup(client.close)
        return client

    def race(self, owners, action):
        # Open inside the thread to give every participant its own connection.
        gate = Barrier(len(owners), timeout=10)

        def compete(owner):
            with closing(LeasedOutbox(self.path)) as client:
                gate.wait()
                return action(client, owner)

        with ThreadPoolExecutor(max_workers=len(owners)) as pool:
            return list(pool.map(compete, owners))

    def test_four_workers_race_for_three_rows_then_reclaim(self):
        producer = self.connect()
        messages = [producer.enqueue("walk", i) for i in range(3)]
        owners = ["north", "east", "south", "west"]

        def round_at(now):
            claims = self.race(owners, lambda box, who: box.claim(who, now, 5))
            self.assertEqual(claims.count(None), 1)
            for who, claim in zip(owners, claims):
                if claim is not None:
                    self.assertIsInstance(claim, Lease)
                    self.assertEqual(claim.owner, who)
                    self.assertEqual(claim.expires, now + 5)
            active = [item for item in claims if item is not None]
            self.assertCountEqual([item.message for item in active], messages)
            return sorted(active, key=lambda item: item.message.seq)

        first = round_at(3)
        self.assertIsNone(producer.claim("backup", 7, 1))
        second = round_at(8)
        for previous, current in zip(first, second):
            self.assertGreater(current.generation, previous.generation)
            self.assertIs(producer.complete(previous, 201, 8), False)
        self.assertEqual(producer.pending(), messages)
        for current in second:
            self.assertIs(producer.complete(current, 200, 9), True)
        self.assertEqual(producer.pending(), [])

    def test_duplicate_completions_only_remove_one_row_once(self):
        producer = self.connect()
        producer.enqueue("walk", 0)
        second = producer.enqueue("review", 1)
        lease = producer.claim("north", 2, 5)
        results = self.race(["east", "west"], lambda box, _: box.complete(lease, 201, 3))
        self.assertCountEqual(results, [True, False])
        self.assertEqual(producer.pending(), [second])

    def test_fifo_skips_live_claims_and_returns_to_expired_head(self):
        a, b = self.connect(), self.connect()
        first, second, third = [a.enqueue("walk", t) for t in (3, 2, 1)]
        one = a.claim("north", 4, 2)
        two = b.claim("south", 5, 8)
        self.assertEqual((one.message, two.message), (first, second))
        self.assertIs(a.complete(one, 201, 6), False)
        new = b.claim("south", 6, 5)
        self.assertEqual(new.message, first)
        self.assertEqual(a.claim("north", 6, 8).message, third)
        self.assertIs(a.complete(one, 200, 7), False)
        self.assertIs(b.complete(two, 201, 7), True)
        self.assertEqual(a.pending(), [first, third])

    def test_same_owner_after_reopen_cannot_use_old_generation(self):
        with closing(LeasedOutbox(self.path)) as original:
            message = original.enqueue("walk", 0)
            old = original.claim("north", 1, 4)
        reopened = self.connect()
        self.assertIsNone(reopened.claim("north", 4, 6))
        new = reopened.claim("north", 5, 6)
        self.assertEqual(new.message, message)
        self.assertGreater(new.generation, old.generation)
        self.assertIs(reopened.complete(old, 201, 5), False)
        # Isolate generation from any expiry check by changing only this field.
        stale = replace(new, generation=old.generation)
        self.assertIs(reopened.complete(stale, 200, 5), False)
        self.assertEqual(reopened.pending(), [message])
        self.assertIs(reopened.complete(new, 200, 5), True)
        self.assertIs(reopened.complete(new, 200, 5), False)

    def test_exact_owner_deadline_and_payload_required(self):
        box = self.connect()
        event = box.enqueue("walk", 1)
        lease = box.claim("north", 2, 10)
        with self.assertRaises(FrozenInstanceError):
            lease.owner = "west"
        edits = [replace(lease, owner="west"), replace(lease, expires=13)]
        for change in (dict(at=2), dict(label="review"), dict(seq=2),
                       dict(device="peer"), dict(session="new")):
            edits.append(replace(lease, message=replace(event, **change)))
        for forged in edits:
            with self.subTest(forged=forged):
                self.assertIs(box.complete(forged, 201, 3), False)
                self.assertEqual(box.pending(), [event])
        self.assertIs(box.complete(lease, 201, 3), True)

    def test_failed_reply_does_not_release_the_claim_or_delete_the_row(self):
        box = self.connect()
        event = box.enqueue("review", 1)
        lease = box.claim("east", 1, 3)
        for status in (409, 429, 500, 204, 202, None, "200", 200.0):
            with self.subTest(status=status):
                self.assertIs(box.complete(lease, status, 2), False)
                self.assertEqual(box.pending(), [event])
                self.assertIsNone(box.claim("west", 2, 5))
        with self.assertRaises(RuntimeError):
            box.ack(event, 201)
        self.assertEqual(box.pending(), [event])
        retry = box.claim("west", 4, 3)
        self.assertEqual(retry.message, event)
        self.assertIs(box.complete(retry, 200, 5), True)

    def test_upgrade_existing_queue_without_renumbering_or_eviction(self):
        with closing(Outbox(self.path, capacity=2)) as original:
            done = original.enqueue("walk", 0)
            pending = original.enqueue("review", 1)
            self.assertTrue(original.ack(done, 201))
        box = self.connect(capacity=2)
        self.assertEqual(box.pending(), [pending])
        self.assertEqual(box.next_seq(), 3)
        lease = box.claim("north", 2, 10)
        self.assertEqual(lease.message, pending)
        third = box.enqueue("walk", 3)
        with self.assertRaises(BufferError):
            box.enqueue("walk", 4)
        self.assertIs(box.complete(lease, 201, 5), True)
        other = self.connect(capacity=2)
        self.assertEqual(other.pending(), [third])
        self.assertEqual(other.next_seq(), 4)

    def test_bad_clock_and_owner_never_reserve_or_complete_work(self):
        box = self.connect()
        row = box.enqueue("walk", 0)
        for owner, now, ttl in [("", 0, 1), ("bad name", 0, 1), ("east", -1, 1),
                                ("east", False, 2), ("east", 1.0, 2), ("east", 0, 0),
                                ("east", 0, -1), ("east", 0, True)]:
            with self.subTest(owner=owner, now=now, ttl=ttl):
                with self.assertRaises(ValueError):
                    box.claim(owner, now, ttl)
        with self.assertRaises(OverflowError):
            box.claim("east", 2**63 - 1, 1)
        lease = box.claim("east", 4, 5)
        self.assertEqual(lease.message, row)
        for now in (False, -1, 4.0):
            with self.assertRaises(ValueError):
                box.complete(lease, 201, now)
        self.assertIs(box.complete(lease, 201, 3), False)
        self.assertEqual(box.pending(), [row])
        self.assertIs(box.complete(lease, 201, 4), True)

    def test_expired_reply_races_reassignment_at_exact_deadline(self):
        box = self.connect()
        event = box.enqueue("walk", 0)
        old = box.claim("east", 0, 2)

        def compete(client, owner):
            if owner == "east":
                return client.complete(old, 201, 2)
            return client.claim(owner, 2, 5)

        accepted, new = self.race(["east", "west"], compete)
        self.assertIs(accepted, False)
        self.assertEqual(new.message, event)
        self.assertEqual(new.owner, "west")
        self.assertEqual(box.pending(), [event])
        self.assertIs(box.complete(new, 200, 3), True)

    def test_matching_sequence_and_owner_in_different_streams(self):
        boxes = [self.connect(), self.connect(device="peer"), self.connect(session="other")]
        rows = [box.enqueue("walk", 0) for box in boxes]
        claims = [box.claim("north", 0, 2) for box in boxes]
        self.assertEqual([claim.message for claim in claims], rows)
        for i, box in enumerate(boxes):
            self.assertIs(box.complete(claims[(i + 1) % 3], 201, 1), False)
            self.assertEqual(box.pending(), [rows[i]])
        for i, box in enumerate(boxes):
            self.assertIs(box.complete(claims[i], 201, 1), True)
            self.assertEqual(box.pending(), [])


if __name__ == "__main__":
    unittest.main()
