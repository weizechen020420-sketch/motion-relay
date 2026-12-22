"""Generate an AI-assisted, offline cutover rehearsal from synthetic SQLite data."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta
import json
from pathlib import Path
import sqlite3
import tempfile

from cutover_shift import review
from mount import merge_persistent, sync_page

ROOT = Path(__file__).resolve().parent
STARTS = ("2026-11-01T05:55:00Z", "2026-03-08T06:55:00Z")
ZONES = ["America/New_York", "Asia/Hong_Kong", "Europe/London"]


def capture():
    """Evaluate each possible handoff against actual files, without any network."""
    with tempfile.TemporaryDirectory() as temp:
        source, copy = (Path(temp) / n for n in ("events.db", "replica.db"))
        events = [dict(device="A", session="S1", activity="walk", seq=i, second=i-1)
                  for i in range(1, 8)]
        merge_persistent(events[:6], 5, source)
        sync_page(source, copy)
        cases = []
        for case in ("matched", "late", "changed"):
            if case == "late":
                merge_persistent(events[6:], 5, source)
            if case == "changed":
                sync_page(source, copy)
                with closing(sqlite3.connect(copy)) as conn:
                    with conn:
                        conn.execute("UPDATE events SET second=3 WHERE id=3")
            before = source.read_bytes(), copy.read_bytes()
            seasons = []
            for start in STARTS:
                t0 = datetime.fromisoformat(start.replace("Z", "+00:00"))
                steps = []
                for minute in range(-1, 17):
                    instant = t0 + timedelta(minutes=minute)
                    row = review(source, copy, 6, start, 15, ZONES, now=instant.isoformat())
                    expected = "READY" if case == "matched" and 0 <= minute < 15 else "HOLD"
                    if (row["decision"] != expected or not row["replay"]
                            or row["remaining_seconds"] != (15-minute)*60):
                        raise ValueError("Unexpected review window or decision")
                    if steps and row["audit"] != steps[0]["audit"]:
                        raise ValueError("Unexpected data change while reading a fixed case")
                    steps.append(row)
                # Store the repeated audit once per timeline.
                audit = steps[0]["audit"]
                for step in steps:
                    del step["audit"]
                seasons.append(dict(audit=audit, steps=steps))
            if before != (source.read_bytes(), copy.read_bytes()):
                raise ValueError("The review modified one of its inputs")
            cases.append(dict(name=case, seasons=seasons))
        return cases


def build():
    template = (ROOT / "shift_replay.template").read_text(encoding="utf-8")
    data = json.dumps(capture(), separators=(",", ":"), sort_keys=True)
    if template.count("@@TRACE@@") != 1 or "</" in data:
        raise ValueError("Unexpected trace or template")
    return template.replace("@@TRACE@@", data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    path = ROOT / "shift-replay.html"
    data = build().encode("utf-8")
    if args.check:
        if path.read_bytes() != data:
            raise SystemExit("Regenerate shift-replay.html")
    else:
        path.write_bytes(data)
    print("PASS | 108 handoff checks across two clock changes and three database states")


if __name__ == "__main__":
    main()
