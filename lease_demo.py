"""Reproduce a duplicate selection and recovery from a crash after an inbox commit."""
import argparse
from contextlib import closing
import json
import multiprocessing
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from leased_outbox import LeasedOutbox
from outbox import Outbox
from receiver import Inbox

REPORT = Path(__file__).with_name("leases.json")


def require(condition, detail):
    if not condition:
        raise RuntimeError(detail)


def participant(folder, mode, name, barrier):
    box_type = Outbox if mode == "snapshot" else LeasedOutbox
    with closing(box_type(folder / "send.db")) as box, closing(Inbox(folder / "in.db")) as inbox:
        barrier.wait(timeout=15)
        if mode == "snapshot":
            msg = box.pending(1)[0]
        else:
            ticket = box.claim(name, 10, 5)
            msg = ticket.message
        # Both choices must be made before either process contacts the receiver.
        barrier.wait(timeout=15)
        status = inbox.accept(msg, 10)
        if mode == "crash" and msg.seq == 1:
            require(status == 201, "Expected an initial inbox write")
            # Observe the attempted delivery without letting the next worker
            # read this log. Only SQLite controls recovery.
            (folder / name).write_text(json.dumps([msg.seq, status, False]), encoding="utf-8")
            os._exit(73)  # No sender completion and no connection cleanup.
        cleared = (box.ack(msg, status) if mode == "snapshot"
                   else box.complete(ticket, status, 10))
        (folder / name).write_text(json.dumps([msg.seq, status, cleared]), encoding="utf-8")


def run_case(mode):
    if mode not in ("snapshot", "leased", "crash"):
        raise ValueError("Invalid mode")
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        sender, receiver = folder / "send.db", folder / "in.db"
        with closing(Outbox(sender)) as box:
            events = [box.enqueue("walk", 8), box.enqueue("review", 9)]
        with closing(Inbox(receiver)) as inbox:
            require(not inbox.rows(), "Unexpected existing rows")
        context = multiprocessing.get_context("spawn")
        barrier = context.Barrier(2)
        names = ["east", "west"]
        workers = [context.Process(target=participant, args=(folder, mode, n, barrier))
                   for n in names]
        try:
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(timeout=25)
            expected = [0, 73] if mode == "crash" else [0, 0]
            require(all(w.exitcode is not None for w in workers), "Worker timed out")
            require(sorted(w.exitcode for w in workers) == expected, "Unexpected exit code")
        finally:
            for worker in workers:
                if worker.is_alive():
                    worker.kill()
                    worker.join()
        results = [json.loads((folder / n).read_text(encoding="utf-8"))
                   for n in names]
        with closing(LeasedOutbox(sender)) as box, closing(Inbox(receiver)) as inbox:
            rows = inbox.rows()
            pending = [m.seq for m in box.pending()]
            if mode == "crash":
                require(sorted(results) == [[1, 201, False], [2, 201, True]], "Unexpected crash log")
            summary = dict(mode=mode, selected=sorted(r[0] for r in results),
                           codes=sorted(r[1] for r in results), stored=[r[2] for r in rows],
                           cleared=sum(r[2] for r in results), pending=pending)
            require(rows == [(*m.key, m.at, m.label, 10) for m in
                             (events[:1] if mode == "snapshot" else events)], "Bad first write")
            if mode == "snapshot":
                require(summary["codes"] == [200, 201] and pending == [2], "Race missing")
            elif mode == "leased":
                require(summary["codes"] == [201, 201] and pending == [], "Lost work")
            else:
                require(pending == [1], "Crash lost the pending message")
                require(box.claim("backup", 14, 5) is None, "Early takeover")
                takeover = box.claim("backup", 15, 5)
                require(takeover and takeover.message == events[0] and
                        takeover.generation == 2, "Failed to reclaim event")
                status = inbox.accept(takeover.message, 15)
                require(status == 200 and box.complete(takeover, status, 15), "Failed retry")
                require(inbox.rows() == rows and not box.pending(), "Replay altered inbox")
                summary["recovery"] = dict(blocked_at=14, reclaimed_at=15, seq=takeover.message.seq,
                                           generation=takeover.generation, code=status,
                                           first_seen=inbox.rows()[0][-1], remaining=len(box.pending()))
            return summary


def render():
    data = dict(schema=1, synthetic=True, workers=2,
                cases=[run_case(m) for m in ("snapshot", "leased", "crash")])
    return (json.dumps(data, indent=2) + "\n").encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = render()
    if args.check:
        require(REPORT.read_bytes() == result, "Stored lease results differ")
        print("PASS | two-process contention and post-commit takeover")
    else:
        print(result.decode(), end="")
