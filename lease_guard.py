"""Optional transactional guard against an old sender deleting a claimed event.

Use a dedicated, idle SQLite connection to the sender database. Stop old
consumers during rollout. This trigger cannot prevent duplicate network
requests or a legacy acknowledgement of an event that has no lease.
"""


class GuardError(RuntimeError):
    """The existing schema or queue state precludes this migration."""


_TRIGGER = """CREATE TRIGGER motion_relay_guard
BEFORE DELETE ON outbox_pending
WHEN EXISTS (
    SELECT 1 FROM outbox_leases
    WHERE device = OLD.device AND session = OLD.session AND seq = OLD.seq
)
BEGIN
    SELECT RAISE(ABORT, 'leased event');
END"""

# Each tuple specifies the exact column order, declared type, NOT NULL and
# primary-key position used by Outbox and LeasedOutbox.
_STREAM = (("device", "TEXT", 1, 1), ("session", "TEXT", 1, 2))
_EVENT = _STREAM + (("seq", "INTEGER", 1, 3),)
_TABLES = {
    "outbox_streams": _STREAM + (("last_seq", "INTEGER", 1, 0),),
    "outbox_pending": _EVENT + (("at", "INTEGER", 1, 0), ("label", "TEXT", 1, 0)),
    "outbox_leases": _EVENT + (
        ("owner", "TEXT", 1, 0), ("generation", "INTEGER", 1, 0),
        ("issued", "INTEGER", 1, 0), ("expires", "INTEGER", 1, 0)),
}


def _installed(db):
    if db.execute("""SELECT 1 FROM sqlite_temp_master WHERE name COLLATE NOCASE IN
                     ('outbox_streams', 'outbox_pending', 'outbox_leases',
                      'motion_relay_guard') LIMIT 1""").fetchone():
        raise GuardError("Temporary object shadows the sender schema")
    for table, expected in _TABLES.items():
        row = db.execute("""SELECT sql FROM main.sqlite_master
                            WHERE type='table' AND name=?""", (table,)).fetchone()
        if not row or not row[0] or not row[0].upper().startswith("CREATE TABLE "):
            raise GuardError("Missing or invalid table: " + table)
        # Names come only from the fixed schema above. SQLite before 3.26
        # has no table_xinfo or generated columns on normal tables.
        fields = db.execute(f"PRAGMA main.table_xinfo({table})").fetchall()
        if not fields:
            fields = db.execute(f"PRAGMA main.table_info({table})").fetchall()
        actual = tuple((f[1], f[2].upper(), f[3], f[5]) for f in fields)
        if actual != expected or any(len(f) > 6 and f[6] for f in fields):
            raise GuardError("Incompatible schema: " + table)
    existing = db.execute("""SELECT type, sql FROM main.sqlite_master
                              WHERE name = 'motion_relay_guard' COLLATE NOCASE""").fetchall()
    if existing and (len(existing) != 1 or tuple(existing[0]) != ("trigger", _TRIGGER)):
        raise GuardError("Conflicting definition of motion_relay_guard")
    return bool(existing)


def set_guard(db, enabled, *, dry_run=False):
    """Plan or apply one migration across all streams, without modifying events.

    Dry runs take the same writer lock and return the intended state. A
    later application rechecks the entire plan under a fresh lock. Never
    discard expired leases on rollback: a future claimant needs the generation.
    """
    if type(enabled) is not bool or type(dry_run) is not bool:
        raise GuardError("enabled and dry_run must be booleans")
    if db.in_transaction:
        raise GuardError("Use an idle connection outside a transaction")
    db.execute("BEGIN IMMEDIATE")
    try:
        installed = _installed(db)
        pending = db.execute("SELECT COUNT(*) FROM main.outbox_pending").fetchone()[0]
        leases = db.execute("SELECT COUNT(*) FROM main.outbox_leases").fetchone()[0]
        if db.execute("""SELECT 1 FROM main.outbox_leases AS l
                         LEFT JOIN main.outbox_pending AS p USING (device, session, seq)
                         WHERE p.seq IS NULL LIMIT 1""").fetchone():
            raise GuardError("Orphan lease without a pending event")
        if not enabled and leases:
            raise GuardError("Drain all leases before rollback, including expired leases")
        changed = installed != enabled
        if changed and not dry_run:
            db.execute(_TRIGGER if enabled else "DROP TRIGGER main.motion_relay_guard")
        db.execute("ROLLBACK" if dry_run else "COMMIT")
        return dict(enabled=enabled, changed=changed, pending=pending, leases=leases)
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
