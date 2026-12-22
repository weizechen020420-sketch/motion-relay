"""Keep an on-demand incident journal separate from a Motion Relay receiver."""
import argparse
import json
from pathlib import Path
import time

from arrival import read_roster
from incident_store import history, record
from progress import report


def observe(receiver, roster_path, journal, now, timeout):
    target = Path(journal).resolve()
    for source in (Path(receiver).resolve(strict=True), Path(roster_path).resolve(strict=True)):
        if target == source or (target.exists() and target.samefile(source)):
            raise ValueError("Use a separate journal")
        if str(target) in {str(source) + suffix for suffix in ("-journal", "-wal", "-shm")}:
            raise ValueError("Reserved path")
    roster = read_roster(roster_path)
    sample = report(receiver, roster, now, timeout)
    changes = record(target, roster, sample)
    return dict(observed=now, alerts=sample["alerts"], changes=changes)


def episodes(events):
    """Summarize observed spans. A recovery can precede a complete recording."""
    spans = {}
    for event in events:
        key = event["ref"], event["episode"]
        if event["kind"] == "OPEN":
            spans[key] = dict(ref=key[0], episode=key[1], opened=event["at"],
                              reason=event["status"], recovered=None, seconds=None)
        elif event["kind"] == "RECOVER":
            spans[key].update(recovered=event["at"], seconds=event["at"]-spans[key]["opened"])
        spans[key]["last_transition_status"] = event["status"]
    return list(spans.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="Scan once and append changes")
    check.add_argument("receiver")
    check.add_argument("roster")
    check.add_argument("journal")
    check.add_argument("--timeout", required=True, type=int)
    check.add_argument("--at", type=int, help="Clock override for a matching simulation snapshot")
    show = commands.add_parser("history", help="Read the existing journal")
    show.add_argument("journal")
    args = parser.parse_args()
    try:
        if args.command == "history":
            events = history(args.journal)
            data = dict(episodes=episodes(events), events=events)
        else:
            now = int(time.time()) if args.at is None else args.at
            data = observe(args.receiver, args.roster, args.journal, now, args.timeout)
    except (OSError, ValueError, RuntimeError, KeyError, TypeError):
        parser.exit(2, "No decision. Check the journal, roster, receiver, timeout and clock.\n")
    print(json.dumps(data, indent=2))
    return int(bool(data.get("alerts")))


if __name__ == "__main__":
    raise SystemExit(main())
