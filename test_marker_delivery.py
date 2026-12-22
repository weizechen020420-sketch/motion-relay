"""Exercise real loopback receipts, retries and misleading success responses."""
from contextlib import closing
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from loopback_inbox import serve
from marker_delivery import deliver, ROUTE
from marker_demo import exercise, render, ROOT, KEY
from marker_store import accept, pending, received
from outbox import Outbox
from session_seal import seal


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.sender = Path(folder.name) / "sender.db"
        self.receiver = Path(folder.name) / "receiver.db"
        with closing(Outbox(self.sender)) as box:
            box.enqueue("walk", 1)
            self.marker = seal(box.db, *KEY)

    def remaining(self):
        with closing(sqlite3.connect(self.sender)) as db:
            return pending(db, *KEY)

    def test_receipt_targets_only_one_stream(self):
        with serve(self.receiver) as lab:
            self.assertEqual(deliver(self.sender, "unit", "other", lab.port), "idle")
            self.assertEqual(deliver(self.sender, *KEY, lab.port), "created")
            self.assertEqual(deliver(self.sender, *KEY, lab.port), "idle")
        self.assertEqual((lab.posts, lab.statuses), (1, [201]))
        self.assertIsNone(self.remaining())
        with closing(Outbox(self.sender)) as box:
            self.assertEqual([m.seq for m in box.pending()], [1])

    def test_conflict_does_not_overwrite_or_confirm(self):
        other = dict(self.marker, final_seq=2)
        with closing(sqlite3.connect(self.receiver)) as db:
            self.assertEqual(accept(db, other), 201)
        with serve(self.receiver) as lab:
            self.assertEqual(deliver(self.sender, *KEY, lab.port), "conflict")
        self.assertEqual(self.remaining(), self.marker)
        with closing(sqlite3.connect(self.receiver)) as db:
            self.assertEqual(received(db, *KEY), other)

    def test_bad_requests_never_store(self):
        good = json.dumps(self.marker).encode()
        with serve(self.receiver) as lab:
            for body, status, mime in [
                    (good[:-1] + b',"final_seq":1}', 400, "application/json"),
                    (json.dumps(dict(self.marker, final_seq=True)).encode(), 400, "application/json"),
                    (good, 415, "text/plain"), (b"z"*1025, 413, "application/json"),
                    (b"\xff", 400, "application/json")]:
                with closing(HTTPConnection("127.0.0.1", lab.port, timeout=3)) as client:
                    client.request("POST", ROUTE, body, {"Content-Type": mime})
                    with client.getresponse() as reply:
                        self.assertEqual(reply.status, status)
        self.assertEqual(lab.statuses, [])
        with closing(sqlite3.connect(self.receiver)) as db:
            self.assertIsNone(received(db, *KEY))

    def test_misleading_replies_leave_marker_pending(self):
        class Peer(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        valid = json.dumps({"stored": self.marker}).encode()
        for status, body, expected in [
                (200, valid.replace(b"run", b"other"), "invalid"),
                (201, valid.replace(b"1", b"true"), "invalid"),
                (200, valid[:-1]+b',"stored":null}', "invalid"),
                (201, valid[:-1]+b',"extra":true}', "invalid"),
                (200, b"{}", "invalid"), (200, b"", "invalid"),
                (503, valid, "rejected"), (202, valid, "rejected")]:
            with self.subTest(body=body, status=status), HTTPServer(("127.0.0.1", 0), Peer) as lab:
                lab.timeout = 3
                worker = Thread(target=lab.handle_request, daemon=True)
                worker.start()
                result = deliver(self.sender, *KEY, lab.server_port)
                worker.join(4)
                self.assertFalse(worker.is_alive())
                self.assertEqual(result, expected)
                self.assertEqual(self.remaining(), self.marker)

    def test_replay_and_report(self):
        trace = exercise()
        frames = trace["frames"]
        self.assertEqual([r["marker_posts"] for r in frames], [0, 1, 1, 0, 0])
        self.assertEqual([r["marker_pending"] for r in frames], [True, True, False, False, False])
        self.assertEqual([r["marker_rows"] for r in frames], [0, 1, 1, 1, 1])
        self.assertEqual([r["first_missing"] for r in frames], [None, 3, 3, 3, None])
        self.assertEqual(trace, json.loads((ROOT / "marker_results.json").read_bytes()))
        self.assertEqual(render(trace).encode(), (ROOT / "marker.html").read_bytes())
        self.assertIn('href="marker.html"', (ROOT / "index.html").read_text(encoding="utf-8"))
