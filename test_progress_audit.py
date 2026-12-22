"""Independent AI-assisted checks of upload progress on synthetic SQLite records."""
from itertools import product
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from marker_store import accept
from progress_audit import scan
from receiver import Inbox
from relay import Message


MAX_TIME = 253402300799


def item(ref="A01", device="unit", session="run", due=10):
    return dict(ref=ref, device=device, session=session, due=due)


class ProgressAuditTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "local #1.db"
        self.box = Inbox(self.path)
        self.addCleanup(self.box.close)
        self.db = self.box.db

    def inspect(self, now, timeout=5):
        result, = scan(self.path, [item()], now, timeout)
        return result

    def test_retry_does_not_hide_stall_and_late_gap_fill_counts(self):
        later = Message("unit", "run", 2, 2, "walk")
        self.assertEqual(self.box.accept(later, 10), 201)
        self.assertEqual(self.inspect(14)["status"], "ACTIVE")
        self.assertEqual(self.box.accept(later, 15), 200)
        self.assertEqual(self.inspect(15), dict(ref="A01", status="STALLED",
                         count=1, expected=None, missing=1, latest=10, idle=5))
        self.assertEqual(self.box.accept(Message("unit", "run", 1, 1, "walk"), 17), 201)
        self.assertEqual(self.inspect(18), dict(ref="A01", status="ACTIVE",
                         count=2, expected=None, missing=0, latest=17, idle=1))
        self.assertEqual(self.inspect(22)["status"], "STALLED")
        accept(self.db, dict(device="unit", session="run", final_seq=2))
        self.assertEqual(self.inspect(90)["status"], "COMPLETE")

    def test_marker_without_events_and_unrelated_future_records(self):
        self.box.accept(Message("unit", "other", 1, 0, "walk"), 999)
        self.box.accept(Message("other", "run", 1, 0, "walk"), 999)
        accept(self.db, dict(device="unit", session="run", final_seq=3))
        self.assertEqual(self.inspect(9)["status"], "WAITING")
        self.assertEqual(self.inspect(10), dict(ref="A01", status="SILENT",
                         count=0, expected=3, missing=3, latest=None, idle=None))

    def test_small_sets_against_independent_oracle(self):
        # Enumerate event subsets including every pattern of inner and tail holes.
        roster, expected = [], []
        for index, (mask, final) in enumerate(product(range(16), [None, 1, 2, 3, 4])):
            ref, session = f"S{index:02}", f"trial{index}"
            roster.append(item(ref=ref, session=session))
            seqs = {i+1 for i in range(4) if mask & (1 << i)}
            times = {1: 0, 2: 9, 3: 5, 4: 2}
            for seq in seqs:
                self.box.accept(Message("unit", session, seq, 0, "walk"), times[seq])
            if final:
                accept(self.db, dict(device="unit", session=session, final_seq=final))
            required = set(range(1, 1+(final or max(seqs, default=0))))
            latest = max((times[i] for i in seqs), default=None)
            idle = 10-latest if seqs else None
            if seqs - required:
                state = "CONFLICT"
            elif final and seqs == required:
                state = "COMPLETE"
            elif not seqs:
                state = "SILENT"
            else:
                state = "ACTIVE" if idle < 5 else "STALLED"
            expected.append(dict(ref=ref, status=state, count=len(seqs), expected=final,
                                 missing=len(required-seqs), latest=latest, idle=idle))
        self.assertEqual(scan(self.path, roster[::-1], 10, 5), expected)

    def test_huge_sparse_stream_without_marker_is_read_only(self):
        last = 2**63-1
        self.box.accept(Message("unit", "run", last, 0, "walk"), 0)
        original = self.path.read_bytes()
        self.assertEqual(self.inspect(MAX_TIME, MAX_TIME), dict(ref="A01", status="STALLED",
                         count=1, expected=None, missing=last-1, latest=0, idle=MAX_TIME))
        self.assertEqual(original, self.path.read_bytes())

    def test_reject_invalid_clock_timeout_and_roster(self):
        for value in (-1, MAX_TIME+1, 1.5, False, True, "1", None):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self.inspect(value)
                with self.assertRaises(ValueError):
                    self.inspect(10, value)
        with self.assertRaises(ValueError):
            self.inspect(10, 0)
        for roster in ([], [item(), item("A02")], [item(), item(session="other")],
                       [item(ref="private")], [item(due=True)]):
            with self.assertRaises(ValueError):
                scan(self.path, roster, 10, 5)

    def test_invalid_or_missing_database(self):
        other = self.path.with_name("absent.db")
        with self.assertRaises(ValueError):
            scan(other, [item()], 10, 5)
        self.assertFalse(other.exists())
        other.touch()
        with self.assertRaises(ValueError):
            scan(other, [item()], 10, 5)

    def test_bad_stored_numbers_and_duplicate_keys(self):
        with self.db:
            self.db.execute("DROP TABLE received")
            self.db.execute("CREATE TABLE received(device,session,seq,at,label,first_seen)")
            self.db.execute("INSERT INTO received VALUES ('unit','run',1,0,'walk',6)")
        for seq, seen in [(1, 6), (0, 5), (2.5, 5), (2, -1), (2, 11), (2, 0.5), (2, None)]:
            with self.subTest(seq=seq, seen=seen):
                with self.db:
                    self.db.execute("DELETE FROM received WHERE rowid>1")
                    self.db.execute("INSERT INTO received VALUES ('unit','run',?,0,'walk',?)",
                                    (seq, seen))
                with self.assertRaises(ValueError):
                    self.inspect(10)

    def test_no_mixed_snapshot_across_atomic_commit(self):
        self.db.execute("PRAGMA journal_mode=WAL")
        roster = [item(), item("B01", "middle"), item("C01", "zulu")]
        for name in ("unit", "zulu"):
            accept(self.db, dict(device=name, session="run", final_seq=1))
        with self.db:
            self.db.executemany("INSERT INTO received VALUES ('middle','run',?,0,'walk',5)",
                                ((i,) for i in range(1, 401)))
        old = scan(self.path, roster, 10, 5)
        original = sqlite3.connect
        published = False

        def publish():
            nonlocal published
            if not published:
                with self.db:
                    self.db.executemany("INSERT INTO received VALUES (?,'run',1,0,'walk',8)",
                                        [("unit",), ("zulu",)])
                published = True
            return 0

        def reader(*args, **kwargs):
            db = original(*args, **kwargs)
            db.set_progress_handler(publish, 500)
            return db

        with patch.object(sqlite3, "connect", reader):
            observed = scan(self.path, roster, 10, 5)
        self.assertTrue(published)
        new = scan(self.path, roster, 10, 5)
        self.assertNotEqual(old, new)
        self.assertIn(observed, [old, new])


if __name__ == "__main__":
    unittest.main()
