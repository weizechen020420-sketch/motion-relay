"""Independent, AI-assisted tests using synthetic events and real SQLite files."""
from itertools import groupby
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fleet_audit import scan
import marker_store
from receiver import Inbox
from relay import Message


def oracle(key, numbers, end, limit=5):
    """Slow set-based reference for deliberately tiny streams."""
    upper = max(numbers) if end is None else end
    target = set(range(1, upper + 1))
    absent = sorted(target.difference(numbers))
    extra = len(set(numbers) - target)
    intervals = []
    for _, items in groupby(enumerate(absent), lambda pair: pair[1] - pair[0]):
        group = [seq for _, seq in items]
        intervals.append([group[0], group[-1]])
    status = "COMPLETE"
    if end is None:
        status = "UNKNOWN"
    elif extra:
        status = "CONFLICT"
    elif absent:
        status = "INCOMPLETE"
    return dict(device=key[0], session=key[1], expected=end, count=len(numbers),
                status=status, missing=len(absent), ranges=intervals[:limit],
                truncated=len(intervals) > limit, extra=extra)


class FleetAuditTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "inbox #1.db"
        self.inbox = Inbox(self.path)
        self.addCleanup(self.inbox.close)
        self.db = self.inbox.db

    def add(self, key, numbers, end):
        for seq in numbers:
            msg = Message(*key, seq, 1, "walk")
            self.assertEqual(self.inbox.accept(msg, 10), 201)
        if end is not None:
            marker = dict(device=key[0], session=key[1], final_seq=end)
            self.assertEqual(marker_store.accept(self.db, marker), 201)

    def test_all_subsets_with_and_without_a_marker(self):
        # Events can arrive in any order. Include marker-only, leading and
        # trailing gaps and simultaneous missing and excess sequence numbers.
        cases = []
        for mask in reversed(range(32)):
            seqs = [i+1 for i in reversed(range(5)) if mask & (1 << i)]
            for device, end in (("west", 3), ("north", 6), ("east", None)):
                if not seqs and end is None:
                    continue
                key = (device, f"part{mask}")
                self.add(key, seqs, end)
                cases.append((key, seqs, end))
        for limit in (1, 2, 100):
            with self.subTest(limit=limit):
                expected = [oracle(*case, limit) for case in sorted(cases)]
                self.assertEqual(scan(self.path, limit=limit), expected)

    def test_old_database_stays_unchanged(self):
        self.assertEqual(scan(self.path), [])
        key = "sensor", "run"
        seqs = [2, 4, 6, 8, 10, 12]
        self.add(key, seqs, None)
        before = self.path.read_bytes()
        self.assertEqual(scan(str(self.path)), [oracle(key, seqs, None)])
        self.assertEqual(self.path.read_bytes(), before)

    def test_sparse_maximum_range(self):
        last = 2**63 - 1
        self.add(("sensor", "run"), [last, 1], last)
        self.assertEqual(scan(self.path), [
            dict(device="sensor", session="run", status="INCOMPLETE", expected=last,
                 count=2, missing=last-2, ranges=[[2, last-1]], truncated=False, extra=0)
        ])

    def test_invalid_limit(self):
        for limit in (0, -1, 101, True, False, 1.0, "5", None):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                scan(self.path, limit=limit)

    def test_missing_database_is_not_created(self):
        absent = self.path.with_name("missing.db")
        with self.assertRaises((OSError, ValueError, sqlite3.Error)):
            scan(absent)
        self.assertFalse(absent.exists())

    def test_invalid_event_key_or_number(self):
        for key, number in [(("bad name", "ok"), 1), (("ok", ""), 1),
                            (("ok", "run"), 0), (("ok", "run"), 1.5)]:
            with self.subTest(key=key, number=number):
                with self.db:
                    self.db.execute("DELETE FROM received")
                    self.db.execute("INSERT INTO received VALUES (?, ?, ?, 1, 'walk', 10)",
                                    (*key, number))
                with self.assertRaises(ValueError):
                    scan(self.path)

    def test_invalid_end_number(self):
        with self.db:
            self.db.execute("CREATE TABLE received_markers(device,session,final_seq)")
            self.db.execute("INSERT INTO received_markers VALUES ('unit','run',-1)")
        with self.assertRaises(ValueError):
            scan(self.path)

    def test_snapshot_during_concurrent_commit(self):
        # A second connection commits during a long read of the marker table.
        # No sleeps or polling. The next scan must see the whole new session.
        self.db.execute("PRAGMA journal_mode=WAL")
        self.add(("a", "sealed"), [], 2)
        with self.db:
            self.db.executemany("INSERT INTO received_markers VALUES ('b',?,1)",
                                ((f"run{i}",) for i in range(250)))
        before = scan(self.path)
        original = sqlite3.connect
        committed = False

        def publish():
            nonlocal committed
            if not committed:
                with self.db:
                    self.db.execute("INSERT INTO received VALUES ('z','new',1,1,'walk',10)")
                    self.db.execute("INSERT INTO received_markers VALUES ('z','new',1)")
                committed = True
            return 0

        def reader(*args, **kwargs):
            db = original(*args, **kwargs)
            db.set_progress_handler(publish, 500)
            return db

        with patch.object(sqlite3, "connect", reader):
            observed = scan(self.path)
        self.assertTrue(committed)
        self.assertEqual(observed, before)
        self.assertEqual(scan(self.path), before + [oracle(("z", "new"), [1], 1)])


if __name__ == "__main__":
    unittest.main()
