"""Build a contiguous local timeline from a trusted, append-only Motion Relay inbox.

This AI-assisted example owns ordered_events and its triggers. Start with a fresh
projection. It does not repair old tables, audit source edits or deliver events
to external services. Each worker needs its own SQLite connection.
"""
import sqlite3


def _prepare(db):
    # Keep these statements inside the caller's transaction. executescript()
    # could implicitly commit before installing the guards.
    db.execute("""
        CREATE TABLE IF NOT EXISTS ordered_events(
            device TEXT NOT NULL, session TEXT NOT NULL,
            seq INTEGER NOT NULL CHECK(typeof(seq) = 'integer' AND seq >= 1),
            at INTEGER NOT NULL, label TEXT NOT NULL, first_seen INTEGER NOT NULL,
            PRIMARY KEY(device, session, seq)
        )""")
    # Enforce the prefix on write instead of recounting the stream on each poll.
    db.execute("""
        CREATE TRIGGER IF NOT EXISTS ordered_events_append
        BEFORE INSERT ON ordered_events
        WHEN NEW.seq != 1 + COALESCE((
            SELECT seq FROM ordered_events
            WHERE device = NEW.device AND session = NEW.session
            ORDER BY seq DESC LIMIT 1
        ), 0)
        BEGIN
            SELECT RAISE(ABORT, 'ordered_events requires the next sequence');
        END""")
    for action in ("UPDATE", "DELETE"):
        db.execute(f"""
            CREATE TRIGGER IF NOT EXISTS ordered_events_no_{action}
            BEFORE {action} ON ordered_events
            BEGIN
                SELECT RAISE(ABORT, 'ordered_events is append-only');
            END""")


def drain(db: sqlite3.Connection, device: str, session: str, batch: int = 100) -> list[int]:
    """Commit up to batch new consecutive events and return their sequence numbers.

    Start at 1 per device/session. Stop at the first missing number, even if it
    never arrives. An empty list can mean either a gap or no new data. Read the
    durable table with ORDER BY seq after a crash. Never infer order from rowid,
    first_seen, the device clock, or which worker returned first.
    """
    if db.in_transaction:
        raise RuntimeError("drain needs an idle connection")
    if not all(type(key) is str and key for key in (device, session)):
        raise ValueError("device and session must be nonempty strings")
    if type(batch) is not int or not 1 <= batch <= 1000:
        raise ValueError("batch must be an integer from 1 to 1000")

    stream = (device, session)
    appended = []
    # Acquire the writer lock before checking the tail. A second consumer
    # either sees our committed prefix or encounters a normal SQLite lock error.
    db.execute("BEGIN IMMEDIATE")
    try:
        _prepare(db)
        tail = db.execute("""
            SELECT seq FROM ordered_events WHERE device=? AND session=?
            ORDER BY seq DESC LIMIT 1""", stream).fetchone()
        last = tail[0] if tail is not None else 0
        rows = db.execute("""
            SELECT seq, at, label, first_seen FROM received
            WHERE device=? AND session=? AND seq>?
            ORDER BY seq LIMIT ?""", (*stream, last, batch)).fetchall()
        for seq, at, label, first_seen in rows:
            if type(seq) is not int:
                raise ValueError("received sequence must be an integer")
            if seq != last + 1:
                break
            db.execute("""
                INSERT INTO ordered_events(device, session, seq, at, label, first_seen)
                VALUES (?, ?, ?, ?, ?, ?)""", (*stream, seq, at, label, first_seen))
            appended.append(seq)
            last = seq
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    return appended
