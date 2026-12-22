"""Summarize all streams in one read-only SQLite snapshot for shift handoff."""
from contextlib import closing
from pathlib import Path
import sqlite3

from lease_guard import GuardError, _installed


def _counts(db, now):
    # Reuse the migration's shape checks, without requiring an enabled guard.
    _installed(db)
    pending, = db.execute("SELECT COUNT(*) FROM main.outbox_pending").fetchone()
    # SQLite's integer affinity alone does not exclude malformed lease data.
    # Aggregate in the database so no raw event or owner identifiers are exported.
    invalid, future, orphan, expired, active, next_expiry = db.execute("""
        SELECT COUNT(CASE WHEN typeof(l.issued) <> 'integer' OR l.issued < 0
                           OR typeof(l.expires) <> 'integer' OR l.expires <= l.issued
                           OR typeof(l.generation) <> 'integer' OR l.generation < 1
                           OR typeof(l.seq) <> 'integer' OR l.seq < 1
                           OR typeof(l.owner) <> 'text' OR length(l.owner) NOT BETWEEN 1 AND 32
                           OR l.owner NOT GLOB '[a-z]*' OR l.owner GLOB '*[^a-z0-9_-]*'
                           OR instr(l.owner, char(0)) > 0 THEN 1 END),
               COUNT(CASE WHEN l.issued > :now THEN 1 END),
               COUNT(CASE WHEN p.seq IS NULL THEN 1 END),
               COUNT(CASE WHEN p.seq IS NOT NULL AND l.expires <= :now THEN 1 END),
               COUNT(CASE WHEN p.seq IS NOT NULL AND l.expires > :now THEN 1 END),
               MIN(CASE WHEN p.seq IS NOT NULL AND l.expires > :now THEN l.expires END)
        FROM main.outbox_leases AS l
        LEFT JOIN main.outbox_pending AS p USING (device, session, seq)
    """, {"now": now}).fetchone()
    ready = pending - active - expired
    if invalid or ready < 0:
        raise ValueError("Invalid lease data")
    if future:
        raise ValueError("Observation clock precedes a lease issue time")

    if orphan:
        action = "INVESTIGATE"
    elif expired:
        action = "RECLAIM"
    elif ready:
        action = "SEND"
    elif active:
        action = "WAIT"
    else:
        action = "CLEAR"
    return dict(now=now, pending=pending, ready=ready, active=active, expired=expired,
                orphan=orphan, next_expiry=next_expiry, action=action)


def inspect_queue(path, now):
    """Read an existing LeasedOutbox at integer UTC epoch seconds.

    Expiry is exclusive. Counts are advisory, and a later claim must recheck
    ownership. Invalid observations fail closed instead of reporting CLEAR.
    """
    if type(now) is not int or not 0 <= now <= 2**63 - 1:
        raise ValueError("Expected nonnegative integer UTC seconds")
    try:
        uri = Path(path).resolve(strict=True).as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            return _counts(db, now)
    except (OSError, sqlite3.Error, GuardError):
        raise ValueError("Cannot read a compatible sender database") from None
