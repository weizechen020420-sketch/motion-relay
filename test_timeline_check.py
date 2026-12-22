"""Independent checks against synthetic, file-backed receiver timelines."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fair_consumer import drain_fair
from marker_store import accept
from ordered_consumer import drain
from receiver import Inbox
from relay import Message
from timeline_check import audit


STREAM = ("unit", "trial")
OTHER = ("unit", "other")
WATCH = ("watch", "trial")


class TimelineCheckTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "inbox #1%.sqlite"
        self.box = Inbox(self.path)
        self.addCleanup(self.box.close)
        self.db = self.box.db

    def receive(self, *numbers, stream=STREAM):
        for seq in numbers:
            event = Message(*stream, seq, 3, "walk" if seq % 2 else "review")
            self.assertEqual(self.box.accept(event, 10 + self.db.total_changes), 201)

    def seal(self, final, stream=STREAM):
        marker = dict(device=stream[0], session=stream[1], final_seq=final)
        self.assertEqual(accept(self.db, marker), 201)

    def check(self, status, expected, stored, visible, ready, blocked, missing):
        self.assertEqual(audit(self.path, *STREAM), dict(
            status=status, expected=expected, stored=stored, visible=visible,
            ready=ready, blocked=blocked, missing=missing))

    def test_no_optional_tables_or_side_effects(self):
        original = self.path.read_bytes()
        self.check("OPEN", None, 0, 0, 0, 0, None)
        self.assertEqual(self.path.read_bytes(), original)
        self.receive(7, 3, 4)
        original = self.path.read_bytes()
        self.check("GAP", None, 3, 0, 0, 3, 1)
        self.assertEqual(self.path.read_bytes(), original)

    def test_end_marker_before_data_and_late_gap_fill(self):
        self.seal(5)
        self.check("GAP", 5, 0, 0, 0, 0, 1)
        self.receive(4, 2, 1)
        self.check("DRAIN", 5, 3, 0, 2, 1, 3)
        self.assertEqual(drain(self.db, *STREAM, batch=1), [1])
        self.check("DRAIN", 5, 3, 1, 1, 1, 3)
        self.assertEqual(drain(self.db, *STREAM), [2])
        self.check("GAP", 5, 3, 2, 0, 1, 3)
        self.receive(3)
        self.check("DRAIN", 5, 4, 2, 2, 0, 5)
        self.assertEqual(drain(self.db, *STREAM), [3, 4])
        self.check("GAP", 5, 4, 4, 0, 0, 5)
        self.receive(5)
        self.check("DRAIN", 5, 5, 4, 1, 0, None)
        self.assertEqual(drain(self.db, *STREAM), [5])
        self.box.close()
        self.check("COMPLETE", 5, 5, 5, 0, 0, None)

    def test_fair_cursor_and_neighboring_streams_untouched(self):
        for stream in (OTHER, WATCH):
            self.receive(1, 2, stream=stream)
            self.seal(2, stream)
        self.receive(1)
        drain_fair(self.db, [STREAM, OTHER, WATCH], batch=4)
        self.box.close()
        original = self.path.read_bytes()
        self.check("OPEN", None, 1, 1, 0, 0, None)
        self.assertEqual(self.path.read_bytes(), original)

    def test_conflict_precedes_ready_and_gap_even_at_matching_counts(self):
        self.seal(3)
        self.receive(1, 2, 6)
        self.check("CONFLICT", 3, 3, 0, 2, 1, 3)
        self.receive(3, 4, 5)
        drain(self.db, *STREAM)
        self.check("CONFLICT", 3, 6, 6, 0, 0, None)

    def test_sparse_maximum_sequence(self):
        last = 2**63 - 1
        self.receive(last, 1, last - 1)
        self.check("DRAIN", None, 3, 0, 1, 2, 2)
        self.seal(last)
        drain(self.db, *STREAM)
        self.check("GAP", last, 3, 1, 0, 2, 2)

    def test_equal_counts_but_changed_payload_or_arrival(self):
        self.receive(2, 1)
        self.seal(2)
        drain(self.db, *STREAM)
        for field, changed in (("at", 2), ("label", "review"), ("first_seen", 99)):
            with self.subTest(field=field):
                with self.db:
                    self.db.execute(f"UPDATE received SET {field}=? WHERE seq=1", (changed,))
                with self.assertRaises(ValueError):
                    audit(self.path, *STREAM)
                with self.db:
                    self.db.execute(f"""UPDATE received SET {field}=
                        (SELECT {field} FROM ordered_events WHERE seq=1) WHERE seq=1""")

    def test_orphan_and_noncontiguous_projection(self):
        self.receive(1, 2, 3)
        drain(self.db, *STREAM)
        with self.db:
            self.db.execute("DELETE FROM received WHERE seq=3")
        with self.assertRaises(ValueError):
            audit(self.path, *STREAM)
        with self.db:
            self.db.execute("DROP TRIGGER ordered_events_no_DELETE")
            self.db.execute("DELETE FROM ordered_events WHERE seq=3")
            self.db.execute("DELETE FROM ordered_events WHERE seq=1")
            self.db.execute("DELETE FROM received WHERE seq=1")
        with self.assertRaises(ValueError):
            audit(self.path, *STREAM)

    def test_bad_rows_beyond_a_gap(self):
        for row in ((0, 1, "walk", 2), (2.5, 1, "walk", 2), (3, -1, "walk", 2),
                    (3, 1, "unknown", 2), (3, 1, "walk", 0), (3, 1, "walk", 2.5)):
            with self.subTest(row=row):
                with self.db:
                    self.db.execute("DELETE FROM received")
                    self.db.execute("INSERT INTO received VALUES (?,?,?,?,?,?)", (*STREAM, *row))
                with self.assertRaises(ValueError):
                    audit(self.path, *STREAM)

    def test_missing_or_malformed_database_and_invalid_keys(self):
        missing = self.path.with_name("missing.db")
        with self.assertRaises(ValueError):
            audit(missing, *STREAM)
        self.assertFalse(missing.exists())
        missing.touch()
        with self.assertRaises(ValueError):
            audit(missing, *STREAM)
        for key in ("", "Invalid", "a" * 33, "trial\n", None, True):
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    audit(self.path, key, "trial")
                with self.assertRaises(ValueError):
                    audit(self.path, "unit", key)

    def test_malformed_marker_cannot_imply_completion(self):
        self.receive(1)
        drain(self.db, *STREAM)
        self.seal(1)
        with self.db:
            self.db.execute("PRAGMA ignore_check_constraints=ON")
            self.db.execute("UPDATE received_markers SET final_seq=1.5")
        with self.assertRaises(ValueError):
            audit(self.path, *STREAM)

    def test_atomic_commit_during_scan_never_mixes_generations(self):
        self.db.execute("PRAGMA journal_mode=WAL")
        self.receive(1)
        drain(self.db, *STREAM)
        self.seal(2)
        connect = sqlite3.connect
        committed = False
        read_policy = []

        def publish(statement):
            nonlocal committed
            # Commit after schema inspection, before the first data query.
            # Without one snapshot the reader could see both generations.
            if not committed and statement.lstrip().upper().startswith("SELECT") and (
                    "sqlite_master" not in statement.lower()):
                with self.db:
                    self.db.execute("INSERT INTO received VALUES ('unit','trial',2,0,'walk',2)")
                    self.db.execute("INSERT INTO ordered_events SELECT * FROM received WHERE seq=2")
                committed = True

        def reader(database, **kwargs):
            self.assertTrue(kwargs.get("uri"))
            self.assertIn("mode=ro", database)
            db = connect(database, **kwargs)

            def trace(statement):
                if not read_policy and statement.lstrip().upper().startswith("SELECT"):
                    read_policy.append(db.execute("PRAGMA query_only").fetchone())
                publish(statement)

            db.set_trace_callback(trace)
            return db

        with patch.object(sqlite3, "connect", reader):
            self.check("GAP", 2, 1, 1, 0, 0, 2)
        self.assertEqual(read_policy, [(1,)])
        self.assertTrue(committed)
        self.check("COMPLETE", 2, 2, 2, 0, 0, None)

    def test_cli_json_exit_codes_and_private_errors(self):
        def run():
            return subprocess.run(
                [sys.executable, "-B", "timeline_check.py", self.path, *STREAM],
                cwd=Path(__file__).resolve().parent, capture_output=True, text=True, timeout=10)

        self.receive(1)
        self.seal(1)
        pending = run()
        self.assertEqual(pending.returncode, 1, pending.stderr)
        self.assertEqual(json.loads(pending.stdout), audit(self.path, *STREAM))
        drain(self.db, *STREAM)
        complete = run()
        self.assertEqual(complete.returncode, 0, complete.stderr)
        self.assertEqual(json.loads(complete.stdout), audit(self.path, *STREAM))
        with self.db:
            self.db.execute("UPDATE received SET label='private-label'")
        error = run()
        self.assertEqual(error.returncode, 2)
        self.assertEqual(error.stdout, "")
        self.assertTrue(error.stderr.strip())
        for value in (*STREAM, self.path.name, "private-label", "Traceback"):
            self.assertNotIn(value, error.stderr)


if __name__ == "__main__":
    unittest.main()
