"""Exercise the cutover clock against real, disposable SQLite ledgers."""

from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import cutover_shift
import mount


OPENED = "2026-03-08T01:55:00-05:00"
AT = "2026-03-08T15:00:00+08:00"
ZONES = ["America/New_York", "Asia/Hong_Kong"]


class ShiftTests(unittest.TestCase):
    @staticmethod
    def event(seq):
        return dict(device="private_device", session="private_session",
                    activity="walk", seq=seq, second=seq * 2)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "source #1.db"
        self.replica = self.root / "copy %1.db"
        mount.merge_persistent([self.event(i) for i in range(1, 7)], 5, self.db)
        mount.sync_page(self.db, self.replica)
        self.flags = ["--state", str(self.db), "--replica", str(self.replica),
                      "--expect-head", "6", "--opened", OPENED, "--minutes", "15",
                      "--zone", ZONES[0], "--zone", ZONES[1]]

    def files(self):
        return {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.root.iterdir()}

    def review(self, *, head=6, opened=OPENED, minutes=15, zones=ZONES, now=AT):
        before = self.files()
        try:
            return cutover_shift.review(self.db, self.replica, head, opened,
                                        minutes, zones, now=now)
        finally:
            self.assertEqual(self.files(), before)

    def cli(self, flags, code):
        script = Path(__file__).resolve().with_name("cutover_shift.py")
        before = self.files()
        run = subprocess.run([sys.executable, "-B", str(script), *flags], cwd=self.root,
                             capture_output=True, text=True, timeout=10)
        self.assertEqual(self.files(), before)
        self.assertEqual(run.returncode, code, run.stderr)
        for secret in ("Traceback", "private_device", "private_session", str(self.root)):
            self.assertNotIn(secret, run.stdout + run.stderr)
        if code == 2:
            self.assertEqual(run.stdout, "")
            self.assertTrue(run.stderr)
            return
        self.assertEqual(run.stderr, "")
        return json.loads(run.stdout)

    def test_spring_forward_preserves_elapsed_time_and_zone_order(self):
        expected = mount.check_cutover(self.db, self.replica, 6)
        with patch.object(mount, "check_cutover", wraps=mount.check_cutover) as check:
            result = self.review()
            check.assert_called_once_with(self.db, self.replica, 6)
        self.assertEqual(result["audit"], expected)
        self.assertEqual(result["opened_utc"], "2026-03-08T06:55:00Z")
        self.assertEqual(result["due_utc"], "2026-03-08T07:10:00Z")
        self.assertEqual(result["reviewed_utc"], "2026-03-08T07:00:00Z")
        self.assertEqual(result["remaining_seconds"], 600)
        self.assertEqual(result["clocks"], [
            dict(zone="America/New_York", opened=OPENED, due="2026-03-08T03:10:00-04:00",
                 reviewed="2026-03-08T03:00:00-04:00"),
            dict(zone="Asia/Hong_Kong", opened="2026-03-08T14:55:00+08:00",
                 due="2026-03-08T15:10:00+08:00", reviewed=AT)])
        self.assertIs(result["replay"], True)
        self.assertEqual(self.cli(self.flags + ["--at", AT], 0), result)

    def test_repeated_hour_has_two_distinct_instants(self):
        opened = "2026-11-01T01:55:00-04:00"
        later = "2026-11-01T01:05:00-05:00"
        result = self.review(opened=opened, now=later)
        self.assertEqual(result["clocks"][0], dict(
            zone=ZONES[0], opened=opened, due="2026-11-01T01:10:00-05:00", reviewed=later))
        self.assertEqual(result["remaining_seconds"], 300)
        self.assertEqual(result["decision"], "READY")
        earlier = self.review(opened=opened, now="2026-11-01T01:05:00-04:00")
        self.assertEqual(earlier["window"], "EARLY")
        self.assertEqual(earlier["remaining_seconds"], 3900)

    def test_half_open_window_and_signed_seconds(self):
        for at, window, seconds, decision in [
                ("06:54:59", "EARLY", 901, "HOLD"),
                ("06:55:00", "OPEN", 900, "READY"),
                ("07:09:59", "OPEN", 1, "READY"),
                ("07:10:00", "EXPIRED", 0, "HOLD"),
                ("07:10:01", "EXPIRED", -1, "HOLD")]:
            with self.subTest(at=at):
                result = self.review(now=f"2026-03-08T{at}Z")
                self.assertEqual(result["audit"]["decision"], "PASS")
                self.assertEqual(result["window"], window)
                self.assertEqual(result["decision"], decision)
                self.assertEqual(result["remaining_seconds"], seconds)
                self.assertIs(type(result["remaining_seconds"]), int)
        expired = self.cli(self.flags + ["--at", "2026-03-08T07:10:00Z"], 4)
        self.assertEqual(expired["window"], "EXPIRED")

    def test_live_review_samples_once_after_audit(self):
        check = mount.check_cutover
        with patch.object(cutover_shift, "_utc_now",
                          return_value=datetime(2026, 3, 8, 7, 10, tzinfo=timezone.utc)) as clock:
            def audit(*args):
                result = check(*args)
                clock.assert_not_called()
                return result

            with patch.object(mount, "check_cutover", side_effect=audit) as call:
                result = cutover_shift.review(self.db, self.replica, 6, OPENED, 15, ZONES)
                call.assert_called_once_with(self.db, self.replica, 6)
            clock.assert_called_once_with()
        self.assertIs(result["replay"], False)
        self.assertEqual(result["decision"], "HOLD")
        self.assertEqual(result["remaining_seconds"], 0)

    def test_cli_without_at_uses_real_utc(self):
        before = datetime.now(timezone.utc).replace(microsecond=0)
        flags = self.flags.copy()
        flags[flags.index(OPENED)] = before.strftime("%Y-%m-%dT%H:%M:%SZ")
        live = self.cli(flags, 0)
        after = datetime.now(timezone.utc)
        self.assertIs(live["replay"], False)
        self.assertTrue(live["reviewed_utc"].endswith("Z"))
        reviewed = datetime.fromisoformat(live["reviewed_utc"].replace("Z", "+00:00"))
        self.assertLessEqual(before, reviewed)
        self.assertLessEqual(reviewed, after)

    def test_recheck_after_append_does_not_reuse_pass_or_move_the_deadline(self):
        first = self.review()
        self.assertEqual(first["decision"], "READY")
        mount.merge_persistent([self.event(7)], 5, self.db)
        later = self.review(now="2026-03-08T07:01:00Z")
        self.assertEqual(later["decision"], "HOLD")
        self.assertEqual(later["window"], "OPEN")
        self.assertEqual(later["due_utc"], first["due_utc"])
        self.assertEqual(later["audit"]["blockers"], ["HEAD_CHANGED", "BEHIND"])
        self.assertEqual(self.cli(self.flags + ["--at", AT], 4), self.review())
        mount.sync_page(self.db, self.replica)
        stale = self.review()
        self.assertEqual(stale["audit"]["blockers"], ["HEAD_CHANGED"])
        self.assertEqual(stale["decision"], "HOLD")
        self.assertEqual(self.review(head=7)["decision"], "READY")

    def test_open_window_does_not_clear_an_empty_match(self):
        self.db.unlink()
        self.replica.unlink()
        mount.merge_persistent([], 5, self.db)
        mount.sync_page(self.db, self.replica)
        result = self.review(head=0)
        self.assertEqual(result["window"], "OPEN")
        self.assertEqual(result["audit"]["status"], "MATCH")
        self.assertEqual(result["audit"]["blockers"], ["EMPTY"])
        self.assertEqual(result["decision"], "HOLD")

    def test_divergence_has_priority_even_when_expired(self):
        with closing(sqlite3.connect(self.replica)) as conn:
            conn.execute("UPDATE events SET second = 99 WHERE id = 3")
            conn.commit()
        for at in (AT, "2026-03-08T07:10:01Z"):
            with self.subTest(at=at):
                result = self.cli(self.flags + ["--at", at], 3)
                self.assertEqual(result, self.review(now=at))
                self.assertEqual(result["decision"], "HOLD")
                self.assertEqual(result["audit"]["first_bad_id"], 3)
                self.assertEqual(result["audit"]["reason"], "CHANGED")

    def test_minimum_and_maximum_duration_with_fractional_offset(self):
        zones = ["Asia/Kathmandu", "UTC", *ZONES, "Europe/London"]
        opened = "2026-01-01T00:00:00+05:45"
        for minutes, due in [(1, "2025-12-31T18:16:00Z"), (1440, "2026-01-01T18:15:00Z")]:
            with self.subTest(minutes=minutes):
                result = self.review(opened=opened, minutes=minutes, zones=zones, now=opened)
                self.assertEqual(result["due_utc"], due)
                self.assertEqual(result["remaining_seconds"], minutes * 60)
                self.assertEqual([c["zone"] for c in result["clocks"]], zones)
                self.assertEqual(result["clocks"][0]["opened"], opened)

    def test_invalid_timestamps_in_both_positions(self):
        for value in (False, 0, "", "2026-02-29T00:00:00Z", "2026-01-01T24:00:00Z",
                      "2026-01-01T12:00:60Z", "2026-01-01T00:00:00", "2026-01-01T00:00Z",
                      "2026-01-01 00:00:00Z", "2026-01-01T00:00:00.01Z", AT + "\n",
                      "2026-01-01T00:00:00-00:00", "2026-01-01T00:00:00+24:00",
                      "2026-01-01T00:00:00+01:60", "2026-01-01T00:00:00+0800"):
            for field in ("opened", "now"):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    self.review(**{field: value})

    def test_unrepresentable_utc_deadline_or_local_clock_is_an_input_error(self):
        for options in [
                dict(opened="0001-01-01T00:00:00+08:00"),
                dict(opened="9999-12-31T23:59:00Z", zones=["UTC"]),
                dict(opened="9999-12-31T18:00:00Z", zones=["Asia/Hong_Kong"]),
                dict(now="0001-01-01T00:00:00Z", zones=["America/New_York"])]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.review(**options)

    def test_invalid_duration_zones_and_plan(self):
        for field, invalid in [
                ("minutes", [True, 0, -1, 1441, 15.0, "15", None]),
                ("zones", [[], ["UTC", "UTC"], "UTC", ("UTC",), [None], ["../UTC"],
                           ["Mars/Olympus"], ["localtime"], ["right/UTC"], ["posix/UTC"],
                           [*ZONES, "UTC", "Europe/Paris", "Asia/Tokyo", "Asia/Seoul"]]),
                ("head", [True, -1, "6", 6.0, 2**63])]:
            for value in invalid:
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    self.review(**{field: value})

    def test_cli_rejects_duplicate_arguments_and_invalid_values(self):
        flags = self.flags + ["--at", AT]
        for name, value in zip(flags[::2], flags[1::2]):
            with self.subTest(duplicate=name, value=value):
                self.cli(flags + [f"{name}={value}"], 2)
        for original, bad in [("15", "1.5"), ("6", "-1"), (OPENED, "2026-03-08"),
                              (AT, "2026-03-08T07:00:00-00:00"), (ZONES[0], "No/Such")]:
            with self.subTest(bad=bad):
                invalid = flags.copy()
                invalid[invalid.index(original)] = bad
                self.cli(invalid, 2)
        self.cli(self.flags[:-4], 2)

    def test_bad_checkpoint_and_missing_replica_never_repaired(self):
        with closing(sqlite3.connect(self.replica)) as conn:
            conn.execute("DELETE FROM checkpoint")
            conn.commit()
        self.cli(self.flags + ["--at", AT], 2)
        self.replica.unlink()
        self.cli(self.flags + ["--at", AT], 2)


if __name__ == "__main__":
    unittest.main()
