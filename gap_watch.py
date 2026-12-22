"""AI-assisted, read-only gap inspection for one trusted Motion Relay stream."""
import re
import sqlite3


_KEY = re.compile(r"[a-z][a-z0-9_-]{0,31}")
_MAX = 2**63 - 1
_TAIL = """
    SELECT COALESCE(MAX(seq), 0) FROM main.ordered_events
    WHERE device=:device AND session=:session
"""
_UNINITIALIZED = """
    SELECT 0 WHERE NOT EXISTS (
        SELECT 1 FROM main.sqlite_master WHERE name='ordered_events' COLLATE NOCASE
    )
"""
_SNAPSHOT = """
    WITH visible(tail) AS ({tail_query})
    SELECT (SELECT tail FROM visible), MIN(seq), MIN(first_seen), MAX(first_seen)
    FROM main.received
    WHERE device=:device AND session=:session AND seq > (SELECT tail FROM visible)
"""


def _read(db, keys):
    # SQLite resolves table names before executing a SELECT. If the projection
    # doesn't exist yet, verify its absence in the same snapshot as the inbox.
    # A concurrent first drain can create it between those two statements.
    query = _SNAPSHOT.format(tail_query=_TAIL)
    try:
        return db.execute(query, keys).fetchone()
    except sqlite3.OperationalError as exc:
        if str(exc) != "no such table: main.ordered_events":
            raise
    fresh = db.execute(_SNAPSHOT.format(tail_query=_UNINITIALIZED), keys).fetchone()
    if fresh[0] is None:
        return db.execute(query, keys).fetchone()
    return fresh


def inspect_gap(db: sqlite3.Connection, device: str, session: str,
                now: int, threshold: int = 5) -> dict:
    """Describe the head of an ordered stream without modifying either table.

    Use integer seconds on the receiver's clock. Age measures the oldest
    withheld receipt, even when a lower sequence arrived later. An ALERT
    requests investigation and never authorizes skipping the missing event.
    IDLE cannot detect loss at the end of a stream without a later receipt.
    A caller holding a transaction sees its own snapshot, which can be stale.
    """
    if not all(type(k) is str and _KEY.fullmatch(k) for k in (device, session)):
        raise ValueError("Invalid stream identifier")
    if type(now) is not int or not 0 <= now <= _MAX:
        raise ValueError("Expected nonnegative integer receiver time")
    if type(threshold) is not int or not 1 <= threshold <= _MAX:
        raise ValueError("Expected positive integer threshold")

    tail, first, oldest, latest = _read(db, dict(device=device, session=session))
    if type(tail) is not int or tail < 0:
        raise ValueError("Invalid ordered sequence")
    next_seq = tail + 1
    waiting_since = age = None
    if first is None:
        status = "IDLE"
    else:
        if type(first) is not int or first < next_seq:
            raise ValueError("Invalid received sequence")
        if type(oldest) is not int or type(latest) is not int or oldest < 0:
            raise ValueError("Invalid receipt time")
        if latest > now:
            raise ValueError("Observation precedes a pending receipt")
        if first == next_seq:
            status = "READY"
        else:
            waiting_since = oldest
            age = now - oldest
            status = "ALERT" if age >= threshold else "WAIT"
    return dict(status=status, tail=tail, next_seq=next_seq,
                first_available=first, waiting_since=waiting_since, age=age)
