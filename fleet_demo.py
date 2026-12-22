"""Build two reproducible handoffs across the New York autumn clock change."""
import argparse
from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from fleet import report, page
from marker_store import accept
from receiver import Inbox
from relay import Message

ROOT = Path(__file__).resolve().parent
START = 1793511000  # 2026-11-01 05:30 UTC


def add(inbox, device, seqs, final=None, now=START):
    for seq in seqs:
        if inbox.accept(Message(device, "run", seq, START - 30, "walk"), now) != 201:
            raise RuntimeError("Unexpected fixture collision")
    if final is not None:
        marker = dict(device=device, session="run", final_seq=final)
        if accept(inbox.db, marker) != 201:
            raise RuntimeError("Unexpected seal collision")


def exercise():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "receiver.db"
        with closing(Inbox(path)) as inbox:
            add(inbox, "alpha", [1, 3], 2)
            add(inbox, "beta", [5, 1, 4], 6)
            add(inbox, "gamma", [1, 2])
            add(inbox, "kappa", [], 4)
            add(inbox, "sigma", [2, 1], 2)
            before = report(path, at=START)
            add(inbox, "beta", [2, 3, 6], now=START+3600)
            add(inbox, "gamma", [], 2, now=START+3600)
            after = report(path, at=START+3600)
        if [item["counts"]["COMPLETE"] for item in (before, after)] != [1, 3]:
            raise RuntimeError("Unexpected number of complete sessions")
        return [before, after]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    reports = exercise()
    outputs = {"fleet_results.json": json.dumps(dict(synthetic=True, snapshots=reports), indent=2)+"\n",
               "fleet.html": page(reports, demo=True)}
    for name, value in outputs.items():
        path = ROOT/name
        if args.check:
            if path.read_bytes() != value.encode():
                raise SystemExit("Stale file " + name)
        else:
            path.write_bytes(value.encode())
    print("PASS | two 01:30 handoffs, 1 then 3 of 5 complete, one unresolved conflict")


if __name__ == "__main__":
    main()
