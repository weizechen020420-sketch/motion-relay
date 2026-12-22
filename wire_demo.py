"""Restart leased senders against a real loopback HTTP receiver."""
import argparse
from contextlib import closing
import http.client
import json
import multiprocessing
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from unittest.mock import patch

from lease_guard import set_guard
from leased_outbox import LeasedOutbox
from live_review import review
from loopback_inbox import serve
from receiver import Inbox
import wire_delivery

ROOT = Path(__file__).resolve().parent


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def worker(path, port, now, phase):
    """Use a fresh interpreter. Crash hooks stop before normal sender cleanup."""
    original_post = wire_delivery._post
    original_complete = LeasedOutbox.complete

    def post(*args):
        try:
            return original_post(*args)
        except ConnectionRefusedError:
            if phase == "refused":
                os._exit(71)
            raise
        except http.client.RemoteDisconnected:
            if phase == "lost":
                os._exit(72)
            raise

    def complete(box, claim, status, at):
        done = original_complete(box, claim, status, at)
        if done and phase == "confirmed" and claim.message.seq == 1 and claim.generation == 2:
            os._exit(73)
        return done

    with patch.object(wire_delivery, "_post", post), patch.object(LeasedOutbox, "complete", complete):
        result = wire_delivery.attempt(path, port, now, owner="east" if now == 10 else "west")
    require(phase in ("idle", "created") and result == phase, "Unexpected sender result")


def launch(sender, port, now, phase):
    process = multiprocessing.get_context("spawn").Process(
        target=worker, args=(sender, port, now, phase))
    process.start()
    try:
        process.join(timeout=12)
        require(process.exitcode == {"refused": 71, "lost": 72, "confirmed": 73,
                                    "created": 0, "idle": 0}[phase],
                "Sender did not reach the requested boundary")
        return process.exitcode
    finally:
        if process.is_alive():
            process.kill()
            process.join()
        process.close()


def scenario(lost):
    with TemporaryDirectory() as tmp:
        sender, receiver = Path(tmp)/"out.db", Path(tmp)/"in.db"
        with closing(LeasedOutbox(sender)) as box:
            events = [box.enqueue("walk", 8), box.enqueue("review", 9)]
            set_guard(box.db, True)
        with closing(Inbox(receiver)) as inbox:
            require(not inbox.rows(), "Expected an empty receiver")
        trace = []
        with serve(receiver, drop_first=lost) as lab:
            def step(now, phase, expected, port=None):
                exit_code = launch(sender, lab.port if port is None else port, now, phase)
                result = review(sender, receiver, now)["report"]
                snapshot = result["shift"]["snapshot"]
                with closing(LeasedOutbox(sender)) as box, closing(Inbox(receiver)) as inbox:
                    pending = [m.seq for m in box.pending()]
                    stored = {row[2]: row[-1] for row in inbox.rows()}
                    stream_next = box.next_seq()
                observed = (pending, stored, list(lab.statuses), snapshot["action"])
                require(observed == expected, f"Unexpected evidence at t={now}: {observed}")
                require(lab.posts == len(lab.statuses), "Unexpected extra HTTP request")
                require(result["ledger"]["awaiting_ack"] == int(lost and now < 15),
                        "Unexpected missing receipt count")
                require(result["decision"] == ("PENDING" if pending else "MATCHED"),
                        "Ledger mismatch")
                require(stream_next == 3, "Sequence changed across restarts")
                trace.append(dict(second=now, exit=exit_code, pending=pending,
                                  received=sorted(stored), posts=lab.posts, server_codes=list(lab.statuses),
                                  awaiting_ack=result["ledger"]["awaiting_ack"],
                                  next_action=snapshot["action"]))

            initial = {1: 10} if lost else {}
            codes = [201] if lost else []
            if lost:
                step(10, "lost", ([1, 2], initial, codes, "SEND"))
            else:
                # Reserve a port without listening. This refuses TCP on loopback.
                with socket.socket() as reserved:
                    reserved.bind(("127.0.0.1", 0))
                    step(10, "refused", ([1, 2], initial, codes, "SEND"),
                         reserved.getsockname()[1])
            after = {**initial, 2: 11}
            step(11, "created", ([1], after, codes+[201], "WAIT"))
            step(14, "idle", ([1], after, codes+[201], "WAIT"))
            arrival = 10 if lost else 15
            final = ([], {1: arrival, 2: 11}, codes+[201, 200 if lost else 201], "CLEAR")
            step(15, "confirmed", final)
            step(16, "idle", final)
        with closing(Inbox(receiver)) as inbox:
            require(inbox.rows() == [(*m.key, m.at, m.label, at)
                                     for m, at in zip(events, [arrival, 11])],
                    "A payload or first arrival changed")
        return dict(trace=trace, first_seen=[arrival, 11], next_id=3)


def exercise():
    return dict(synthetic=True, refused=scenario(False), lost=scenario(True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = exercise()
    content = (json.dumps(data, indent=2) + "\n").encode()
    target = ROOT/"wire_results.json"
    if args.check:
        require(target.read_bytes() == content, "Wire replay differs")
    else:
        target.write_bytes(content)
    for name in ("refused", "lost"):
        print(name, data[name]["first_seen"], data[name]["trace"][-1])
