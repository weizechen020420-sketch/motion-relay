"""Observe both SQLite files and actual loopback traffic with a fixed lease clock."""
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import socket
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from leased_outbox import LeasedOutbox
from loopback_inbox import serve
from receiver import Inbox
from wire_delivery import attempt


class WireDeliveryTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.sender = Path(temp.name) / "sender.db"
        self.receiver = Path(temp.name) / "receiver.db"
        with closing(LeasedOutbox(self.sender)) as box:
            self.event = box.enqueue("walk", 100)

    def query(self, path, sql):
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute(sql).fetchall()

    def received(self):
        return self.query(self.receiver, "SELECT seq, at, label, first_seen FROM received ORDER BY seq")

    def pending(self):
        return self.query(self.sender, "SELECT seq, at, label FROM outbox_pending ORDER BY seq")

    def leases(self):
        return self.query(self.sender, "SELECT seq, owner, generation, expires FROM outbox_leases ORDER BY seq")

    def test_no_listener_then_restore_at_expiry(self):
        # Retain the bound port so no other process can start a listener there.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as offline:
            offline.bind(("127.0.0.1", 0))
            self.assertEqual(attempt(self.sender, offline.getsockname()[1], 101, ttl=2), "offline")
        self.assertEqual(self.pending(), [(1, 100, "walk")])
        self.assertEqual(self.leases(), [(1, "east", 1, 103)])
        with serve(self.receiver) as lab:
            self.assertEqual(attempt(self.sender, lab.port, 102, owner="west"), "idle")
            self.assertEqual(attempt(self.sender, lab.port, 103, owner="west"), "created")
            self.assertEqual(attempt(self.sender, lab.port, 110), "idle")
            self.assertEqual(lab.statuses, [201])
        self.assertEqual(self.received(), [(1, 100, "walk", 103)])
        self.assertEqual(self.pending(), [])
        self.assertEqual(self.leases(), [])

    def test_lost_reply_uses_original_key_after_reopening_both_ends(self):
        with serve(self.receiver, drop_first=True) as lab:
            self.assertEqual(attempt(self.sender, lab.port, 101), "offline")
            self.assertEqual(lab.statuses, [201])
        self.assertEqual(self.pending(), [(1, 100, "walk")])
        self.assertEqual(self.received(), [(1, 100, "walk", 101)])
        with serve(self.receiver) as lab:
            self.assertEqual(attempt(self.sender, lab.port, 105), "idle")
            self.assertEqual(attempt(self.sender, lab.port, 106), "duplicate")
            self.assertEqual(lab.statuses, [200])
        with serve(self.receiver) as lab:
            self.assertEqual(attempt(self.sender, lab.port, 120), "idle")
            self.assertEqual(lab.statuses, [])
        self.assertEqual(self.received(), [(1, 100, "walk", 101)])
        self.assertEqual(self.pending(), [])
        self.assertEqual(self.leases(), [])
        with closing(LeasedOutbox(self.sender)) as box:
            self.assertEqual(box.enqueue("walk", 121).seq, 2)

    def test_conflict_never_overwrites_or_clears(self):
        with closing(Inbox(self.receiver)) as inbox:
            self.assertEqual(inbox.accept(replace(self.event, label="review"), 101), 201)
        with serve(self.receiver) as lab:
            self.assertEqual(attempt(self.sender, lab.port, 102), "conflict")
            self.assertEqual(lab.statuses, [409])
        self.assertEqual(self.received(), [(1, 100, "review", 101)])
        self.assertEqual(self.pending(), [(1, 100, "walk")])
        self.assertEqual(self.leases(), [(1, "east", 1, 107)])

    def test_receiver_rejects_event_ahead_of_its_clock(self):
        with serve(self.receiver) as lab:
            self.assertEqual(attempt(self.sender, lab.port, 99), "rejected")
            self.assertEqual(attempt(self.sender, lab.port, 104), "created")
            self.assertEqual(lab.statuses, [400, 201])
        self.assertEqual(self.received(), [(1, 100, "walk", 104)])

    def test_second_worker_can_deliver_next_event_during_lost_reply_lease(self):
        with closing(LeasedOutbox(self.sender)) as box:
            box.enqueue("review", 101)
        with serve(self.receiver, drop_first=True) as lab:
            self.assertEqual(attempt(self.sender, lab.port, 102), "offline")
            self.assertEqual(attempt(self.sender, lab.port, 103, owner="west"), "created")
            self.assertEqual(self.pending(), [(1, 100, "walk")])
            self.assertEqual(self.leases(), [(1, "east", 1, 107)])
            self.assertEqual(attempt(self.sender, lab.port, 107, owner="west"), "duplicate")
            self.assertEqual(lab.statuses, [201, 201, 200])
        self.assertEqual(self.received(), [(1, 100, "walk", 102), (2, 101, "review", 103)])
        self.assertEqual(self.pending(), [])

    def test_late_201_cannot_clear_reassigned_lease(self):
        accept = Inbox.accept
        def takeover(inbox, msg, now):
            status = accept(inbox, msg, now)
            # Commit a takeover before allowing the HTTP server to reply.
            with closing(LeasedOutbox(self.sender)) as second:
                second.claim("west", 106, 5)
            return status

        with patch.object(Inbox, "accept", takeover), serve(self.receiver) as lab:
            self.assertEqual(attempt(self.sender, lab.port, 101), "stale")
            self.assertEqual(lab.statuses, [201])
        self.assertEqual(self.pending(), [(1, 100, "walk")])
        self.assertEqual(self.leases(), [(1, "west", 2, 111)])
        self.assertEqual(self.received(), [(1, 100, "walk", 101)])
