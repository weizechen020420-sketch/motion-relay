"""Replay a dropped acknowledgement and an out-of-order recovery on localhost."""
import argparse
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from leased_outbox import LeasedOutbox
from loopback_inbox import serve
from marker_delivery import deliver
from progress import report
from session_seal import seal
from wire_delivery import attempt

ROOT = Path(__file__).resolve().parent
START = 1797757200
ROSTER = [dict(device="unit", session="run", ref="A01", due=START)]
LIMITS = (5, 10, 15)


def require(ok, stage):
    if not ok:
        raise RuntimeError("Unexpected result at " + stage)


def exercise():
    with TemporaryDirectory() as folder:
        sender = Path(folder)/"sender.db"
        receiver = Path(folder)/"receiver.db"
        with closing(LeasedOutbox(sender)) as box:
            for at in range(START-3, START):
                box.enqueue("walk", at)
            seal(box.db, "unit", "run")
        frames = []

        def record(seconds, action):
            checks = [report(receiver, ROSTER, START+seconds, limit) for limit in LIMITS]
            frames.append(dict(seconds=seconds, action=action, checks=checks))

        with serve(receiver) as lab:
            require(deliver(sender, "unit", "run", lab.port) == "created", "seal")
        with serve(receiver, drop_first=True) as lab:
            require(attempt(sender, lab.port, START) == "offline", "lost reply")
            record(0, "commit")
            record(9, "quiet")
            require(attempt(sender, lab.port, START+10) == "duplicate", "retry")
            record(10, "retry")
            with closing(LeasedOutbox(sender)) as box:
                held = box.claim("west", START+11, 9)
                require(held.message.seq == 2, "reservation")
            require(attempt(sender, lab.port, START+13) == "created", "third")
            record(13, "third")
            record(19, "gap")
            require(attempt(sender, lab.port, START+20) == "created", "second")
            record(20, "second")
            record(60, "closed")
        require(lab.statuses == [201, 200, 201, 201] and lab.posts == 4, "event requests")
        with closing(LeasedOutbox(sender)) as box:
            require(not box.pending(), "pending")
        rows = [f["checks"][1]["sessions"][0] for f in frames]
        require([r["status"] for r in rows] == [
            "ACTIVE", "ACTIVE", "STALLED", "ACTIVE", "ACTIVE", "COMPLETE", "COMPLETE"], "states")
        require([r["missing"] for r in rows] == [2, 2, 2, 1, 1, 0, 0], "coverage")
        require(rows[2]["idle"] == 10 and rows[3]["idle"] == 0, "age")
        return dict(synthetic=True, event_decisions=lab.statuses, frames=frames)


def render(trace):
    from progress_page import page
    return page(trace, LIMITS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = exercise()
    for name, value in [("progress_results.json", json.dumps(data, indent=2)+"\n"),
                        ("progress.html", render(data))]:
        path = ROOT / name
        if args.check:
            require(path.read_bytes() == value.encode(), name)
        else:
            path.write_bytes(value.encode())
    print("PASS | HTTP 200 at +10s still stalled, new event at +13s, complete at +20s")


if __name__ == "__main__":
    main()
