"""Durable sender receipts and receiver end markers for the AI-assisted lab.

A sealed session remains eligible for retries until the matching receipt is
committed. Reading pending work does not claim it. Concurrent senders may
retry the same marker. No network operation belongs inside a transaction.
"""
from contextlib import contextmanager

from outbox import IDENTIFIER, MAX_INT


def _key(device, session):
    if not all(type(k) is str and IDENTIFIER.fullmatch(k) for k in (device, session)):
        raise ValueError("Invalid stream")
    return device, session


def validate(marker):
    """Return an exact, type-checked copy of a session marker."""
    if type(marker) is not dict or set(marker) != {"device", "session", "final_seq"}:
        raise ValueError("Invalid marker fields")
    device, session = _key(marker["device"], marker["session"])
    final = marker["final_seq"]
    if type(final) is not int or not 1 <= final <= MAX_INT:
        raise ValueError("Invalid final sequence")
    return dict(device=device, session=session, final_seq=final)


@contextmanager
def _transaction(db, *, write=False):
    if db.in_transaction:
        if write:
            raise RuntimeError("An idle connection is required")
        yield  # A read may use the caller's snapshot without taking ownership.
        return
    db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    try:
        yield
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def _lookup(db, table, key):
    # The only table names here are module constants, never wire fields.
    if not db.execute("""SELECT 1 FROM main.sqlite_master
                         WHERE type='table' AND name=? COLLATE NOCASE""", (table,)).fetchone():
        return None
    row = db.execute(f"""SELECT final_seq FROM main.{table}
                         WHERE device=? AND session=?""", key).fetchone()
    if row is None:
        return None
    return validate(dict(device=key[0], session=key[1], final_seq=row[0]))


def _record(db, table, marker):
    key = marker["device"], marker["session"]
    db.execute(f"""CREATE TABLE IF NOT EXISTS main.{table}(
        device TEXT NOT NULL, session TEXT NOT NULL,
        final_seq INTEGER NOT NULL CHECK(typeof(final_seq)='integer' AND final_seq>0),
        PRIMARY KEY(device, session))""")
    saved = _lookup(db, table, key)
    if saved is not None:
        return 200 if saved == marker else 409
    db.execute(f"INSERT INTO main.{table}(device, session, final_seq) VALUES (?, ?, ?)",
               (*key, marker["final_seq"]))
    if _lookup(db, table, key) != marker:
        raise RuntimeError("Marker was not stored")
    return 201


def pending(db, device, session):
    """Read the original seal until the sender has a matching durable ACK."""
    key = _key(device, session)
    with _transaction(db):
        marker = _lookup(db, "session_seals", key)
        if marker is None or _lookup(db, "marker_acks", key) == marker:
            return None
        return marker


def confirm(db, marker):
    """Remember a validated success reply only for an exact local seal."""
    marker = validate(marker)
    key = marker["device"], marker["session"]
    with _transaction(db, write=True):
        if _lookup(db, "session_seals", key) != marker:
            return False
        return _record(db, "marker_acks", marker) in (200, 201)


def accept(db, marker):
    """Commit the first value, acknowledge an identical retry or reject drift."""
    marker = validate(marker)
    with _transaction(db, write=True):
        return _record(db, "received_markers", marker)


def received(db, device, session):
    """Look up a committed end marker on the receiver, if available."""
    key = _key(device, session)
    with _transaction(db):
        return _lookup(db, "received_markers", key)
