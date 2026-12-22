"""Test crash evidence, portable HTML and malformed synthetic events."""
from contextlib import closing
from html.parser import HTMLParser
import http.client
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from loopback_inbox import serve
from receiver import Inbox
import wire_page


class LabTest(unittest.TestCase):
    def test_rejected_body_does_not_consume_lost_reply(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"lab.db"
            with serve(path, drop_first=True) as lab:
                def post(body):
                    with closing(http.client.HTTPConnection("127.0.0.1", lab.port, timeout=3)) as conn:
                        conn.request("POST", "/events", body)
                        with conn.getresponse() as response:
                            return response.status
                good = dict(device="unit", session="run", seq=1, at=8, now=10, label="walk")
                for key, value in (("seq", True), ("label", []), ("now", -1), ("device", "a b")):
                    self.assertEqual(post(json.dumps(dict(good, **{key: value}))), 400)
                self.assertEqual(post('{"seq":2,'+json.dumps(good)[1:]), 400)
                self.assertEqual(post("x"*4097), 413)
                self.assertEqual(lab.statuses, [])
                with self.assertRaises(http.client.RemoteDisconnected):
                    post(json.dumps(good))
                self.assertEqual(post(json.dumps(good)), 200)
            with closing(Inbox(path)) as db:
                self.assertEqual(len(db.rows()), 1)

    def test_archive_timing_and_ownership(self):
        data = json.loads((wire_page.ROOT/"wire_results.json").read_bytes())
        for key, first_exit, posts in (("refused", 71, [0,1,1,2,2]), ("lost", 72, [1,2,2,3,3])):
            trace = data[key]["trace"]
            self.assertEqual([x["exit"] for x in trace], [first_exit,0,0,73,0])
            self.assertEqual([x["posts"] for x in trace], posts)
            self.assertEqual([x["pending"] for x in trace], [[1,2],[1],[1],[],[]])
            self.assertEqual([x["second"] for x in trace], [10,11,14,15,16])
            self.assertEqual(data[key]["first_seen"], [10 if key=="lost" else 15,11])

    def test_page_matches_recorded_runs(self):
        page = wire_page.build()
        self.assertEqual(page, (wire_page.ROOT/"wire.html").read_bytes())
        HTMLParser().feed(page.decode())
        self.assertEqual(page.count(b"<section "), 2)
        self.assertEqual(page.count(b"<tr>"), 12)
        self.assertIn(b"201 / 201 / 200", page)
        for marker in (b"src=", b"href=", b"<script"):
            self.assertNotIn(marker, page)
