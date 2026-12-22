"""AI-assisted, read-only check of one Motion Relay inbox and its local timeline."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys

import marker_store
from relay import LABELS


_KEY = {"device": ("TEXT", 1), "session": ("TEXT", 2)}
_EVENT = {**_KEY, "seq": ("INTEGER", 3), "at": ("INTEGER", 0),
          "label": ("TEXT", 0), "first_seen": ("INTEGER", 0)}
_MARKER = {**_KEY, "final_seq": ("INTEGER", 0)}
_LABELS = (*LABELS, "review")


def _tables(db):
    """Require the inbox key layout so both scans can use primary-key order."""
    tables = dict(db.execute("""
        SELECT lower(name), type FROM main.sqlite_master
        WHERE type IN ('table', 'view')
          AND lower(name) IN ('received', 'received_markers', 'ordered_events')
    """))
    for name, schema in (("received", _EVENT), ("ordered_events", _EVENT),
                         ("received_markers", _MARKER)):
        if name != "received" and name not in tables:
            continue
        columns = {}
        for _, field, kind, required, _, pk in db.execute(f"PRAGMA main.table_info({name})"):
            if pk and field.lower() not in schema:
                raise ValueError("Invalid receiver key")
            if required:
                columns[field.lower()] = (kind.upper(), pk)
        if tables.get(name) != "table" or not schema.items() <= columns.items():
            raise ValueError("Invalid receiver schema")
    return tables


def _events(db, table, key):
    # Only the two fixed table names below are interpolated. Bind both IDs.
    rows = db.execute(f"""
        SELECT seq, at, label, first_seen FROM main.{table}
        WHERE device COLLATE BINARY = ? AND session COLLATE BINARY = ?
        ORDER BY seq
    """, key)
    previous = 0
    for row in rows:
        seq, at, label, seen = row
        if (type(seq) is not int or seq <= previous or type(at) is not int
                or type(seen) is not int or not 0 <= at <= seen or label not in _LABELS):
            raise ValueError("Invalid event")
        previous = seq
        yield row


def _inspect(db, key):
    tables = _tables(db)
    marker = marker_store.received(db, *key)
    expected = marker["final_seq"] if marker else None
    timeline = _events(db, "ordered_events", key) if "ordered_events" in tables else iter(())

    # Match the two ordered streams in lockstep. Once the timeline ends,
    # keep checking receipts, including any stranded beyond the first gap.
    stored = visible = prefix = last = 0
    for receipt in _events(db, "received", key):
        stored += 1
        last = receipt[0]
        if last == prefix + 1:
            prefix += 1
        event = next(timeline, None)
        if event is not None:
            if event[0] != visible + 1 or event != receipt:
                raise ValueError("Invalid timeline prefix")
            visible += 1
    if next(timeline, None) is not None:
        raise ValueError("Timeline exceeds receipts")

    ready = prefix - visible
    missing = prefix + 1 if prefix < max(last, expected or 0) else None
    if expected is not None and last > expected:
        status = "CONFLICT"
    elif ready:
        status = "DRAIN"
    elif missing is not None:
        status = "GAP"
    elif expected is None:
        status = "OPEN"
    else:
        status = "COMPLETE"
    return dict(status=status, expected=expected, stored=stored, visible=visible,
                ready=ready, blocked=stored-prefix, missing=missing)


def audit(path, device, session):
    """Check one trusted receiver snapshot without creating or advancing a timeline.

    The receipt prefix starts at 1. Report only the first known hole, even
    when the marker or last receipt is billions of positions ahead.
    """
    try:
        source = Path(path).resolve(strict=True)
        if not source.is_file():
            raise ValueError("Expected a receiver file")
        uri = source.as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            return _inspect(db, (device, session))
    except (OSError, RuntimeError, TypeError, ValueError, sqlite3.Error):
        raise ValueError("Cannot verify receiver timeline") from None


def main():
    if len(sys.argv) != 4:
        print("Usage: timeline_check.py FILE DEVICE SESSION", file=sys.stderr)
        return 2
    try:
        result = audit(*sys.argv[1:])
    except ValueError:
        print("Cannot verify receiver timeline", file=sys.stderr)
        return 2
    print(json.dumps(result))
    return 0 if result["status"] == "COMPLETE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
