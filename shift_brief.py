"""Read a shift from the local incident ledger. AI-assisted engineering demo."""
from contextlib import closing
from pathlib import Path
import re
import sqlite3

from arrival_audit import _REF, _second
from incident_store import _ALERTS, _STATES, _schema


def _watermark(db):
    _schema(db)
    rows = db.execute("SELECT id, observed, config, digest FROM incident_cursor").fetchmany(2)
    if len(rows) != 1 or rows[0][0] != 1:
        raise ValueError("Expected one observation cursor")
    _, observed, config, digest = rows[0]
    for value in (config, digest):
        if type(value) is not str or not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError("Invalid observation cursor")
    return _second(observed)


def _validated(db, observed):
    """Check the append order and the episode state machine for each alias."""
    previous = {}
    last_at = -1
    rows = db.execute("SELECT id, ref, episode, kind, status, at FROM incident_events ORDER BY id")
    for expected_id, (row_id, ref, episode, kind, status, at) in enumerate(rows, 1):
        if (row_id != expected_id or type(ref) is not str or not _REF.fullmatch(ref)
                or type(episode) is not int or status not in _STATES
                or not last_at <= _second(at) <= observed):
            raise ValueError("Invalid incident row")
        number, old, changed_at = previous.get(ref, (0, None, -1))
        if old in _ALERTS:
            expected = "CHANGE" if status in _ALERTS else "RECOVER"
        else:
            expected = "OPEN"
            number += 1
            if status not in _ALERTS:
                raise ValueError("Expected an alert")
        if kind != expected or episode != number or old == status or at <= changed_at:
            raise ValueError("Invalid incident transition")
        previous[ref] = (episode, status, at)
        last_at = at
        yield dict(ref=ref, episode=episode, kind=kind, status=status, at=at)


def _carry(active):
    return [active[ref].copy() for ref in sorted(active)]


def brief(path, start, end):
    """Summarize (start, end] in Unix seconds from a single read-only snapshot.

    Carry lists show the last recorded alert per unresolved reference, including
    changes of reason. The cursor bounds reporting but cannot prove that polls
    were continuous. A quiet shift does not establish healthy device coverage.
    """
    if _second(start) >= _second(end):
        raise ValueError("Expected a nonempty shift")
    try:
        uri = Path(path).resolve(strict=True).as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
            db.execute("BEGIN")
            observed = _watermark(db)
            if observed < end:
                raise ValueError("Journal has not reached the shift boundary")
            active, changes = {}, []
            incoming = None
            for event in _validated(db, observed):
                if event["at"] > end:
                    continue
                if event["at"] > start:
                    if incoming is None:
                        incoming = _carry(active)
                    changes.append(event)
                ref = event["ref"]
                if event["kind"] == "RECOVER":
                    active.pop(ref)
                else:
                    active[ref] = event
            if incoming is None:
                incoming = _carry(active)
            return dict(start=start, end=end, carry_in=incoming,
                        changes=changes, carry_out=_carry(active))
    except (OSError, RuntimeError, TypeError, sqlite3.Error) as error:
        raise ValueError("Cannot read the shift journal") from error
