"""AI-assisted local HTTP lab for delivering a sealed stream's final number."""
from contextlib import closing
import http.client
import json
from pathlib import Path
import sqlite3

from marker_store import confirm, pending, validate
from receiver import unique_fields

ROUTE = "/v1/session-end"
LIMIT = 1024


def decode(body):
    if len(body) > LIMIT:
        raise ValueError("Body too large")
    return json.loads(body.decode("utf-8"), object_pairs_hook=unique_fields)


def _exchange(port, marker):
    body = json.dumps(marker).encode("utf-8")
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=3)) as client:
        client.request("POST", ROUTE, body, {"Content-Type": "application/json"})
        with client.getresponse() as reply:
            if reply.status == 409:
                return "conflict"
            if reply.status not in (200, 201):
                return "rejected"
            sizes = reply.headers.get_all("Content-Length", [])
            if (reply.headers.get_all("Content-Type") != ["application/json"]
                    or "Transfer-Encoding" in reply.headers or len(sizes) != 1
                    or not sizes[0].isascii() or not sizes[0].isdigit()
                    or len(sizes[0]) > 4 or not 0 < int(sizes[0]) <= LIMIT):
                return "invalid"
            receipt = decode(reply.read())
            if (type(receipt) is not dict or set(receipt) != {"stored"}
                    or validate(receipt["stored"]) != marker):
                return "invalid"
            return "created" if reply.status == 201 else "duplicate"


def deliver(sender, device, session, port):
    """Try once. No database writer lock is held while awaiting a reply."""
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid loopback port")
    uri = Path(sender).resolve(strict=True).as_uri() + "?mode=rw"
    with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
        marker = pending(db, device, session)
        if marker is None:
            return "idle"
        try:
            outcome = _exchange(port, marker)
        except (OSError, http.client.HTTPException):
            return "offline"
        except (ValueError, RecursionError):
            return "invalid"
        if outcome in ("created", "duplicate") and not confirm(db, marker):
            return "stale"
        return outcome
