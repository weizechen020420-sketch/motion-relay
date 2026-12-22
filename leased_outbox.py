"""Short SQLite leases for concurrent senders sharing one Motion Relay outbox.

Workers use separate connections and a common nondecreasing clock in integer
seconds. Only claim and complete run under a writer lock. A delayed request
can still arrive twice, so retries must preserve the receiver's event key.
All consumers must switch to this API together. Legacy Outbox connections
can still delete rows without checking a lease.
"""
from dataclasses import dataclass
import re

import relay
from outbox import Outbox


_MAX = 2**63 - 1
_OWNER = re.compile(r"[a-z][a-z0-9_-]{0,31}")


@dataclass(frozen=True)
class Lease:
    message: relay.Message
    owner: str
    generation: int
    expires: int


def _seconds(value, minimum=0):
    return type(value) is int and minimum <= value <= _MAX


def _owner(value):
    return type(value) is str and _OWNER.fullmatch(value) is not None


class LeasedOutbox(Outbox):
    """One active lease per event. Selection skips busy rows and may reorder delivery."""

    def __init__(self, path, device="unit", session="run", capacity=32):
        super().__init__(path, device=device, session=session, capacity=capacity)
        try:
            self.db.execute("""
                CREATE TABLE IF NOT EXISTS outbox_leases(
                    device TEXT NOT NULL, session TEXT NOT NULL, seq INTEGER NOT NULL,
                    owner TEXT NOT NULL, generation INTEGER NOT NULL,
                    issued INTEGER NOT NULL, expires INTEGER NOT NULL,
                    PRIMARY KEY (device, session, seq),
                    CHECK (generation > 0 AND issued >= 0 AND expires > issued)
                )""")
        except Exception:
            self.close()
            raise

    def ack(self, msg, status):
        raise RuntimeError("Use complete(lease, status, now) to acknowledge a claim")

    def claim(self, owner, now, ttl):
        """Reserve the oldest available event for [now, now + ttl), or return None."""
        if not _owner(owner) or not _seconds(now) or not _seconds(ttl, 1):
            raise ValueError("Invalid owner, clock or lease duration")
        expires = now + ttl
        if expires > _MAX:
            raise OverflowError("Lease expiry exceeds the SQLite integer range")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute("""
                SELECT p.seq, p.at, p.label, COALESCE(l.generation, 0)
                FROM outbox_pending AS p
                LEFT JOIN outbox_leases AS l USING (device, session, seq)
                WHERE p.device=? AND p.session=?
                  AND (l.expires IS NULL OR l.expires <= ?)
                ORDER BY p.seq LIMIT 1""", (*self.stream, now)).fetchone()
            if row is None:
                return None
            seq, at, label, previous = row
            if previous >= _MAX:
                raise OverflowError("Lease generation exhausted")
            message = relay.Message(*self.stream, seq, at, label)
            # Keep expired rows until reassignment so even a restarted worker
            # reusing its own name cannot reuse a previous generation.
            generation = previous + 1
            self.db.execute("""
                INSERT INTO outbox_leases(device,session,seq,owner,generation,issued,expires)
                VALUES (?,?,?,?,?,?,?)
                ON CONFLICT(device,session,seq) DO UPDATE SET
                    owner=excluded.owner, generation=excluded.generation,
                    issued=excluded.issued, expires=excluded.expires""",
                (*message.key, owner, generation, now, expires))
            return Lease(message, owner, generation, expires)

    def complete(self, lease, status, now):
        """Clear an exact, live claim on HTTP 200/201. Other outcomes retain it."""
        if not _seconds(now):
            raise ValueError("Invalid clock")
        if (not isinstance(status, int) or status not in (200, 201)
                or type(lease) is not Lease or not _owner(lease.owner)
                or not _seconds(lease.generation, 1) or not _seconds(lease.expires, 1)
                or now >= lease.expires):
            return False
        msg = lease.message
        if (type(msg) is not relay.Message or type(msg.device) is not str
                or type(msg.session) is not str or (msg.device, msg.session) != self.stream
                or not _seconds(msg.seq, 1) or not _seconds(msg.at)
                or type(msg.label) is not str):
            return False
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute("""
                SELECT p.at, p.label, l.owner, l.generation, l.expires
                FROM outbox_pending AS p JOIN outbox_leases AS l USING (device, session, seq)
                WHERE p.device=? AND p.session=? AND p.seq=?
                  AND l.issued <= ? AND ? < l.expires""", (*msg.key, now, now)).fetchone()
            if row is None or tuple(row) != (msg.at, msg.label, lease.owner, lease.generation, lease.expires):
                return False
            self.db.execute("DELETE FROM outbox_leases WHERE device=? AND session=? AND seq=?",
                            msg.key)
            self.db.execute("DELETE FROM outbox_pending WHERE device=? AND session=? AND seq=?",
                            msg.key)
            return True
