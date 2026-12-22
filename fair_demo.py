"""AI-assisted replay of three synthetic wrist devices against local SQLite."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

from fair_consumer import drain_fair
from ordered_consumer import drain
from receiver import Inbox
from relay import Message

ROOT = Path(__file__).resolve().parent
STREAMS = [(device, "demo") for device in "abc"]
SLOTS = 2
CHILD = """
import os, sqlite3, sys
from fair_demo import turn
db = sqlite3.connect(sys.argv[1])
turn(db, sys.argv[2])
os._exit(73)
"""


def turn(db, policy):
    if policy == "rotate":
        return drain_fair(db, STREAMS, batch=SLOTS)
    if policy != "fixed":
        raise ValueError("Unknown policy")
    rows = []
    for key in STREAMS:
        for seq in drain(db, *key, batch=SLOTS - len(rows)):
            rows.append((*key, seq))
        if len(rows) == SLOTS:
            break
    return rows


def receive(inbox, name, seq, tick):
    if inbox.accept(Message(name, "demo", seq, 0, "walk"), tick) != 201:
        raise RuntimeError("Expected a new synthetic event")


def run(burst, gap, policy):
    with TemporaryDirectory() as folder:
        path = Path(folder) / "inbox.db"
        with closing(Inbox(path)) as inbox:
            for name, count in (("a", burst), ("b", 2), ("c", 2)):
                for seq in range(1, count + 1):
                    if not (gap and name == "b" and seq == 1):
                        receive(inbox, name, seq, 0)
        # First worker commits and dies without returning its list to the caller.
        result = subprocess.run([sys.executable, "-B", "-c", CHILD, str(path), policy],
                                cwd=ROOT, capture_output=True, timeout=15)
        if result.returncode != 73:
            raise RuntimeError("Worker missed the exit checkpoint")
        with closing(Inbox(path)) as inbox:
            db = inbox.db
            # Within one polling turn only the set of visible keys matters.
            first = db.execute("SELECT device, session, seq FROM ordered_events "
                               "ORDER BY device, session, seq").fetchall()
            rounds = [first]
            for tick in range(2, (burst + 4) // SLOTS + 1):
                if tick == 3 and gap:
                    receive(inbox, "b", 1, tick)
                rounds.append(turn(db, policy))
            rows = db.execute("SELECT device, session, seq, at, label, first_seen "
                              "FROM ordered_events ORDER BY device, session, seq").fetchall()
            if rows != inbox.rows() or len(rows) != burst + 4 or turn(db, policy):
                raise RuntimeError("Incomplete or duplicated projection")
            positions = {key: 0 for key in STREAMS}
            timeline = []
            for tick, group in enumerate(rounds, 1):
                if len(group) != SLOTS:
                    raise RuntimeError("Unused capacity")
                cells = []
                for device, session, seq in group:
                    positions[device, session] += 1
                    if positions[device, session] != seq or (gap and device == "b" and tick < 3):
                        raise RuntimeError("Sequence or gap violation")
                    cells.append(device.upper() + str(seq))
                timeline.append(cells)
            return timeline


def replay():
    return {f"{burst}-{gap}": {policy: run(burst, gap, policy)
                                for policy in ("fixed", "rotate")}
            for burst in (4, 12, 24) for gap in (0, 1)}


def build():
    template = (ROOT / "fair.template").read_text(encoding="utf-8")
    return template.replace("@@TRACE@@", json.dumps(replay(), sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    page = build().encode()
    path = ROOT / "fair.html"
    if args.check:
        if path.read_bytes() != page:
            raise SystemExit("Stale fair.html")
        print("PASS | 12 SQLite schedules with 12 abrupt post-commit exits")
    else:
        path.write_bytes(page)


if __name__ == "__main__":
    main()
