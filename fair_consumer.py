"""AI-assisted round-robin scheduling for the local Motion Relay inbox.

Each worker uses its own SQLite connection. All workers on the same database
share a single turn marker, even if their lists of eligible streams differ.
"""
from bisect import bisect_right
from collections import deque
import sqlite3
from typing import Union

from ordered_consumer import _prepare


Stream = tuple[str, str]


def drain_fair(db: sqlite3.Connection, streams: Union[list[Stream], tuple[Stream, ...]],
               batch: int = 100) -> list[tuple[str, str, int]]:
    """Return newly committed event keys in the order chosen for this batch.

    Visit streams in lexical order, starting just after the last one served.
    A gap suspends only that stream until the next call. An empty batch leaves
    the turn marker unchanged. The marker is not a cross-stream event log.
    """
    if db.in_transaction:
        raise RuntimeError("drain_fair needs an idle connection")
    if type(batch) is not int or not 1 <= batch <= 1000:
        raise ValueError("batch must be an integer from 1 to 1000")
    if type(streams) not in (list, tuple) or not 1 <= len(streams) <= 128:
        raise ValueError("streams must be a list or tuple of 1 to 128 pairs")
    for stream in streams:
        if (type(stream) is not tuple or len(stream) != 2
                or not all(type(key) is str and key for key in stream)):
            raise ValueError("each stream must be a tuple of two nonempty strings")
    if len(set(streams)) != len(streams):
        raise ValueError("streams must be unique")
    roster = sorted(streams)
    appended = []

    # Lock before reading either the shared marker or the individual tails.
    db.execute("BEGIN IMMEDIATE")
    try:
        _prepare(db)
        db.execute("""
            CREATE TABLE IF NOT EXISTS fair_cursor(
                singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
                device TEXT NOT NULL, session TEXT NOT NULL
            )""")
        marker = db.execute("""
            SELECT device, session FROM fair_cursor WHERE singleton=1""").fetchone()
        turns = deque((stream, None) for stream in roster)
        if marker is not None:
            turns.rotate(-bisect_right(roster, tuple(marker)))

        # Probe each tail once. Only successful turns rejoin the queue, so
        # each stream costs at most one unsuccessful inbox lookup per call.
        while turns and len(appended) < batch:
            stream, last = turns.popleft()
            if last is None:
                tail = db.execute("""
                    SELECT seq FROM ordered_events WHERE device=? AND session=?
                    ORDER BY seq DESC LIMIT 1""", stream).fetchone()
                last = tail[0] if tail is not None else 0
            row = db.execute("""
                SELECT seq, at, label, first_seen FROM received
                WHERE device=? AND session=? AND seq>?
                ORDER BY seq LIMIT 1""", (*stream, last)).fetchone()
            if row is None:
                continue
            seq, at, label, first_seen = row
            if type(seq) is not int:
                raise ValueError("received sequence must be an integer")
            if seq != last + 1:
                continue
            db.execute("""
                INSERT INTO ordered_events(device, session, seq, at, label, first_seen)
                VALUES (?, ?, ?, ?, ?, ?)""", (*stream, seq, at, label, first_seen))
            appended.append((*stream, seq))
            turns.append((stream, seq))

        if appended:
            db.execute("""
                INSERT INTO fair_cursor(singleton, device, session) VALUES (1, ?, ?)
                ON CONFLICT(singleton) DO UPDATE SET
                    device=excluded.device, session=excluded.session""", appended[-1][:2])
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    return appended
