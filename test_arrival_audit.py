"""AI-assisted, independent first-event checks on synthetic receiver files."""
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from arrival_audit import scan
from marker_store import accept
from receiver import Inbox
from relay import Message


LIMIT = 253402300799


def entry(ref="A01", device="north", session="day", due=10):
    return dict(ref=ref, device=device, session=session, due=due)


class ArrivalAuditTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "receiver #1.db"
        self.box = Inbox(self.path)
        self.addCleanup(self.box.close)
        self.db = self.box.db

    def test_no_data_at_deadline_and_late_recovery(self):
        roster = [entry()]
        for now, status, delay in [(9, "WAITING", 0), (10, "SILENT", 0), (14, "SILENT", 4)]:
            self.assertEqual(scan(self.path, roster, now), [
                dict(ref="A01", due=10, first_seen=None, status=status, delay=delay)])
        # Delayed event 3 is the first received, even if event 1 arrives later.
        msg = Message("north", "day", 3, 0, "walk")
        self.assertEqual(self.box.accept(msg, 15), 201)
        self.assertEqual(self.box.accept(Message("north", "day", 1, 0, "walk"), 18), 201)
        self.assertEqual(self.box.accept(msg, 19), 200)
        self.assertEqual(scan(self.path, roster, 99), [
            dict(ref="A01", due=10, first_seen=15, status="LATE", delay=5)])

    def test_same_device_new_session_marker_and_unlisted_rows(self):
        self.box.accept(Message("north", "night", 1, 0, "walk"), 9)
        self.box.accept(Message("south", "day", 1, 0, "walk"), 10)
        self.box.accept(Message("other", "day", 1, 0, "walk"), 100)
        self.assertEqual(accept(self.db, dict(device="north", session="day", final_seq=3)), 201)
        roster = [entry("Z99"), entry("B11", device="south"), entry("C00", session="night")]
        before = self.path.read_bytes()
        self.assertEqual(scan(str(self.path), roster, 11), [
            dict(ref="B11", due=10, first_seen=10, status="ON_TIME", delay=0),
            dict(ref="C00", due=10, first_seen=9, status="ON_TIME", delay=0),
            dict(ref="Z99", due=10, first_seen=None, status="SILENT", delay=1)])
        self.assertEqual(self.path.read_bytes(), before)

    def test_extreme_valid_times(self):
        self.box.accept(Message("north", "day", 1, 0, "walk"), 0)
        self.assertEqual(scan(self.path, [entry(due=0)], 0), [
            dict(ref="A01", due=0, first_seen=0, status="ON_TIME", delay=0)])
        roster = [entry("X99999", device="a"*32, due=LIMIT)]
        self.assertEqual(scan(self.path, roster, LIMIT), [
            dict(ref="X99999", due=LIMIT, first_seen=None, status="SILENT", delay=0)])

    def test_invalid_clock(self):
        for value in (-1, LIMIT+1, 0.0, True, False, None, "1"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    scan(self.path, [entry()], value)
                with self.assertRaises(ValueError):
                    scan(self.path, [entry(due=value)], 20)

    def test_invalid_rosters(self):
        for roster in ([], None, (entry(),), [42], [entry(), entry("B22")],
                       [entry(), entry(session="night")], [dict(entry(), extra=1)],
                       [dict(ref="X01", due=10, device="north")],
                       [entry(device="bad key")], [entry(session="a"*33)], [entry(device=1)]):
            with self.subTest(roster=roster), self.assertRaises(ValueError):
                scan(self.path, roster, 20)
        for ref in ("", "B1", "B123456", "a10", "A１２", "A12\n", None, []):
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                scan(self.path, [entry(ref)], 20)

    def test_bad_receipt_cannot_hide_behind_valid_minimum(self):
        self.box.accept(Message("north", "day", 1, 0, "walk"), 1)
        for bad in (11, 1.5, "oops", -1):
            with self.db:
                self.db.execute("INSERT OR REPLACE INTO received VALUES ('north','day',2,0,'walk',?)",
                                (bad,))
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                scan(self.path, [entry()], 10)

    def test_missing_or_unrelated_database_is_not_silence(self):
        other = self.path.with_name("missing.db")
        with self.assertRaises(ValueError):
            scan(other, [entry()], 10)
        self.assertFalse(other.exists())
        other.touch()
        with self.assertRaises(ValueError):
            scan(other, [entry()], 10)

    def test_one_snapshot_for_a_batch_commit(self):
        # Publish both sessions in a single WAL commit during the scan. Either
        # full snapshot is coherent, but one arrival paired with silence is not.
        self.db.execute("PRAGMA journal_mode=WAL")
        roster = [entry("A01"), entry("B01", device="south"), entry("C01", device="west")]
        with self.db:
            self.db.executemany("INSERT INTO received VALUES ('south','day',?,0,'walk',1)",
                                ((seq,) for seq in range(1, 501)))
        old = scan(self.path, roster, 10)
        original = sqlite3.connect
        published = False

        def writer():
            nonlocal published
            if not published:
                with self.db:
                    self.db.executemany("INSERT INTO received VALUES (?,'day',1,0,'walk',2)",
                                        [("north",), ("west",)])
                published = True
            return 0

        def reader(*args, **kwargs):
            connection = original(*args, **kwargs)
            connection.set_progress_handler(writer, 250)
            return connection

        with patch.object(sqlite3, "connect", reader):
            observed = scan(self.path, roster, 10)
        self.assertTrue(published)
        new = scan(self.path, roster, 10)
        self.assertNotEqual(old, new)
        self.assertIn(observed, (old, new))


if __name__ == "__main__":
    unittest.main()
