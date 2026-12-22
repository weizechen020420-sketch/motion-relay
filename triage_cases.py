"""Derive a blind evaluation packet from temporary SQLite incident records."""
import json
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from leased_outbox import LeasedOutbox
from receiver import Inbox
from receipt_check import report
from receipt_demo import simulate, T

ROOT = Path(__file__).resolve().parent
ORDER = ("expired", "clean", "orphan", "busy", "substitution", "late_conflict",
         "empty", "lost", "extra", "backlog", "retained", "conflict", "split", "multi")


def extra(folder, case):
    a, b = folder / "s.db", folder / "r.db"
    with closing(LeasedOutbox(a)) as box, closing(Inbox(b)) as inbox:
        first = box.enqueue("walk", T-10)
        if case in ("extra", "retained", "multi"):
            for i in range(3):
                event = first if not i else box.enqueue("review", T-10+i)
                if not box.complete(box.claim("east", T-4, 5), inbox.accept(event, T-4), T-4):
                    raise RuntimeError("Could not populate paired database")
            if case == "extra":
                inbox.accept(replace(first, seq=9), T)
            elif case == "retained":
                with inbox.db:
                    inbox.db.execute("DELETE FROM received WHERE seq=1")
            else:
                with closing(LeasedOutbox(a, device="peer")) as peer:
                    other = peer.enqueue("review", T-1)
                    if not peer.complete(peer.claim("west", T, 5), inbox.accept(other, T), T):
                        raise RuntimeError("Peer confirmation failed")
        else:
            box.claim("east", T-5, 5 if case in ("expired", "split") else 10)
            if case == "expired":
                inbox.accept(first, T-4)
            elif case == "late_conflict":
                inbox.accept(replace(first, at=T-11), T-4)
            elif case in ("busy", "split"):
                box.enqueue("review", T-2)
                if case == "split":
                    # Reserve the second row while the first is still active.
                    box.claim("west", T-1, 5)
            else:
                raise ValueError("Unknown case")
    return report(a, b, T)


def packet():
    data = []
    for index, name in enumerate(ORDER, 1):
        with TemporaryDirectory() as tmp:
            fn = extra if name in ("expired","busy","late_conflict","extra","retained","split","multi") else simulate
            case = fn(Path(tmp), name)
        ledger = case["ledger"]
        queue = case["shift"]["snapshot"]
        row = {"id": f"T{index:02d}"}
        row.update({key: ledger[key] for key in ("issued", "stored", "confirmed", "awaiting_ack",
                                                   "unsent", "missing", "unexpected", "conflict")})
        row.update({key: queue[key] for key in ("ready", "active", "expired", "orphan")})
        data.append(row)
    return data


if __name__ == "__main__":
    print(json.dumps(packet(), indent=2))
