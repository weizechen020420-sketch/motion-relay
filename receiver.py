"""Exercise the synthetic ACK-loss case with real HTTP messages and durable SQLite."""
import argparse
from dataclasses import asdict
from http.client import HTTPConnection, RemoteDisconnected
from http.server import BaseHTTPRequestHandler
import json
from pathlib import Path
import re
import socket
import sqlite3
import sys
from tempfile import TemporaryDirectory

import relay


REPORT = Path(__file__).with_name("receipt.json")
ROUTE = "/v1/events"
LIMIT = 1024
IDENTIFIER = re.compile(r"[a-z][a-z0-9_-]{0,31}")


def unique_fields(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("duplicate field")
        result[name] = value
    return result


def parse(raw):
    doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)
    if type(doc) is not dict or set(doc) != {"device", "session", "seq", "at", "label"}:
        raise ValueError("unexpected fields")
    for key in ("device", "session"):
        if type(doc[key]) is not str or not IDENTIFIER.fullmatch(doc[key]):
            raise ValueError("invalid identifier")
    for key, minimum in (("seq", 1), ("at", 0)):
        if type(doc[key]) is not int or not minimum <= doc[key] <= 2**63 - 1:
            raise ValueError("invalid counter")
    if doc["label"] not in (*relay.LABELS, "review"):
        raise ValueError("unknown label")
    return relay.Message(**doc)


class Inbox:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS received(
            device TEXT NOT NULL, session TEXT NOT NULL, seq INTEGER NOT NULL,
            at INTEGER NOT NULL, label TEXT NOT NULL, first_seen INTEGER NOT NULL,
            PRIMARY KEY (device, session, seq))""")

    def close(self):
        self.db.close()

    def rows(self):
        return self.db.execute("""SELECT device, session, seq, at, label, first_seen
                                FROM received ORDER BY device, session, seq""").fetchall()

    def accept(self, msg, now):
        if msg.at > now:
            return 400
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            saved = self.db.execute("""SELECT at, label FROM received
                    WHERE device=? AND session=? AND seq=?""", msg.key).fetchone()
            if saved is not None:
                return 200 if saved == (msg.at, msg.label) else 409
            self.db.execute("INSERT INTO received VALUES (?, ?, ?, ?, ?, ?)",
                            (*msg.key, msg.at, msg.label, now))
        return 201  # The transaction committed before any reply can be sent.


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def finish_status(self, status):
        self.send_response_only(status)
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def do_POST(self):
        inbox, now, drop = self.server
        if self.path != ROUTE:
            return self.finish_status(404)
        if self.headers.get_content_type() != "application/json":
            return self.finish_status(415)
        lengths = self.headers.get_all("Content-Length") or []
        if (len(lengths) != 1 or self.headers.get("Transfer-Encoding") is not None
                or not re.fullmatch(r"[0-9]{1,10}", lengths[0])):
            return self.finish_status(400)
        size = int(lengths[0])
        if size > LIMIT:
            return self.finish_status(413)
        raw = self.rfile.read(size)
        try:
            if len(raw) != size:
                raise ValueError("short body")
            msg = parse(raw)
        except (ValueError, RecursionError):
            return self.finish_status(400)
        status = inbox.accept(msg, now)
        if drop and status == 201:
            # Close the channel after the insert, before sending even a status line.
            self.close_connection = True
            return
        self.finish_status(status)


def post(inbox, raw, now, *, drop=False, path=ROUTE, mime="application/json"):
    """One synchronous HTTP exchange over local connected sockets, no listener."""
    if len(raw) > LIMIT + 1:
        raise ValueError("test transport accepts at most one oversize probe byte")
    client, server = socket.socketpair()
    with client, server:
        client.settimeout(3)
        server.settimeout(3)
        conn = HTTPConnection("localhost", timeout=3)
        conn.sock = client
        try:
            conn.request("POST", path, body=raw,
                         headers={"Content-Type": mime, "Connection": "close"})
            client.shutdown(socket.SHUT_WR)
            Handler(server, ("local", 0), (inbox, now, drop))
            server.shutdown(socket.SHUT_WR)
            with conn.getresponse() as response:
                response.read()
                return response.status
        finally:
            conn.close()


def exercise(path):
    case = next(c for c in relay.build()["cases"] if c["id"] == "ack")["fifo"]
    source = [relay.Message("unit", "run", r["seq"], r["at"], r["label"])
              for r in case["events"]]
    expected = [(*m.key, m.at, m.label, r["first"]) for m, r in zip(source, case["events"])]
    lost = set(relay.LINKS["ack"].lost)
    queue, interruptions = [], {}
    attempts = retries = now = 0
    db = Inbox(path)
    try:
        while now < len(source) or queue:
            if now < len(source):
                queue.append(source[now])
            for msg in queue[:relay.UPLOADS_PER_TICK]:
                attempts += 1
                raw = json.dumps(asdict(msg), separators=(",", ":")).encode()
                drop = msg.seq in lost and msg.seq not in interruptions
                try:
                    status = post(db, raw, now, drop=drop)
                except RemoteDisconnected:
                    if not drop:
                        raise
                    db.close()
                    db = Inbox(path)
                    if expected[msg.seq - 1] not in db.rows():
                        raise ValueError("commit missing after reopen")
                    interruptions[msg.seq] = dict(seq=msg.seq, committed_s=now)
                    continue
                if status == 200 and msg.seq in interruptions:
                    retries += 1
                    interruptions[msg.seq].update(retry_s=now, response=status)
                elif status != 201 or drop:
                    raise ValueError("unexpected response")
                queue.remove(msg)
            now += 1
        rows = db.rows()
        if (rows != expected or set(interruptions) != lost or retries != case["duplicates"]
                or attempts != sum(e["attempts"] for e in case["events"])
                or now - 1 != case["finished_s"]):
            raise ValueError("durable receipt differs from the simulated ledger")
        return dict(scenario="ack", policy="fifo", synthetic=True,
                    transport="HTTP/1.1 over socketpair", requests=attempts,
                    unique_events=len(rows), lost_responses=len(interruptions),
                    database_reopens=len(interruptions), duplicate_replies=retries,
                    finish_s=now - 1, records_match=True, recovery=list(interruptions.values()))
    finally:
        db.close()


def render():
    with TemporaryDirectory() as folder:
        data = exercise(Path(folder) / "events.sqlite")
    return (json.dumps(data, indent=2) + "\n").encode("utf8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = render()
    if not args.check:
        sys.stdout.buffer.write(output)
        return 0
    if output != REPORT.read_bytes():
        sys.exit("receipt.json differs from the local exchange")
    print("PASS | HTTP replies, SQLite ledger and ACK recovery match receipt.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
