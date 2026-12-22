"""Two identical idle inboxes, one missing final motion event."""
import argparse
from contextlib import closing
from dataclasses import asdict
from http.client import RemoteDisconnected
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from gap_watch import inspect_gap
from ordered_consumer import drain
from outbox import Outbox
from receiver import Inbox, post
from session_audit import audit
from session_seal import seal

ROOT = Path(__file__).resolve().parent
KEY = ("unit", "run")


def require(condition):
    if not condition:
        raise RuntimeError("Unexpected session-close evidence")


def replay(folder, length):
    sender = folder/"sender.db"
    receiver = folder/"receiver.db"
    frames = []

    def checkpoint(stage, box, inbox, marker, now):
        visible = drain(inbox.db, *KEY)
        local = inspect_gap(inbox.db, *KEY, now=now)
        coverage = audit(inbox.db, *KEY, marker)
        frames.append(dict(stage=stage, receiver=local["status"], added=visible,
                           pending=len(box.pending()), **coverage))

    with closing(Outbox(sender)) as box, closing(Inbox(receiver)) as inbox:
        for at in range(1, length+1):
            box.enqueue("walk", at)
        # An out-of-band trusted handoff is modeled by a JSON round trip.
        marker = json.loads(json.dumps(seal(box.db, *KEY)))
        for msg in box.pending(2):
            code = post(inbox, json.dumps(asdict(msg)).encode(), now=10)
            require(code == 201 and box.ack(msg, code))
        checkpoint("initial", box, inbox, marker, 10)
        if length == 2:
            require(frames[-1]["status"] == "COMPLETE")
            return frames
        require(frames[-1]["missing_tail"] == 1)
        last, = box.pending()
        try:
            post(inbox, json.dumps(asdict(last)).encode(), now=11, drop=True)
        except RemoteDisconnected:
            pass
        else:
            raise RuntimeError("The acknowledgement was not dropped")
        checkpoint("reply_lost", box, inbox, marker, 11)
        require(frames[-1]["status"] == "COMPLETE" and frames[-1]["pending"] == 1)

    with closing(Outbox(sender)) as box, closing(Inbox(receiver)) as inbox:
        require(seal(box.db, *KEY) == marker)
        retry, = box.pending()
        code = post(inbox, json.dumps(asdict(retry)).encode(), now=12)
        require(code == 200 and box.ack(retry, code))
        checkpoint("retried", box, inbox, marker, 12)
        require(inbox.rows()[-1][-1] == 11 and frames[-1]["added"] == [])
    return frames


def exercise():
    with TemporaryDirectory() as short, TemporaryDirectory() as long:
        return dict(synthetic=True, short=replay(Path(short), 2), long=replay(Path(long), 3))


def main():
    from session_page import render
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = exercise()
    for name, value in (("session_results.json", json.dumps(data, indent=2)+"\n"),
                        ("session.html", render(data))):
        path = ROOT/name
        if args.check:
            if path.read_bytes() != value.encode():
                raise SystemExit("Evidence mismatch in " + name)
        else:
            path.write_bytes(value.encode())
    print("Session close |", [(f["receiver"], f["status"], f["pending"])
                              for f in data["short"]+data["long"]])


if __name__ == "__main__":
    main()
