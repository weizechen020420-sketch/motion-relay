"""Exercise the local HTTP wire and the SQLite commit boundary."""
from http.client import RemoteDisconnected
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import receiver


def body(**fields):
    doc = dict(device="unit", session="a", seq=1, at=0, label="walk")
    doc.update(fields)
    return json.dumps(doc).encode("utf8")


class TestInbox(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "events.sqlite"
        self.db = receiver.Inbox(self.path)
        self.addCleanup(lambda: self.db.close())

    def test_ack_lost_after_commit(self):
        with self.assertRaises(RemoteDisconnected):
            receiver.post(self.db, body(), 3, drop=True)
        self.db.close()
        self.db = receiver.Inbox(self.path)
        self.assertEqual(self.db.rows(), [("unit", "a", 1, 0, "walk", 3)])
        self.assertEqual(receiver.post(self.db, body(), 7), 200)
        self.assertEqual(self.db.rows(), [("unit", "a", 1, 0, "walk", 3)])

    def test_semantically_identical_json(self):
        self.assertEqual(receiver.post(self.db, body(), 1), 201)
        alternative = json.dumps(json.loads(body()), sort_keys=True, indent=2).encode()
        self.assertEqual(receiver.post(self.db, alternative, 9), 200)
        self.assertEqual(self.db.rows()[0][-1], 1)

    def test_conflicting_payload_does_not_overwrite(self):
        self.assertEqual(receiver.post(self.db, body(), 1), 201)
        for modified in (body(label="review"), body(at=1)):
            self.assertEqual(receiver.post(self.db, modified, 2), 409)
            self.assertEqual(self.db.rows(), [("unit", "a", 1, 0, "walk", 1)])

    def test_sequence_is_scoped(self):
        for fields in ({}, {"session": "b"}, {"device": "other"}, {"seq": 2}):
            self.assertEqual(receiver.post(self.db, body(**fields), 1), 201)
        self.assertEqual(len(self.db.rows()), 4)

    def test_out_of_order_no_overwrite(self):
        for seq in (3, 1, 2):
            self.assertEqual(receiver.post(self.db, body(seq=seq), 5), 201)
        self.assertEqual([t[2] for t in self.db.rows()], [1, 2, 3])

    def test_invalid_counters(self):
        for field, values in (("seq", (0, -1, True, 2.5, "3", 2**63)),
                              ("at", (-1, False, None, 1.0, 2**63))):
            for value in values:
                with self.subTest(field=field, value=value):
                    self.assertEqual(receiver.post(self.db, body(**{field: value}), 1), 400)
        self.assertEqual(self.db.rows(), [])

    def test_future_timestamp(self):
        self.assertEqual(receiver.post(self.db, body(at=5), 4), 400)
        self.assertEqual(receiver.post(self.db, body(at=5), 5), 201)

    def test_strict_fields(self):
        for raw in (body(session="a"*33), body(device=""), body(device="unit\n"),
                    body(label="unknown"), body(label=[]), body(extra=True),
                    body(session=None), body(device="Unit")):
            self.assertEqual(receiver.post(self.db, raw, 1), 400)
        self.assertEqual(self.db.rows(), [])

    def test_malformed_json_and_duplicate_keys(self):
        duplicate = b'{"seq":1,' + body()[1:]
        for raw in (b"null", b"[]", b"{}", b"oops", b"\xff", duplicate):
            self.assertEqual(receiver.post(self.db, raw, 1), 400)
        self.assertEqual(self.db.rows(), [])

    def test_bad_route_and_type(self):
        self.assertEqual(receiver.post(self.db, body(), 1, path="/other"), 404)
        self.assertEqual(receiver.post(self.db, body(), 1, mime="text/plain"), 415)
        self.assertEqual(self.db.rows(), [])

    def test_payload_limit(self):
        self.assertEqual(receiver.post(self.db, body().ljust(receiver.LIMIT + 1), 1), 413)
        self.assertEqual(receiver.post(self.db, body().ljust(receiver.LIMIT), 1), 201)


class TestReceipt(unittest.TestCase):
    def test_recovery_log(self):
        data = json.loads(receiver.render())
        self.assertEqual((data["requests"], data["unique_events"]), (78, 72))
        self.assertEqual(data["lost_responses"], 6)
        self.assertEqual(data["database_reopens"], 6)
        self.assertEqual(data["duplicate_replies"], 6)
        self.assertEqual([r["seq"] for r in data["recovery"]], [7, 16, 28, 35, 59, 69])
        for record in data["recovery"]:
            self.assertEqual(record["response"], 200)
            self.assertEqual(record["retry_s"], record["committed_s"] + 1)

    def test_report_matches_bytes(self):
        self.assertEqual(receiver.render(), receiver.REPORT.read_bytes())


if __name__ == "__main__":
    unittest.main()
