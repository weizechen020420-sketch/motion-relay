"""Freeze the last allocated sequence for a nonempty Motion Relay session.

AI-assisted lab. Use a trusted Outbox database and give each worker its own
connection. The seal describes allocation, not delivery or payload integrity.
Continue retries under the old key and open a new session for new recordings.
"""
import sqlite3

from outbox import IDENTIFIER, MAX_INT


def _install(db):
    if db.execute("""SELECT 1 FROM sqlite_temp_master WHERE name COLLATE NOCASE IN
                   ('outbox_streams', 'outbox_pending', 'session_seals') LIMIT 1""").fetchone():
        raise ValueError("Temporary object shadows a sender table")
    db.execute("""CREATE TABLE IF NOT EXISTS main.session_seals(
        device TEXT NOT NULL, session TEXT NOT NULL,
        final_seq INTEGER NOT NULL CHECK(typeof(final_seq)='integer' AND final_seq>0),
        PRIMARY KEY(device, session))""")
    # Guard both sides of an UPDATE and the INSERT phase of REPLACE/UPSERT.
    # Pending rows may be deleted for acknowledgement. Leases are unaffected.
    for table, actions in (("outbox_streams", ("INSERT", "UPDATE", "DELETE")),
                           ("outbox_pending", ("INSERT", "UPDATE")),
                           ("session_seals", ("INSERT", "UPDATE", "DELETE"))):
        for action in actions:
            keys = {"INSERT": ("NEW",), "UPDATE": ("OLD", "NEW"), "DELETE": ("OLD",)}[action]
            condition = " OR ".join(
                f"EXISTS (SELECT 1 FROM session_seals WHERE device={key}.device "
                f"AND session={key}.session)" for key in keys)
            # Only module constants enter the SQL. Refuse a conflicting trigger
            # rather than announcing a final number without freezing issuance.
            name = f"seal_{table}_{action.lower()}"
            definition = (f"CREATE TRIGGER {name} BEFORE {action} ON {table} "
                          f"WHEN {condition} BEGIN SELECT RAISE(ABORT, 'session sealed'); END")
            row = db.execute("""SELECT sql FROM main.sqlite_master
                WHERE type='trigger' AND name=? COLLATE NOCASE""", (name,)).fetchone()
            if row is None:
                db.execute(definition)
            elif row[0] != definition:
                raise ValueError("Conflicting seal trigger")


def seal(db: sqlite3.Connection, device: str, session: str) -> dict:
    """Return a stable end marker. Pending messages need not have arrived."""
    if not isinstance(db, sqlite3.Connection):
        raise ValueError("Expected an Outbox SQLite connection")
    if db.in_transaction:
        raise RuntimeError("Sealing requires an idle connection")
    key = device, session
    if not all(type(k) is str and IDENTIFIER.fullmatch(k) for k in key):
        raise ValueError("Invalid device or session")
    # Serialize with Outbox.enqueue before reading the counter. Use individual
    # statements so trigger installation rolls back with the rest of the seal.
    db.execute("BEGIN IMMEDIATE")
    try:
        row = db.execute("""SELECT last_seq FROM main.outbox_streams
            WHERE device=? AND session=?""", key).fetchone()
        if row is None or type(row[0]) is not int or not 1 <= row[0] <= MAX_INT:
            raise ValueError("No valid issued sequence")
        final = row[0]
        _install(db)
        lookup = """SELECT final_seq FROM main.session_seals
            WHERE device=? AND session=?"""
        saved = db.execute(lookup, key).fetchone()
        if saved is None:
            db.execute("""INSERT INTO main.session_seals(device, session, final_seq)
                VALUES (?, ?, ?)""", (*key, final))
            saved = db.execute(lookup, key).fetchone()
        if saved is None or saved[0] != final:
            raise ValueError("Seal differs from allocation counter")
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    return dict(device=device, session=session, final_seq=final)
