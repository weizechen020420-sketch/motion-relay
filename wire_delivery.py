"""One leased delivery at a fixed simulation instant to a loopback lab."""
from contextlib import closing
import http.client
import json

from leased_outbox import LeasedOutbox


def _post(message, port, now):
    body = json.dumps(dict(device=message.device, session=message.session,
                           seq=message.seq, at=message.at, label=message.label,
                           now=now)).encode("utf-8")
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=3)) as client:
        client.request("POST", "/events", body, {"Content-Type": "application/json"})
        with client.getresponse() as response:
            return response.status


def attempt(sender, port, now, *, owner="east", ttl=5):
    """Try at most one event. Only a confirmed live lease can leave the queue."""
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("Invalid lab port")
    with closing(LeasedOutbox(sender)) as box:
        lease = box.claim(owner, now, ttl)
        if lease is None:
            return "idle"
        try:
            status = _post(lease.message, port, now)
        except (OSError, http.client.HTTPException):
            return "offline"
        if status == 409:
            return "conflict"
        if status not in (200, 201):
            return "rejected"
        if not box.complete(lease, status, now):
            return "stale"
        return "created" if status == 201 else "duplicate"
