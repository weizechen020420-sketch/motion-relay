"""Durable FIFO for one device and session. Transport lives outside the queue."""
import re
import sqlite3

import relay


MAX_INT = 2**63 - 1
IDENTIFIER = re.compile(r"[a-z][a-z0-9_-]{0,31}")


def _payload_ok(label, at):
    return (type(label) is str and label in (*relay.LABELS, "review")
            and type(at) is int and 0 <= at <= MAX_INT)


class Outbox:
    """Use a separate connection per worker and a common capacity per stream.

    Pending rows are snapshots, not exclusive leases. A retried upload keeps its
    identity so that the receiver can recognize a previous commit.
    """

    def __init__(self, path, device="unit", session="run", capacity=32):
        if any(type(s) is not str or not IDENTIFIER.fullmatch(s) for s in (device, session)):
            raise ValueError("invalid device or session")
        if type(capacity) is not int or capacity < 1:
            raise ValueError("capacity must be a positive integer")
        self.stream = device, session
        self.capacity = capacity
        self.db = sqlite3.connect(path)
        try:
            self.db.execute("PRAGMA synchronous = FULL")
            # The sequence survives deletion of the last pending message.
            self.db.execute("""CREATE TABLE IF NOT EXISTS outbox_streams(
                device TEXT NOT NULL, session TEXT NOT NULL, last_seq INTEGER NOT NULL,
                PRIMARY KEY (device, session))""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS outbox_pending(
                device TEXT NOT NULL, session TEXT NOT NULL, seq INTEGER NOT NULL,
                at INTEGER NOT NULL, label TEXT NOT NULL,
                PRIMARY KEY (device, session, seq))""")
        except sqlite3.Error:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def pending(self, limit=None):
        if limit is not None and (type(limit) is not int or not 0 <= limit <= MAX_INT):
            raise ValueError("invalid limit")
        rows = self.db.execute("""SELECT device, session, seq, at, label FROM outbox_pending
            WHERE device=? AND session=? ORDER BY seq LIMIT ?""",
                               (*self.stream, -1 if limit is None else limit))
        return [relay.Message(*row) for row in rows]

    def next_seq(self):
        """Inspect the next number. Only enqueue reserves it."""
        row = self.db.execute("""SELECT last_seq FROM outbox_streams
            WHERE device=? AND session=?""", self.stream).fetchone()
        return 1 if row is None else row[0] + 1

    def enqueue(self, label, at):
        if not _payload_ok(label, at):
            raise ValueError("invalid event label or timestamp")
        with self.db:
            # Obtain the writer lock before checking capacity or allocating a key.
            self.db.execute("BEGIN IMMEDIATE")
            count, = self.db.execute("""SELECT COUNT(*) FROM outbox_pending
                WHERE device=? AND session=?""", self.stream).fetchone()
            if count >= self.capacity:
                raise BufferError("outbox full")
            seq = self.next_seq()
            if seq > MAX_INT:
                raise OverflowError("session sequence exhausted")
            msg = relay.Message(*self.stream, seq, at, label)
            self.db.execute("""INSERT INTO outbox_streams(device, session, last_seq)
                VALUES (?, ?, ?) ON CONFLICT(device, session)
                DO UPDATE SET last_seq=excluded.last_seq""", msg.key)
            self.db.execute("""INSERT INTO outbox_pending(device, session, seq, at, label)
                VALUES (?, ?, ?, ?, ?)""", (*msg.key, at, label))
        return msg

    def ack(self, msg, status):
        """Delete the exact acknowledged message. Preserve all ambiguous outcomes."""
        if (not isinstance(status, int) or status not in (200, 201)
                or type(msg) is not relay.Message
                or type(msg.device) is not str or type(msg.session) is not str
                or (msg.device, msg.session) != self.stream
                or type(msg.seq) is not int or not 1 <= msg.seq <= MAX_INT
                or not _payload_ok(msg.label, msg.at)):
            return False
        with self.db:
            removed = self.db.execute("""DELETE FROM outbox_pending
                WHERE device=? AND session=? AND seq=? AND at=? AND label=?""",
                                      (*msg.key, msg.at, msg.label))
        return removed.rowcount == 1
