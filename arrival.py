"""Check expected first uploads on demand. No notifications leave this process."""
import argparse
from collections import Counter
import json
from pathlib import Path
import time

from arrival_audit import scan
from receiver import unique_fields

LIMIT = 1024 * 1024
STATES = ("SILENT", "LATE", "WAITING", "ON_TIME")


def read_roster(path):
    with Path(path).open("rb") as stream:
        data = stream.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ValueError("Roster too large")
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique_fields)


def check(database, roster, now):
    rows = scan(database, roster, now)
    counts = Counter(r["status"] for r in rows)
    return dict(observed=now, counts={s: counts[s] for s in STATES},
                alerts=[r["ref"] for r in rows if r["status"] == "SILENT"],
                sessions=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database")
    parser.add_argument("roster")
    parser.add_argument("--at", type=int, help="Override the clock for a matching test snapshot")
    args = parser.parse_args()
    try:
        roster = read_roster(args.roster)
        now = int(time.time()) if args.at is None else args.at
        result = check(args.database, roster, now)
    except (OSError, ValueError, RecursionError, RuntimeError):
        parser.exit(2, "No decision. Check the roster, receiver database and clock.\n")
    print(json.dumps(result, indent=2))
    return int(bool(result["alerts"]))


if __name__ == "__main__":
    raise SystemExit(main())
