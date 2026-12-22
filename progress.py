"""AI-assisted on-demand receiver check for stalled scheduled uploads."""
import argparse
import json
import time

from arrival import read_roster
from progress_audit import scan


def report(database, roster, now, timeout):
    sessions = scan(database, roster, now, timeout)
    alerts = [s["ref"] for s in sessions if s["status"] in ("SILENT", "STALLED", "CONFLICT")]
    return dict(observed=now, timeout=timeout, alerts=alerts, sessions=sessions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database")
    parser.add_argument("roster")
    parser.add_argument("--timeout", required=True, type=int, help="Seconds without a new event")
    parser.add_argument("--at", type=int, help="Receiver clock for a matching test snapshot")
    args = parser.parse_args()
    try:
        roster = read_roster(args.roster)
        now = int(time.time()) if args.at is None else args.at
        result = report(args.database, roster, now, args.timeout)
    except (OSError, ValueError, RuntimeError):
        parser.exit(2, "No decision. Check the inbox, roster, clock and timeout.\n")
    print(json.dumps(result, indent=2))
    return int(bool(result["alerts"]))


if __name__ == "__main__":
    raise SystemExit(main())
