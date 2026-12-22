"""Reproduce a missing motion event across New York's repeated hour."""
import argparse
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from gap_report import report
from ordered_consumer import drain
from receiver import Inbox, post
from relay import Message

ROOT = Path(__file__).resolve().parent
START = int(datetime(2026, 11, 1, 5, 59, 55, tzinfo=timezone.utc).timestamp())


def exercise():
    trace = []
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/"inbox.db"
        with closing(Inbox(path)) as box:
            def send(seq, offset, expected=201):
                event = Message("unit", "run", seq, START-10+seq, "walk")
                code = post(box, json.dumps(asdict(event)).encode(), START+offset)
                if code != expected:
                    raise RuntimeError("Unexpected receipt")

            def check(offset, decision, released=()):
                frame = report(path, "unit", "run", START+offset)
                if frame["state"]["status"] != decision:
                    raise RuntimeError("Unexpected status at second " + str(offset))
                trace.append(dict(second=offset, released=list(released), **frame))

            send(3, 0)
            check(0, "WAIT")
            send(2, 4)
            check(4, "WAIT")
            send(3, 5, expected=200)
            check(5, "ALERT")
            if drain(box.db, "unit", "run"):
                raise RuntimeError("Skipped a gap")
            check(60, "ALERT")
            send(1, 61)
            check(61, "READY")
            released = drain(box.db, "unit", "run")
            if released != [1, 2, 3] or drain(box.db, "unit", "run"):
                raise RuntimeError("Unexpected replay")
            check(62, "IDLE", released)
    return dict(synthetic=True, trace=trace)


def main():
    from gap_page import render
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    data = exercise()
    check = parser.parse_args().check
    for name, payload in (("gap_results.json", json.dumps(data, indent=2)+"\n"),
                          ("gap.html", render(data))):
        target = ROOT/name
        if not check:
            target.write_bytes(payload.encode())
        elif target.read_bytes() != payload.encode():
            raise SystemExit("Changed evidence in " + name)
    print("Gap replay |", [(f["second"], f["state"]["status"]) for f in data["trace"]])


if __name__ == "__main__":
    main()
