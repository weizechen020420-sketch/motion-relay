"""Independent AI-assisted checks with disposable receiver and ledger files."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from incident_store import history, record
from marker_store import accept
from progress import report
from receiver import Inbox
from relay import Message


def transition(at, kind, status, episode=1, ref="A01"):
    return dict(at=at, ref=ref, episode=episode, kind=kind, status=status)


class IncidentStoreTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.inbox = Path(folder.name) / "inbox.db"
        self.ledger = Path(folder.name) / "shift #1.db"
        self.box = Inbox(self.inbox)
        self.addCleanup(self.box.close)
        self.roster = [dict(ref="A01", device="east", session="run", due=10)]

    def snapshot(self, now, timeout=5):
        return report(self.inbox, self.roster, now, timeout)

    def save(self, now):
        return record(self.ledger, self.roster, self.snapshot(now))

    def test_retries_recovery_recurrence_and_reason_change(self):
        self.assertEqual(self.save(9), [])
        log = [transition(10, "OPEN", "SILENT"),
               transition(12, "RECOVER", "ACTIVE"),
               transition(17, "OPEN", "STALLED", 2),
               transition(20, "CHANGE", "CONFLICT", 2)]
        self.assertEqual(self.save(10), log[:1])
        self.assertEqual(self.save(11), [])
        message = Message("east", "run", 2, 9, "walk")
        self.assertEqual(self.box.accept(message, 12), 201)
        self.assertEqual(self.save(12), log[1:2])
        self.assertEqual(self.box.accept(message, 17), 200)
        self.assertEqual(self.save(17), log[2:3])
        self.assertEqual(self.save(19), [])
        accept(self.box.db, dict(device="east", session="run", final_seq=1))
        self.assertEqual(self.save(20), log[3:])
        self.assertEqual(self.save(30), [])
        self.assertEqual(history(self.ledger), log)

    def test_distinct_episodes_per_reference_and_reordered_roster(self):
        self.roster.append(dict(ref="B02", device="west", session="run", due=20))
        first = transition(10, "OPEN", "SILENT")
        self.assertEqual(self.save(10), [first])
        self.roster.reverse()
        self.box.accept(Message("east", "run", 1, 9, "walk"), 11)
        second = transition(11, "RECOVER", "ACTIVE")
        self.assertEqual(self.save(11), [second])
        changes = [transition(20, "OPEN", "STALLED", 2),
                   transition(20, "OPEN", "SILENT", 1, "B02")]
        self.assertCountEqual(self.save(20), changes)
        accept(self.box.db, dict(device="east", session="run", final_seq=1))
        self.assertEqual(self.save(21), [transition(21, "RECOVER", "COMPLETE", 2)])
        self.assertEqual(history(self.ledger)[:2], [first, second])

    def test_old_snapshot_after_no_change_and_same_second_drift(self):
        self.box.accept(Message("east", "run", 1, 4, "walk"), 4)
        old = self.snapshot(5)
        self.assertEqual(self.save(6), [])
        self.assertEqual(self.save(7), [])
        self.assertEqual(self.save(7), [])
        self.box.accept(Message("east", "run", 2, 7, "walk"), 7)
        # The status is unchanged, but this is different receiver evidence.
        for snap in (old, self.snapshot(7)):
            with self.assertRaises(ValueError):
                record(self.ledger, self.roster, snap)
        self.assertEqual(history(self.ledger), [])
        self.assertEqual(self.save(12), [transition(12, "OPEN", "STALLED")])

    def test_policy_and_identity_are_bound_even_without_alerts(self):
        self.assertEqual(self.save(0), [])
        for change in (dict(due=9), dict(device="other"), dict(session="other"), dict(ref="A02")):
            other = [dict(self.roster[0], **change)]
            with self.subTest(change=change), self.assertRaises(ValueError):
                record(self.ledger, other, report(self.inbox, other, 10, 5))
        with self.assertRaises(ValueError):
            record(self.ledger, self.roster, self.snapshot(10, timeout=7))
        self.assertEqual(self.save(10), [transition(10, "OPEN", "SILENT")])

    def test_invalid_batch_cannot_advance_watermark_or_write_one_row(self):
        self.roster.append(dict(ref="B02", device="west", session="run", due=10))
        self.save(1)
        snap = self.snapshot(30)
        a, b = snap["sessions"]
        for rows in ([a], [a, a], [a, dict(b, status="INVALID")], [a, dict(b, ref="C03")]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                record(self.ledger, self.roster, dict(snap, sessions=rows))
        self.assertEqual(history(self.ledger), [])
        self.assertEqual(len(self.save(10)), 2)

    def test_denied_commit_rolls_back_both_sessions(self):
        self.roster.append(dict(ref="B02", device="west", session="run", due=10))
        self.save(0)
        snapshot = self.snapshot(11)
        connect = sqlite3.connect
        denied = []

        def authorize(action, key, *_):
            if action == sqlite3.SQLITE_TRANSACTION and key == "COMMIT":
                denied.append(key)
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        def writer(*args, **kwargs):
            db = connect(*args, **kwargs)
            db.set_authorizer(authorize)
            return db

        with patch.object(sqlite3, "connect", writer), self.assertRaises((sqlite3.Error, ValueError)):
            record(self.ledger, self.roster, snapshot)
        self.assertTrue(denied)
        self.assertEqual(history(self.ledger), [])
        self.assertEqual(len(self.save(10)), 2)

    def test_existing_inbox_cannot_be_used_as_ledger(self):
        original = self.inbox.read_bytes()
        with self.assertRaises(ValueError):
            record(self.inbox, self.roster, self.snapshot(10))
        self.assertEqual(original, self.inbox.read_bytes())

    def test_two_processes_share_first_open_then_replay(self):
        child = """
import json, sys
from incident_store import record
roster, snapshot = json.loads(sys.argv[2])
print("ready", flush=True)
if sys.stdin.readline().strip() == "go":
    print(json.dumps(record(sys.argv[1], roster, snapshot)))
"""
        command = [sys.executable, "-B", "-c", child, str(self.ledger),
                   json.dumps([self.roster, self.snapshot(10)])]
        workers = []
        try:
            for _ in range(2):
                workers.append(subprocess.Popen(command, cwd=Path(__file__).resolve().parent,
                                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                                stderr=subprocess.PIPE, text=True))
            for worker in workers:
                self.assertEqual(worker.stdout.readline().strip(), "ready")
            for worker in workers:
                worker.stdin.write("go\n")
                worker.stdin.flush()
            results = []
            for worker in workers:
                stdout, stderr = worker.communicate(timeout=10)
                self.assertEqual(worker.returncode, 0, stderr)
                results.extend(json.loads(stdout))
        finally:
            for worker in workers:
                if worker.poll() is None:
                    worker.kill()
                worker.wait()
                for pipe in (worker.stdin, worker.stdout, worker.stderr):
                    pipe.close()
        self.assertEqual(results, [transition(10, "OPEN", "SILENT")])
        self.assertEqual(self.save(10), [])
        self.assertEqual(history(self.ledger), results)


if __name__ == "__main__":
    unittest.main()
