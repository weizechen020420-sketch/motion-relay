"""Loopback-only HTTP transport for synthetic, disposable delivery trials.

One worker serializes requests. The caller supplies the test clock. This lab
provides no authentication and must never be used with real device records.
"""
from concurrent.futures import Future
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import re
import sqlite3
from threading import Thread

import relay
import marker_delivery
import marker_store
from receiver import Inbox


def _unique(pairs):
    row = dict(pairs)
    if len(row) != len(pairs):
        raise ValueError("Duplicate field")
    return row


def _event(body):
    row = json.loads(body.decode("utf-8"), object_pairs_hook=_unique)
    if type(row) is not dict or row.keys() != {"device", "session", "seq", "at", "label", "now"}:
        raise ValueError("Unexpected fields")
    for key in ("device", "session"):
        if type(row[key]) is not str or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", row[key]):
            raise ValueError("Invalid stream")
    for key in ("seq", "at", "now"):
        if type(row[key]) is not int or not (1 if key == "seq" else 0) <= row[key] < 2**63:
            raise ValueError("Invalid number")
    if type(row["label"]) is not str or row["label"] not in (*relay.LABELS, "review"):
        raise ValueError("Invalid label")
    return relay.Message(row["device"], row["session"], row["seq"], row["at"], row["label"]), row["now"]


class _Handler(BaseHTTPRequestHandler):
    timeout = 2

    def log_message(self, *args):
        pass

    def _reply(self, code, body=b""):
        self.close_connection = True
        self.send_response(code)
        if body:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def send_error(self, code, message=None, explain=None):
        self._reply(code)

    def do_POST(self):
        self.server.posts += 1
        if self.path not in ("/events", marker_delivery.ROUTE):
            return self._reply(404)
        sizes = self.headers.get_all("Content-Length", [])
        if ("Transfer-Encoding" in self.headers or len(sizes) != 1
                or not re.fullmatch("[0-9]+", sizes[0])):
            return self._reply(400)
        if len(sizes[0]) > 4 or int(sizes[0]) > 4096:
            return self._reply(413)
        size = int(sizes[0])
        is_marker = self.path == marker_delivery.ROUTE
        if is_marker:
            if self.headers.get_all("Content-Type") != ["application/json"]:
                return self._reply(415)
            if size > marker_delivery.LIMIT:
                return self._reply(413)
        try:
            body = self.rfile.read(size)
            if len(body) != size:
                return self._reply(400)
            if is_marker:
                marker = marker_store.validate(marker_delivery.decode(body))
            else:
                message, now = _event(body)
        except (ValueError, RecursionError):
            return self._reply(400)
        try:
            if is_marker:
                status = marker_store.accept(self.server.inbox.db, marker)
            else:
                status = self.server.inbox.accept(message, now)
        except sqlite3.Error:
            return self._reply(503)
        # accept() returns after the transaction exits. A disconnected client
        # cannot know whether its message made it to disk.
        self.server.statuses.append(status)
        if self.server.drop_first and status == 201:
            self.server.drop_first = False
            self.close_connection = True
            return
        if is_marker and status in (200, 201):
            return self._reply(status, json.dumps({"stored": marker}).encode("utf-8"))
        self._reply(status)


class _Server(HTTPServer):
    def handle_error(self, request, client_address):
        # Never emit a traceback with request data. Escalate a failed handler
        # at teardown so a bug cannot silently masquerade as a lost reply.
        self.failed = True


@contextmanager
def serve(path, *, drop_first=False):
    """Yield a lab exposing port and statuses until the test finishes."""
    ready = Future()
    with _Server(("127.0.0.1", 0), _Handler) as lab:
        lab.port = lab.server_port
        lab.drop_first = drop_first
        lab.statuses = []
        lab.posts = 0
        lab.failed = False

        def run():
            try:
                with closing(Inbox(path)) as inbox:
                    lab.inbox = inbox
                    ready.set_result(None)
                    lab.serve_forever(poll_interval=0.05)
            except Exception:
                if not ready.done():
                    ready.set_exception(RuntimeError("Cannot start loopback inbox"))
                else:
                    lab.failed = True

        worker = Thread(target=run, daemon=True)
        worker.start()
        try:
            ready.result()
            yield lab
        finally:
            if ready.exception() is None:
                lab.shutdown()
            worker.join()
        if lab.failed:
            raise RuntimeError("Loopback inbox failed")
