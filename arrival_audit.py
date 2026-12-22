"""AI-assisted first-event checks against a trusted receiver and a local roster.

Use fresh device/session pairs per recording. A marker alone cannot satisfy the
first-event deadline. A late arrival clears silence but retains the delay.
"""
from contextlib import closing
from pathlib import Path
import re
import sqlite3

from outbox import IDENTIFIER


_REF = re.compile(r"[A-Z][0-9]{2,5}")
_FIELDS = {"ref", "device", "session", "due"}


def _second(value):
    if type(value) is not int or not 0 <= value <= 253402300799:
        raise ValueError("Invalid Unix second")
    return value


def _schedule(roster):
    if type(roster) is not list or not roster:
        raise ValueError("Expected a nonempty roster")
    schedule = {}
    pairs = set()
    for row in roster:
        if type(row) is not dict or row.keys() != _FIELDS:
            raise ValueError("Invalid roster fields")
        ref = row["ref"]
        if type(ref) is not str or not _REF.fullmatch(ref):
            raise ValueError("Invalid roster reference")
        pair = row["device"], row["session"]
        if not all(type(key) is str and IDENTIFIER.fullmatch(key) for key in pair):
            raise ValueError("Invalid recording key")
        if ref in schedule or pair in pairs:
            raise ValueError("Duplicate reference or recording")
        pairs.add(pair)
        schedule[ref] = pair, _second(row["due"])
    return schedule


def _check(db, ref, pair, due, now):
    # Check every matching timestamp. MIN alone can conceal a bad later row.
    first, invalid = db.execute("""
        SELECT MIN(first_seen),
               COUNT(CASE WHEN typeof(first_seen) <> 'integer'
                            OR first_seen NOT BETWEEN 0 AND ? THEN 1 END)
        FROM main.received
        WHERE device COLLATE BINARY = ? AND session COLLATE BINARY = ?
    """, (now, *pair)).fetchone()
    if invalid:
        raise ValueError("Invalid receiver time or observation before receipt")
    if first is None:
        status = "WAITING" if now < due else "SILENT"
        delay = max(0, now - due)
    else:
        status = "ON_TIME" if first <= due else "LATE"
        delay = max(0, first - due)
    return dict(ref=ref, due=due, first_seen=first, status=status, delay=delay)


def scan(path, roster, now):
    """Inspect all scheduled recordings in one read-only snapshot, ordered by ref.

    Both due and now use the receiver's Unix clock in seconds. This observes
    the current database and does not reconstruct historical snapshots.
    """
    now = _second(now)
    schedule = _schedule(roster)
    try:
        uri = Path(path).resolve(strict=True).as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            if not db.execute("""SELECT 1 FROM main.sqlite_master
                                  WHERE type='table' AND name='received' COLLATE NOCASE""").fetchone():
                raise ValueError("Expected a receiver table")
            return [_check(db, ref, *schedule[ref], now) for ref in sorted(schedule)]
    except (OSError, RuntimeError, TypeError, sqlite3.Error) as error:
        raise ValueError("Cannot read the receiver database") from error
