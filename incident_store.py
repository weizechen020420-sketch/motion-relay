"""AI-assisted, local incident history for trusted progress.report observations.

Use a dedicated path for each receiver, schedule and timeout. The private
ledger retains aliases, times, statuses and comparison digests. It does not
retain event payloads, contact details or raw device and session names.
"""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

from arrival_audit import _schedule, _second


_ALERTS = {"SILENT", "STALLED", "CONFLICT"}
_STATES = _ALERTS | {"ACTIVE", "WAITING", "COMPLETE"}
_APP_ID = 0x4D524931  # MRI1, Motion Relay incident ledger version 1


def _digest(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _validate(roster, snapshot):
    schedule = _schedule(roster)
    if type(snapshot) is not dict or snapshot.keys() != {"observed", "timeout", "alerts", "sessions"}:
        raise ValueError("Expected a progress report")
    now = _second(snapshot["observed"])
    timeout = _second(snapshot["timeout"])
    if not timeout or type(snapshot["sessions"]) is not list:
        raise ValueError("Invalid timeout or sessions")
    states = {}
    for row in snapshot["sessions"]:
        if type(row) is not dict:
            raise ValueError("Invalid session")
        ref, status = row.get("ref"), row.get("status")
        if type(ref) is not str or ref not in schedule or ref in states:
            raise ValueError("Unexpected or repeated reference")
        if type(status) is not str or status not in _STATES:
            raise ValueError("Unknown status")
        states[ref] = status
    alerts = [ref for ref in states if states[ref] in _ALERTS]
    if states.keys() != schedule.keys() or snapshot["alerts"] != alerts:
        raise ValueError("Incomplete or inconsistent progress report")
    return now, states, _digest([schedule, timeout]), _digest(snapshot)


def _schema(db, create=False):
    app_id = db.execute("PRAGMA application_id").fetchone()[0]
    objects = set(db.execute("SELECT type, name FROM sqlite_master"))
    if create and not objects and app_id == 0:
        db.execute(f"PRAGMA application_id={_APP_ID}")
        db.execute("""CREATE TABLE incident_cursor(
            id INTEGER PRIMARY KEY CHECK(id=1), config TEXT NOT NULL,
            observed INTEGER NOT NULL, digest TEXT NOT NULL)""")
        db.execute("""CREATE TABLE incident_events(
            id INTEGER PRIMARY KEY, ref TEXT NOT NULL, episode INTEGER NOT NULL,
            kind TEXT NOT NULL, status TEXT NOT NULL, at INTEGER NOT NULL)""")
        db.execute("CREATE INDEX incident_by_ref ON incident_events(ref, id)")
        return True
    if app_id != _APP_ID or objects != {
            ("table", "incident_cursor"), ("table", "incident_events"), ("index", "incident_by_ref")}:
        raise ValueError("Expected a dedicated incident ledger")
    return False


def _transition(db, ref, status, now):
    previous = db.execute("""SELECT episode, status FROM incident_events
                             WHERE ref=? ORDER BY id DESC LIMIT 1""", (ref,)).fetchone()
    episode, old = previous or (0, None)
    if old == status:
        return None
    if old in _ALERTS:
        kind = "CHANGE" if status in _ALERTS else "RECOVER"
    elif status in _ALERTS:
        kind = "OPEN"
        episode += 1
    else:
        return None
    event = dict(ref=ref, episode=episode, kind=kind, status=status, at=now)
    db.execute("""INSERT INTO incident_events(ref, episode, kind, status, at)
                  VALUES (:ref, :episode, :kind, :status, :at)""", event)
    return event


def record(path, roster, snapshot):
    """Atomically append changes and advance time even for a quiet observation."""
    try:
        now, states, config, digest = _validate(roster, snapshot)
        target = Path(path).resolve()
        fresh = not target.exists() or target.stat().st_size == 0
        uri = target.as_uri() + "?mode=rwc"
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db, db:
            db.execute("PRAGMA synchronous=FULL")
            # Serialize the replay decision and all writes, including initial setup.
            db.execute("BEGIN IMMEDIATE")
            if _schema(db, create=fresh):
                db.execute("INSERT INTO incident_cursor VALUES (1, ?, ?, ?)", (config, now, digest))
            else:
                last = db.execute("SELECT config, observed, digest FROM incident_cursor WHERE id=1").fetchone()
                if not last or config != last[0]:
                    raise ValueError("Missing cursor or changed roster or timeout")
                if now < last[1] or (now == last[1] and digest != last[2]):
                    raise ValueError("Stale or conflicting observation")
                if now == last[1]:
                    return []
                db.execute("UPDATE incident_cursor SET observed=?, digest=? WHERE id=1", (now, digest))
            changes = []
            for ref in sorted(states):
                event = _transition(db, ref, states[ref], now)
                if event is not None:
                    changes.append(event)
            return changes
    except (OSError, RuntimeError, TypeError, sqlite3.Error) as error:
        raise ValueError("Cannot record an incident observation") from error


def history(path):
    """Return committed transitions from one snapshot, in insertion order."""
    try:
        uri = Path(path).resolve(strict=True).as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
            db.execute("BEGIN")
            _schema(db)
            rows = db.execute("SELECT ref, episode, kind, status, at FROM incident_events ORDER BY id")
            return [dict(ref=ref, episode=n, kind=k, status=s, at=t) for ref, n, k, s, t in rows]
    except (OSError, RuntimeError, TypeError, sqlite3.Error) as error:
        raise ValueError("Cannot read the incident history") from error
