"""Read-only delivery audit for two quiescent Motion Relay ledgers.

Each stream must allocate contiguous IDs starting at 1 and retain its counter.
Use complete inbox history, or a retention policy could look like missing data.
A transaction gives a stable read of each file, not a distributed snapshot.
Pause writers or provide a coordinated pair of snapshots before reconciling.
"""
from contextlib import closing
from pathlib import Path
import sqlite3

from relay import LABELS


_STREAM = (("device", "TEXT", 1), ("session", "TEXT", 2))
_EVENT = _STREAM + (("seq", "INTEGER", 3), ("at", "INTEGER", 0), ("label", "TEXT", 0))
_TABLES = (
    ("main", "outbox_streams", _STREAM + (("last_seq", "INTEGER", 0),)),
    ("main", "outbox_pending", _EVENT),
    ("inbox", "received", _EVENT + (("first_seen", "INTEGER", 0),)),
)


def _validate(db):
    # All SQL identifiers here come from the fixed schema above.
    for schema, name, shape in _TABLES:
        table = f"{schema}.{name}"
        row = db.execute(f"SELECT sql FROM {schema}.sqlite_master "
                         "WHERE type='table' AND name=?", (name,)).fetchone()
        if not row or not row[0] or not row[0].upper().startswith("CREATE TABLE "):
            raise ValueError("Missing ledger table")
        fields = db.execute(f"PRAGMA {schema}.table_xinfo({name})").fetchall()
        if not fields:  # SQLite 3.24 and 3.25
            fields = db.execute(f"PRAGMA {schema}.table_info({name})").fetchall()
        if (tuple((f[1], f[2].upper(), f[5]) for f in fields) != shape
                or any(not f[3] or (len(f) > 6 and f[6]) for f in fields)):
            raise ValueError("Incompatible ledger schema")

        checks = []
        for column in ("device", "session"):
            checks.append(f"""typeof({column})='text' AND length({column}) BETWEEN 1 AND 32
                AND instr({column},char(0))=0 AND {column} GLOB '[a-z]*'
                AND {column} NOT GLOB '*[^a-z0-9_-]*'""")
        labels = ()
        if name == "outbox_streams":
            checks.append("typeof(last_seq)='integer' AND last_seq>=1")
        else:
            labels = (*LABELS, "review")
            checks.extend(("typeof(seq)='integer' AND seq>=1",
                           "typeof(at)='integer' AND at>=0",
                           "typeof(label)='text' AND label COLLATE BINARY IN ("
                           + ",".join("?" for _ in labels) + ")"))
            if name == "received":
                checks.append("typeof(first_seen)='integer' AND first_seen>=at")
        valid = " AND ".join(checks)
        if db.execute(f"SELECT 1 FROM {table} WHERE NOT ({valid}) LIMIT 1", labels).fetchone():
            raise ValueError("Invalid ledger value")


def _counts(db):
    _validate(db)
    # Keep counters in Python integers. Two valid streams can overflow SUM().
    issued = sum(n for n, in db.execute("SELECT last_seq FROM main.outbox_streams"))
    stored, = db.execute("SELECT COUNT(*) FROM inbox.received").fetchone()
    unexpected, = db.execute("""
        SELECT COUNT(*) FROM inbox.received r
        LEFT JOIN main.outbox_streams s USING (device, session)
        WHERE s.last_seq IS NULL OR r.seq > s.last_seq""").fetchone()
    invalid, unsent, awaiting_ack, conflict = db.execute("""
        SELECT COUNT(CASE WHEN s.last_seq IS NULL OR p.seq > s.last_seq THEN 1 END),
               COUNT(CASE WHEN r.seq IS NULL THEN 1 END),
               COUNT(CASE WHEN p.at=r.at AND p.label=r.label COLLATE BINARY THEN 1 END),
               COUNT(CASE WHEN p.at<>r.at OR p.label<>r.label COLLATE BINARY THEN 1 END)
        FROM main.outbox_pending p
        LEFT JOIN main.outbox_streams s USING (device, session)
        LEFT JOIN inbox.received r USING (device, session, seq)""").fetchone()
    if invalid:
        raise ValueError("Pending event outside its stream")
    # Count the complement instead of generating the sequence range.
    confirmed = stored - unexpected - awaiting_ack - conflict
    missing = issued - (stored - unexpected) - unsent
    if min(confirmed, missing) < 0:
        raise ValueError("Inconsistent ledger counts")
    if missing or conflict or unexpected:
        verdict = "INVESTIGATE"
    elif awaiting_ack or unsent:
        verdict = "PENDING"
    elif not issued:
        verdict = "EMPTY"
    else:
        verdict = "MATCHED"
    return dict(issued=issued, stored=stored, confirmed=confirmed, awaiting_ack=awaiting_ack,
                unsent=unsent, missing=missing, conflict=conflict, unexpected=unexpected,
                verdict=verdict)


def reconcile(sender, receiver):
    """Return aggregate counts only. No repair or replay is attempted.

    'confirmed' means an issued key exists only in the inbox. Its original
    payload is no longer in the pending table, so it cannot be compared.
    'unsent' means pending without a receipt, even if delivery was attempted.
    """
    try:
        source = Path(sender).resolve(strict=True)
        target = Path(receiver).resolve(strict=True)
        if not source.is_file() or not target.is_file() or source.samefile(target):
            raise ValueError("Expected two regular files")
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("ATTACH DATABASE ? AS inbox", (target.as_uri() + "?mode=ro",))
            db.execute("BEGIN")
            return _counts(db)
    except (OSError, sqlite3.Error, TypeError, ValueError, RuntimeError):
        raise ValueError("Cannot reconcile the two ledgers") from None
