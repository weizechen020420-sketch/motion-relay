"""AI-assisted delivery progress monitor for a trusted Motion Relay receiver.

A newly committed event key advances progress, including a late gap fill.
A duplicate leaves the receiver's original first_seen time intact. A period
without progress alone cannot establish that the device is offline.
"""
from contextlib import closing
from pathlib import Path
import sqlite3

from arrival_audit import _schedule, _second
from marker_store import received


def _inspect(db, ref, pair, due, now, timeout):
    marker = received(db, *pair)
    expected = marker["final_seq"] if marker else None
    if marker and db.execute("""SELECT 1 FROM main.received_markers
            WHERE device=? AND session=? LIMIT 1 OFFSET 1""", pair).fetchone():
        raise ValueError("Multiple end markers for one session")

    latest = None
    previous = count = covered = 0
    rows = db.execute("""SELECT seq, first_seen FROM main.received
        WHERE device COLLATE BINARY = ? AND session COLLATE BINARY = ?
        ORDER BY seq""", pair)
    for seq, seen in rows:
        if type(seq) is not int or seq <= previous:
            raise ValueError("Expected unique positive sequence numbers")
        if _second(seen) > now:
            raise ValueError("Observation precedes a receipt")
        previous = seq
        latest = seen if latest is None else max(latest, seen)
        count += 1
        if expected is None or seq <= expected:
            covered += 1

    # Count holes without iterating absent numbers. Without an end marker
    # only holes through the largest observed sequence can be established.
    missing = (expected if expected is not None else previous) - covered
    idle = None if latest is None else now - latest
    if count != covered:
        status = "CONFLICT"
    elif expected is not None and missing == 0:
        status = "COMPLETE"
    elif latest is None:
        status = "WAITING" if now < due else "SILENT"
    else:
        status = "STALLED" if idle >= timeout else "ACTIVE"
    return dict(ref=ref, status=status, count=count, expected=expected,
                missing=missing, latest=latest, idle=idle)


def scan(path, roster, now, timeout):
    """Read scheduled sessions in one snapshot using receiver Unix seconds.

    Use a positive timeout in seconds. Supply a new session key for each
    recording. The receiver's event history must be retained for the scan.
    """
    now = _second(now)
    if _second(timeout) == 0:
        raise ValueError("Expected a positive timeout")
    schedule = _schedule(roster)
    try:
        uri = Path(path).resolve(strict=True).as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            tables = dict(db.execute("""SELECT lower(name), type FROM main.sqlite_master
                WHERE type IN ('table', 'view')
                AND lower(name) IN ('received', 'received_markers')"""))
            if (tables.get("received") != "table"
                    or tables.get("received_markers", "table") != "table"):
                raise ValueError("Expected receiver tables")
            return [_inspect(db, ref, *schedule[ref], now, timeout)
                    for ref in sorted(schedule)]
    except (OSError, RuntimeError, TypeError, sqlite3.Error) as error:
        raise ValueError("Cannot read the receiver database") from error
