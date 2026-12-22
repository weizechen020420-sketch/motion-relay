"""Read a single receiver stream without creating, skipping or sending events."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from gap_watch import inspect_gap
from handoff import clocks


def report(path, device, session, now, threshold=5):
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
        state = inspect_gap(db, device, session, now, threshold)
    return dict(state=state, observed=clocks(now), threshold=threshold)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path")
    parser.add_argument("device")
    parser.add_argument("session")
    parser.add_argument("--now", type=int, required=True, help="Receiver UTC Unix seconds")
    parser.add_argument("--threshold", type=int, default=5, help="Positive whole seconds")
    args = parser.parse_args()
    try:
        result = report(**vars(args))
    except (ValueError, sqlite3.Error, OSError, RuntimeError):
        parser.exit(2, "No decision. Check the database, receiver clock, stream format and time zones.\n")
    print(json.dumps(result, indent=2))
    return 1 if result["state"]["status"] == "ALERT" else 0


if __name__ == "__main__":
    raise SystemExit(main())
