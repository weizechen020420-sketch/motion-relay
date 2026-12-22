"""AI-assisted, synthetic cross-shift replay on disposable SQLite receivers."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from fair_consumer import drain_fair
from marker_store import accept
from receiver import Inbox
from relay import Message
from timeline_check import audit

ROOT = Path(__file__).resolve().parent
KEY = ("tracker", "demo")
START = datetime(2026, 11, 1, 5, 58, tzinfo=timezone.utc)
ZONES = ("UTC", "America/New_York", "Asia/Hong_Kong")
WORKER = """
import os, sys
from timeline_demo import Inbox, record
inbox = Inbox(sys.argv[1])
record(inbox, 3, 2)
os._exit(76)
"""


def record(inbox, seq, minute, status=201):
    event = Message(*KEY, seq, seq, "walk" if seq > 1 else "standup_chair")
    if inbox.accept(event, 100 + 60 * minute) != status:
        raise RuntimeError("Unexpected receipt")


def seal(db, count, code=201):
    if accept(db, dict(device=KEY[0], session=KEY[1], final_seq=count)) != code:
        raise RuntimeError("Unexpected marker")


def capture(path, minute):
    report = audit(path, *KEY)
    instant = START + timedelta(minutes=minute)
    report["times"] = [instant.astimezone(ZoneInfo(z)).isoformat(timespec="minutes") for z in ZONES]
    with closing(Inbox(path)) as inbox:
        report["keys"] = [r[2] for r in inbox.rows()]
    return report


def simulate(mode):
    if mode not in ("early", "late", "conflict"):
        raise ValueError("Unknown scenario")
    with TemporaryDirectory() as folder:
        path = Path(folder) / "receiver.db"
        with closing(Inbox(path)) as inbox:
            for seq in (1, 2, 4, 5, 6, 7, 8):
                record(inbox, seq, 0)
            if mode == "early":
                seal(inbox.db, 8)
            drain_fair(inbox.db, [KEY], batch=8)
            frames = [capture(path, 0)]
            record(inbox, 4, 1, 200)
            frames.append(capture(path, 1))

        # Crash at the boundary between storing the missing key and projecting it.
        proc = subprocess.run([sys.executable, "-B", "-c", WORKER, str(path)],
                              cwd=ROOT, capture_output=True, timeout=15)
        if proc.returncode != 76:
            raise RuntimeError("Missing crash checkpoint")
        frames.append(capture(path, 2))
        with closing(Inbox(path)) as inbox:
            for minute in (3, 4, 5):
                drain_fair(inbox.db, [KEY], batch=2)
                frames.append(capture(path, minute))
            seal(inbox.db, 7 if mode == "conflict" else 8, 200 if mode == "early" else 201)
            frames.append(capture(path, 6))

        expected = ["GAP", "GAP", "DRAIN", "DRAIN", "DRAIN",
                    "COMPLETE" if mode == "early" else "OPEN",
                    "CONFLICT" if mode == "conflict" else "COMPLETE"]
        if [f["status"] for f in frames] != expected:
            raise RuntimeError("Unexpected handoff decision")
        return frames


def build():
    cases = {m: simulate(m) for m in ("early", "late", "conflict")}
    template = (ROOT / "timeline.template").read_text(encoding="utf-8")
    return template.replace("@@REPORT@@", json.dumps(cases, sort_keys=True, separators=(",", ":")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    path = ROOT / "timeline.html"
    output = build().encode()
    if args.check:
        if path.read_bytes() != output:
            raise SystemExit("Stale timeline.html")
        print("PASS | 21 timeline checks across 3 post-commit exits and a clock change")
    else:
        path.write_bytes(output)


if __name__ == "__main__":
    main()
