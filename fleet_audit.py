"""AI-assisted coverage audit across one trusted Motion Relay receiver.

Inspect sequence numbers and committed end markers only. No payloads, device
timestamps or sender databases are needed. A session with neither a receipt
nor a marker is invisible without an external inventory.
"""
from contextlib import closing
from itertools import groupby
from pathlib import Path
import sqlite3

from marker_store import validate
from outbox import IDENTIFIER


def _markers(db):
    tables = {name.lower(): kind for name, kind in db.execute("""
        SELECT name, type FROM main.sqlite_master
        WHERE type IN ('table', 'view')
          AND lower(name) IN ('received', 'received_markers')""")}
    if tables.get("received") != "table":
        raise ValueError("Missing receiver table")
    if "received_markers" not in tables:
        return {}  # An older inbox has no evidence of the final sequence.
    if tables["received_markers"] != "table":
        raise ValueError("Expected a marker table")
    markers = {}
    for device, session, final in db.execute(
            "SELECT device, session, final_seq FROM main.received_markers"):
        validate(dict(device=device, session=session, final_seq=final))
        key = device, session
        if key in markers:
            raise ValueError("Multiple markers for one session")
        markers[key] = final
    return markers


def _coverage(key, rows, expected, limit):
    device, session = key
    if not all(type(k) is str and IDENTIFIER.fullmatch(k) for k in key):
        raise ValueError("Invalid receiver key")
    ranges = []
    truncated = False
    count = extra = previous = covered_through = 0

    def gap(start, end):
        nonlocal truncated
        if start <= end:
            if len(ranges) < limit:
                ranges.append([start, end])
            else:
                truncated = True

    for _, _, seq in rows:
        if type(seq) is not int or seq <= previous:
            raise ValueError("Receiver sequence numbers must be unique positive integers")
        previous = seq
        count += 1
        if expected is not None and seq > expected:
            extra += 1
            continue
        gap(covered_through + 1, seq - 1)
        covered_through = seq

    # A conflicting receipt beyond the seal cannot fill a hole within it.
    bound = previous if expected is None else expected
    gap(covered_through + 1, bound)
    missing = bound - (count - extra)
    if expected is None:
        status = "UNKNOWN"
    elif extra:
        status = "CONFLICT"
    else:
        status = "INCOMPLETE" if missing else "COMPLETE"
    return dict(device=device, session=session, status=status, expected=expected,
                count=count, missing=missing, ranges=ranges, truncated=truncated, extra=extra)


def scan(path, limit=5):
    """Return all observed sessions sorted by (device, session) in one snapshot.

    Inclusive ranges show at most the first limit holes per session. Counts
    remain exact. Without a marker, only gaps through the last observed event
    can be counted. A missing tail can neither be inferred nor ruled out.
    """
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Range limit must be an integer from 1 to 100")
    try:
        uri = Path(path).resolve(strict=True).as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            markers = _markers(db)
            rows = db.execute("""SELECT device, session, seq FROM main.received
                ORDER BY device COLLATE BINARY, session COLLATE BINARY, seq""")
            reports = {}
            for key, stream in groupby(rows, key=lambda row: row[:2]):
                reports[key] = _coverage(key, stream, markers.pop(key, None), limit)
            for key, final in markers.items():
                reports[key] = _coverage(key, (), final, limit)
            return [reports[key] for key in sorted(reports)]
    except (OSError, sqlite3.Error) as error:
        raise ValueError("Cannot read a compatible receiver database") from error
