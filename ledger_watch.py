"""Detect commits during a two-ledger review on trusted local SQLite files.

The caller must finish all reads before calling changed(). This is an
optimistic check, not a lock. A later commit or a transient path swap that
is undone before inspection can escape detection. SQLite may manage WAL
sidecars even though both observer connections are read-only.
"""
from contextlib import closing, contextmanager, ExitStack
from pathlib import Path
import sqlite3
import stat


_ERRORS = (OSError, sqlite3.Error, TypeError, ValueError, RuntimeError, OverflowError)


def _identity(path):
    target = path.resolve(strict=True)
    info = target.stat()
    if not stat.S_ISREG(info.st_mode) or not info.st_ino or not info.st_size:
        raise ValueError("Expected a nonempty regular database file")
    return target, info.st_dev, info.st_ino


def _version(db):
    # Exhaust the statement so it cannot keep a read snapshot open.
    rows = db.execute("PRAGMA main.data_version").fetchall()
    if len(rows) != 1 or len(rows[0]) != 1 or type(rows[0][0]) is not int:
        raise ValueError("Missing SQLite data version")
    return rows[0][0]


def _observe(stack, target):
    db = stack.enter_context(closing(sqlite3.connect(
        target.as_uri() + "?mode=ro", uri=True, isolation_level=None, timeout=2)))
    db.execute("PRAGMA query_only=ON")
    if db.execute("PRAGMA query_only").fetchall() != [(1,)]:
        raise ValueError("Missing SQLite query-only mode")
    db.execute("SELECT count(*) FROM main.sqlite_master").fetchall()
    return db


@contextmanager
def watch(sender, receiver):
    """Yield a zero-argument drift check valid inside this context only.

    Compare each data_version with its own baseline on the same idle
    connection. Never compare values belonging to different connections.
    Invalid observations raise ValueError without exposing file paths.
    """
    with ExitStack() as stack:
        try:
            paths = Path(sender), Path(receiver)
            identities = tuple(map(_identity, paths))
            if identities[0][1:] == identities[1][1:]:
                raise ValueError("Expected distinct ledgers")
            observers = [_observe(stack, entry[0]) for entry in identities]
            baseline = tuple(map(_version, observers))
            if tuple(map(_identity, paths)) != identities:
                raise ValueError("Unstable ledger paths")
        except _ERRORS:
            raise ValueError("Cannot observe both ledgers") from None

        def changed():
            try:
                current = tuple(map(_version, observers))
                return current != baseline or tuple(map(_identity, paths)) != identities
            except _ERRORS:
                raise ValueError("Cannot verify ledger stability") from None

        yield changed
