"""AI-assisted crash replay from live synthetic loopback measurements."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from incident_store import history, record
from incidents import episodes
from progress_demo import ROSTER, START, exercise as measure

ROOT = Path(__file__).resolve().parent
CHILD = """
import json, os, sys
from incident_store import record
from progress_demo import ROSTER
changes = record(sys.argv[1], ROSTER, json.load(sys.stdin))
if sys.argv[2] == "stop":
    if len(changes) != 1 or changes[0]["kind"] != "OPEN":
        raise RuntimeError("Expected a new incident")
    os._exit(71)
print(json.dumps(changes))
"""


def fresh(path, sample, stop=False):
    child = subprocess.run([sys.executable, "-B", "-c", CHILD, str(path),
                            "stop" if stop else "retry"], cwd=ROOT,
                           input=json.dumps(sample), text=True, capture_output=True, timeout=12)
    if stop:
        if child.returncode != 71 or child.stdout:
            raise RuntimeError("Failed to stop after commit")
        return child.returncode
    child.check_returncode()
    return json.loads(child.stdout)


def exercise():
    samples = [frame["checks"][0] for frame in measure()["frames"]]
    steps = []
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/"incidents.db"
        for sample in samples:
            elapsed = sample["observed"] - START
            if elapsed == 9:
                exit_code = fresh(path, sample, True)
                changes = history(path)
                replay = fresh(path, sample)
                if replay or history(path) != changes:
                    raise RuntimeError("Crash replay duplicated an incident")
            elif elapsed == 19:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    writes = list(pool.map(lambda _: fresh(path, sample), range(2)))
                sizes = sorted(map(len, writes))
                if sizes != [0, 1]:
                    raise RuntimeError("Concurrent checks must produce one opening")
                changes = writes[0] + writes[1]
            else:
                changes = record(path, ROSTER, sample)
            row, = sample["sessions"]
            steps.append(dict(seconds=elapsed, status=row["status"], missing=row["missing"],
                              alarm=bool(sample["alerts"]), changes=changes))
        events = history(path)
        try:
            record(path, ROSTER, samples[1])
        except ValueError:
            if history(path) != events:
                raise RuntimeError("Old report altered journal")
        else:
            raise RuntimeError("Stale observation accepted")
        if [(e["episode"], e["kind"], e["at"]-START) for e in events] != [
                (1, "OPEN", 9), (1, "RECOVER", 13), (2, "OPEN", 19), (2, "RECOVER", 20)]:
            raise RuntimeError("Incident history differs")
    return dict(synthetic=True, timeout=5, post_commit_exit=exit_code,
                changes_after_restart=len(replay), parallel_writes=sizes,
                stale_rejected=True, samples=steps, episodes=episodes(events))


def main():
    from incident_page import page
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = exercise()
    for name, value in [("incident_results.json", json.dumps(data, indent=2)+"\n"),
                        ("incidents.html", page(data))]:
        path = ROOT / name
        if args.check:
            if path.read_bytes() != value.encode():
                raise SystemExit("Stale file " + name)
        else:
            path.write_bytes(value.encode())
    print("PASS | 3 alert samples, 2 incidents, 2 recoveries, no duplicate after restart")


if __name__ == "__main__":
    main()
