"""Interleave real SQLite transactions with a review, without timing sleeps."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import live_review
from receipt_check import reconcile, report
from receipt_demo import simulate, T


class LiveReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "delivery #1 %"
        self.folder.mkdir()
        self.sender = self.folder / "sender.db"
        self.receiver = self.folder / "inbox.db"

    def review(self, **kwargs):
        return live_review.review(self.sender, self.receiver, T, **kwargs)

    def test_stable_ledger_preserves_report_and_file_contents(self):
        original = simulate(self.folder, "conflict")
        files = [self.sender, self.receiver]
        before = [p.read_bytes() for p in files]
        self.assertEqual(self.review(attempts=5), {"attempts": 1, "report": original})
        self.assertEqual([p.read_bytes() for p in files], before)

    def test_sender_commit_between_reads_same_pending_count(self):
        before = simulate(self.folder, "lost")
        self.assertEqual(before["shift"]["snapshot"]["action"], "WAIT")
        # The lease expires earlier than planned. Pending count stays at one.
        with closing(sqlite3.connect(self.sender)) as writer:
            def interleave(*args, **kwargs):
                if hook.call_count == 1:
                    with writer:
                        writer.execute("UPDATE outbox_leases SET issued=?, expires=?", (T-1, T))
                return reconcile(*args, **kwargs)

            with patch("receipt_check.reconcile", side_effect=interleave) as hook:
                result = self.review()
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["report"]["ledger"], before["ledger"])
        self.assertEqual(result["report"]["shift"]["snapshot"]["action"], "RECLAIM")

    def test_receiver_commit_after_read_same_totals_wal(self):
        before = simulate(self.folder, "clean")
        self.assertEqual(before["decision"], "MATCHED")
        with closing(sqlite3.connect(self.receiver)) as writer:
            self.assertEqual(writer.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))

            def interleave(*args, **kwargs):
                observed = report(*args, **kwargs)
                if hook.call_count == 1:
                    with writer:
                        writer.execute("UPDATE received SET session='other' WHERE seq=2")
                return observed

            with patch("live_review.report", side_effect=interleave) as hook:
                result = self.review()
                self.assertEqual(hook.call_count, 2)
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["report"]["decision"], "INVESTIGATE")
        ledger = result["report"]["ledger"]
        self.assertEqual((ledger["issued"], ledger["stored"], ledger["missing"],
                          ledger["unexpected"]), (3, 3, 1, 1))

    def test_retry_torn_read_when_pending_count_changes(self):
        simulate(self.folder, "backlog")
        with closing(sqlite3.connect(self.sender)) as writer:
            def interleave(*args, **kwargs):
                if hook.call_count == 1:
                    with writer:
                        writer.execute("DELETE FROM outbox_pending WHERE seq=2")
                return reconcile(*args, **kwargs)

            with patch("receipt_check.reconcile", side_effect=interleave) as hook:
                result = self.review()
        self.assertEqual(result["attempts"], 2)
        self.assertEqual(result["report"]["ledger"]["missing"], 1)
        self.assertEqual(result["report"]["decision"], "INVESTIGATE")

    def test_rollback_does_not_consume_retry(self):
        original = simulate(self.folder, "clean")
        with closing(sqlite3.connect(self.receiver)) as writer:
            def interleave(*args, **kwargs):
                writer.execute("DELETE FROM received")
                try:
                    return report(*args, **kwargs)
                finally:
                    writer.rollback()

            with patch("live_review.report", side_effect=interleave):
                self.assertEqual(self.review(attempts=1), {"attempts": 1, "report": original})

    def test_churn_never_returns_last_report_even_if_content_restored(self):
        simulate(self.folder, "clean")
        with closing(sqlite3.connect(self.receiver)) as writer:
            def interleave(*args, **kwargs):
                observed = report(*args, **kwargs)
                for delta in (1, -1):
                    with writer:
                        writer.execute("UPDATE received SET first_seen=first_seen+?", (delta,))
                return observed

            for options, limit in (({}, 3), ({"attempts": 1}, 1), ({"attempts": 5}, 5)):
                with self.subTest(limit=limit), patch("live_review.report", side_effect=interleave) as hook:
                    with self.assertRaises(live_review.UnstableReview) as caught:
                        self.review(**options)
                    self.assertIsInstance(caught.exception, ValueError)
                    self.assertNotIn(str(self.folder), str(caught.exception))
                    self.assertEqual(hook.call_count, limit)

    def test_invalid_attempts_are_rejected_before_review(self):
        simulate(self.folder, "clean")
        with patch("live_review.report") as hook:
            for value in (0, -1, 6, True, False, 1.0, "2", None):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    self.review(attempts=value)
            hook.assert_not_called()

    def test_missing_path_and_same_database(self):
        with self.assertRaises(ValueError):
            self.review()
        self.assertEqual(list(self.folder.iterdir()), [])
        simulate(self.folder, "clean")
        with self.assertRaises(ValueError):
            live_review.review(self.sender, self.sender, T)

    def test_stable_malformed_ledger_does_not_retry(self):
        simulate(self.folder, "clean")
        with closing(sqlite3.connect(self.receiver)) as writer, writer:
            writer.execute("UPDATE received SET first_seen=-1")
        with patch("live_review.report", wraps=report) as hook:
            with self.assertRaises(ValueError) as caught:
                self.review()
            self.assertNotIsInstance(caught.exception, live_review.UnstableReview)
            self.assertEqual(hook.call_count, 1)
