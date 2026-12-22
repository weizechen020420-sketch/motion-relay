"""AI-assisted live snapshots of trusted Motion Relay SQLite outboxes.

Each reader sees one committed state, including the WAL. Readers start separately.
Pause writers before a final comparison. A match cannot establish delivery or
authorize restarting an old sender. Long reads may delay checkpoints or writers.
SQLite may create WAL sidecars even for a read-only connection. Leave them intact.

Use an exclusive destination directory on a filesystem supporting hard links.
Publication refuses collisions but does not guarantee survival of a power loss.
The copy contains all private data. Comparison holds a table's rows in memory,
ignores implicit rowids and page layout, and requires identical schema SQL.
"""
from collections import Counter
from contextlib import closing, contextmanager
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

from lease_guard import _TABLES
from outbox import IDENTIFIER, _payload_ok


def _identifier(value):
    return isinstance(value, str) and IDENTIFIER.fullmatch(value)


def _positive(value):
    return type(value) is int and value > 0


def _validate(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("Integrity check failed")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Broken reference")

    # Match the sender's ordinary tables, including NOT NULL and key order.
    tables = dict(db.execute("SELECT name, sql FROM sqlite_master WHERE type='table'"))
    for name, expected in _TABLES.items():
        if name == "outbox_leases" and name not in tables:
            continue
        if not (tables.get(name) or "").upper().startswith("CREATE TABLE "):
            raise ValueError("Missing sender table")
        fields = db.execute(f"PRAGMA table_xinfo({name})").fetchall()
        if not fields:  # Older SQLite without table_xinfo.
            fields = db.execute(f"PRAGMA table_info({name})").fetchall()
        shape = tuple((f[1], f[2].upper(), f[3], f[5]) for f in fields)
        if shape != expected or any(len(f) > 6 and f[6] for f in fields):
            raise ValueError("Invalid sender schema")

    for device, session, last in db.execute("SELECT * FROM outbox_streams"):
        if not (_identifier(device) and _identifier(session) and _positive(last)):
            raise ValueError("Invalid sender counter")
    rows = db.execute("""
        SELECT p.seq, p.at, p.label, s.last_seq FROM outbox_pending p
        LEFT JOIN outbox_streams s USING (device, session)""")
    for seq, at, label, last in rows:
        if last is None or not _positive(seq) or seq > last or not _payload_ok(label, at):
            raise ValueError("Invalid pending event")
    if "outbox_leases" in tables:
        rows = db.execute("""
            SELECT l.owner, l.generation, l.issued, l.expires, p.seq FROM outbox_leases l
            LEFT JOIN outbox_pending p USING (device, session, seq)""")
        for owner, generation, issued, expires, seq in rows:
            if not (seq is not None and _identifier(owner) and _positive(generation)
                    and type(issued) is int and type(expires) is int and 0 <= issued < expires):
                raise ValueError("Invalid lease")


def _input(path):
    path = Path(path).resolve(strict=True)
    if not path.is_file():
        raise ValueError("Expected a regular file")
    return path


@contextmanager
def _reader(path):
    uri = path.as_uri() + "?mode=ro&cache=private"
    with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        # BEGIN alone is deferred. The first read pins this view through backup.
        db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        _validate(db)
        yield db


def _rows(db, table):
    # Quote identifiers from sqlite_master. Preserve duplicates, storage classes
    # and embedded NULs that a textual SQL dump could lose.
    name = table.replace('"', '""')
    rows = db.execute(f'SELECT * FROM main."{name}"')
    return Counter(tuple((type(v), v) for v in row) for row in rows)


def _equal(left, right):
    for pragma in ("user_version", "application_id"):
        sql = "PRAGMA " + pragma
        if left.execute(sql).fetchone() != right.execute(sql).fetchone():
            return False
    sql = "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"
    schema = left.execute(sql).fetchall()
    if schema != right.execute(sql).fetchall():
        return False
    return all(_rows(left, name) == _rows(right, name)
               for kind, name, _, _ in schema if kind == "table")


def _sidecars(path):
    return tuple(path.with_name(path.name + suffix) for suffix in ("-wal", "-shm", "-journal"))


def _unused(path):
    for candidate in (path, *_sidecars(path)):
        try:
            candidate.lstat()  # Includes dangling symlinks. Fail closed on other errors.
        except FileNotFoundError:
            continue
        raise ValueError("Destination occupied")


def snapshot(source: Path, destination: Path) -> None:
    """Create and verify a new standalone sender file. Never replace a file."""
    try:
        source = _input(source)
        target = Path(destination)
        target = target.parent.resolve(strict=True) / target.name
        if target in _sidecars(source):
            raise ValueError("Reserved sender path")
        _unused(target)
        with _reader(source) as live, TemporaryDirectory(dir=target.parent) as folder:
            temp = Path(folder) / "snapshot.sqlite"
            temp.touch(mode=0o600, exist_ok=False)
            with closing(sqlite3.connect(temp)) as output:
                live.backup(output)
                if output.execute("PRAGMA journal_mode=DELETE").fetchone() != ("delete",):
                    raise ValueError("Cannot detach WAL")
            if any(p.exists() for p in _sidecars(temp)):
                raise ValueError("Unexpected sidecar")
            with _reader(temp) as saved:
                if not _equal(live, saved):
                    raise ValueError("Snapshot differs")
            _unused(target)
            os.link(temp, target)  # Atomically fails if the target was taken.
    except (OSError, sqlite3.Error, TypeError, ValueError, RuntimeError):
        raise ValueError("Cannot create a verified outbox snapshot") from None


def compare(source: Path, copy: Path) -> bool:
    """Compare two distinct validated sender files, including any other tables."""
    try:
        source, copy = _input(source), _input(copy)
        if source.samefile(copy) or source in _sidecars(copy) or copy in _sidecars(source):
            raise ValueError("Expected distinct files")
        with _reader(source) as live, _reader(copy) as saved:
            return _equal(live, saved)
    except (OSError, sqlite3.Error, TypeError, ValueError, RuntimeError):
        raise ValueError("Cannot compare outbox files") from None


def main():
    args = sys.argv[1:]
    if len(args) != 3 or args[0] not in ("snapshot", "compare"):
        print("Usage: python3 -B backup.py snapshot|compare SOURCE COPY", file=sys.stderr)
        return 2
    try:
        if args[0] == "snapshot":
            snapshot(Path(args[1]), Path(args[2]))
            print("SAVED")
        elif compare(Path(args[1]), Path(args[2])):
            print("MATCH")
        else:
            print("DIFFERENT")
            return 1
    except ValueError:
        print("INVALID", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
