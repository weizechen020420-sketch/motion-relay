"""Exercise the public backup API and CLI against real sender databases."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

import backup
from lease_guard import set_guard
from leased_outbox import LeasedOutbox
from outbox import Outbox


SIDECARS = ("-wal", "-shm", "-journal")


class TestBackup(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / "发送 #1%.sqlite"
        self.copy = self.root / "copy #2%.sqlite"

    def test_wal_snapshot_sees_committed_rows_during_write(self):
        with closing(LeasedOutbox(self.source)) as box:
            db = box.db
            self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
            db.execute("PRAGMA wal_autocheckpoint=0")
            set_guard(db, True)
            msg = box.enqueue("walk", 17)
            lease = box.claim("worker", 20, 10)
            self.assertGreater(Path(str(self.source) + "-wal").stat().st_size, 32)
            version = db.execute("PRAGMA data_version").fetchone()
            # A separate reader must see both rows even during this partial ack.
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM outbox_leases")
            self.assertIsNone(backup.snapshot(self.source, self.copy))
            self.assertIs(backup.compare(self.source, self.copy), True)
            self.assertTrue(db.in_transaction)
            db.rollback()
            self.assertEqual(db.execute("PRAGMA data_version").fetchone(), version)
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone(), ("wal",))
            self.assertTrue(box.complete(lease, 201, 21))
            self.assertIs(backup.compare(self.source, self.copy), False)

        for suffix in SIDECARS:
            self.assertFalse(Path(str(self.copy) + suffix).exists())
        # Move the single database file and use it independently of the source.
        moved = self.copy.rename(self.root / "restored.sqlite")
        with closing(sqlite3.connect(moved)) as db:
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone(), ("delete",))
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            with self.assertRaisesRegex(sqlite3.IntegrityError, "leased event"):
                db.execute("DELETE FROM outbox_pending")
        with closing(LeasedOutbox(moved)) as restored:
            self.assertEqual(restored.pending(), [msg])
            self.assertIsNone(restored.claim("another", 29, 1))
            self.assertTrue(restored.complete(lease, 200, 29))
            self.assertEqual(restored.enqueue("review", 30).seq, 2)

    def test_commit_after_reader_pin_stays_out_of_snapshot(self):
        with closing(Outbox(self.source)) as writer:
            self.assertEqual(writer.db.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
            first = writer.enqueue("walk", 1)
            validate = backup._validate

            def concurrent_commit(reader):
                validate(reader)
                if writer.next_seq() == 2:
                    # Hook only the timing. The commit and snapshot both use real SQLite.
                    writer.enqueue("review", 2)

            with patch.object(backup, "_validate", concurrent_commit):
                backup.snapshot(self.source, self.copy)
            self.assertEqual(writer.next_seq(), 3)
            self.assertFalse(backup.compare(self.source, self.copy))
            with closing(Outbox(self.copy)) as saved:
                self.assertEqual(saved.pending(), [first])
                self.assertEqual(saved.next_seq(), 2)

    def test_ack_only_and_counter_only_changes(self):
        with closing(Outbox(self.source)) as box:
            msg = box.enqueue("review", 1)
            backup.snapshot(self.source, self.copy)
            self.assertTrue(box.ack(msg, 200))
            self.assertIs(backup.compare(self.source, self.copy), False)
            drained = self.root / "drained.sqlite"
            backup.snapshot(self.source, drained)
            self.assertIs(backup.compare(self.source, drained), True)
            self.assertTrue(box.ack(box.enqueue("walk", 2), 201))
            self.assertIs(backup.compare(self.source, drained), False)
        with closing(Outbox(drained)) as restored:
            self.assertEqual(restored.pending(), [])
            self.assertEqual(restored.enqueue("walk", 3).seq, 2)

    def test_reclaimed_lease_changes_without_moving_event(self):
        with closing(LeasedOutbox(self.source)) as box:
            msg = box.enqueue("walk", 1)
            old = box.claim("same", 2, 10)
            backup.snapshot(self.source, self.copy)
            new = box.claim("same", 12, 10)
            self.assertEqual(new.generation, old.generation + 1)
            self.assertEqual(box.pending(), [msg])
            self.assertIs(backup.compare(self.source, self.copy), False)

    def test_equivalent_streams_in_different_order_then_changed_payload(self):
        for path, sessions in ((self.source, ("a", "b")), (self.copy, ("b", "a"))):
            for session in sessions:
                with closing(Outbox(path, session=session)) as box:
                    box.enqueue("walk", 17)
        self.assertIs(backup.compare(self.source, self.copy), True)
        with closing(sqlite3.connect(self.copy)) as db:
            db.execute("UPDATE outbox_pending SET at=18 WHERE session='b'")
            db.commit()
        self.assertIs(backup.compare(self.source, self.copy), False)

    def test_auxiliary_table_preserves_duplicates_blobs_and_embedded_nul(self):
        row = (None, "a\x00b", b"\x00\xff")
        with closing(Outbox(self.source)) as box:
            with box.db:
                box.db.execute("CREATE TABLE notes(x, y, z)")
                box.db.executemany("INSERT INTO notes VALUES(?,?,?)", [row, row])
        backup.snapshot(self.source, self.copy)
        self.assertIs(backup.compare(self.source, self.copy), True)
        with closing(sqlite3.connect(self.copy)) as db:
            self.assertEqual(db.execute("SELECT * FROM notes").fetchall(), [row, row])
            db.execute("UPDATE notes SET y=?", ("a\x00c",))
            db.commit()
            self.assertIs(backup.compare(self.source, self.copy), False)
            db.execute("UPDATE notes SET y=?", (row[1],))
            db.execute("DELETE FROM notes WHERE rowid=1")
            db.commit()
            self.assertIs(backup.compare(self.source, self.copy), False)

    def test_refuses_existing_target_and_sidecars_without_touching_them(self):
        with closing(Outbox(self.source)) as box:
            box.enqueue("review", 0)
        original = self.source.read_bytes()
        for suffix in ("", *SIDECARS):
            with self.subTest(suffix=suffix):
                occupied = Path(str(self.copy) + suffix)
                occupied.write_bytes(b"keep")
                with self.assertRaises(ValueError):
                    backup.snapshot(self.source, self.copy)
                self.assertEqual(occupied.read_bytes(), b"keep")
                occupied.unlink()
                with self.assertRaises(ValueError):
                    backup.snapshot(self.source, Path(str(self.source) + suffix))
                self.assertEqual(set(self.root.iterdir()), {self.source})
        with self.assertRaises(ValueError):
            backup.compare(self.source, self.source)
        self.assertEqual(self.source.read_bytes(), original)

    def test_competing_snapshots_publish_one_complete_database(self):
        other = self.root / "other.sqlite"
        for at, path in enumerate((self.source, other)):
            with closing(Outbox(path)) as box:
                box.enqueue("walk", at)
        start = Barrier(2)

        def attempt(path):
            start.wait(timeout=10)
            try:
                backup.snapshot(path, self.copy)
                return True
            except ValueError:
                return False

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(attempt, (self.source, other)))
        self.assertCountEqual(results, [True, False])
        self.assertEqual(results, [backup.compare(path, self.copy)
                                   for path in (self.source, other)])
        self.assertEqual(set(self.root.iterdir()), {self.source, other, self.copy})

    def test_invalid_input_never_creates_or_repairs_a_database(self):
        with closing(Outbox(self.source)):
            pass
        (self.root / "corrupt").write_bytes(b"not SQLite")
        (self.root / "empty").touch()
        with closing(sqlite3.connect(self.root / "other")) as db:
            db.execute("CREATE TABLE other(x)")
        with closing(Outbox(self.root / "bad-counter")) as box:
            box.enqueue("review", 1)
            with box.db:
                box.db.execute("UPDATE outbox_pending SET seq=2")
        with closing(LeasedOutbox(self.root / "orphan-lease")) as box:
            box.enqueue("walk", 0)
            box.claim("worker", 2, 3)
            with box.db:
                box.db.execute("DELETE FROM outbox_pending")
        before = {p: p.read_bytes() for p in self.root.iterdir()}
        for name in ("missing", "corrupt", "empty", "other", "bad-counter", "orphan-lease", "."):
            with self.subTest(name=name):
                bad = self.root / name
                with self.assertRaises(ValueError):
                    backup.snapshot(bad, self.copy)
                with self.assertRaises(ValueError):
                    backup.compare(self.source, bad)
                with self.assertRaises(ValueError):
                    backup.compare(bad, self.source)
                self.assertEqual({p: p.read_bytes() for p in self.root.iterdir()}, before)

    def test_cli_exit_codes(self):
        def check(code, command, expected):
            result = subprocess.run(
                [sys.executable, "-B", Path(backup.__file__).resolve(), command,
                 self.source.name, self.copy.name],
                cwd=self.root, capture_output=True, timeout=15)
            self.assertEqual(result.returncode, code, result)
            output = result.stderr if code == 2 else result.stdout
            self.assertEqual(output.strip(), expected, result)

        check(2, "snapshot", b"INVALID")
        with closing(Outbox(self.source)) as box:
            check(2, "compare", b"INVALID")
            check(0, "snapshot", b"SAVED")
            check(0, "compare", b"MATCH")
            box.enqueue("walk", 0)
            check(1, "compare", b"DIFFERENT")
            check(2, "snapshot", b"INVALID")
            check(1, "compare", b"DIFFERENT")


if __name__ == "__main__":
    unittest.main()
