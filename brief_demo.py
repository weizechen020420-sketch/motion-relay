"""Replay the November 2026 New York clock change with a synthetic receiver."""
import argparse
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from brief import instant, page, panel
from incident_store import record
from progress import report
from receiver import Inbox
from relay import Message
from shift_brief import brief

CUT = instant("2026-11-01T05:30:00Z")
ZONES = ("America/New_York", "Asia/Hong_Kong")
BOUNDS = (CUT-3600, CUT, CUT+3600, CUT+7200)
ROOT = Path(__file__).resolve().parent


def simulate(folder):
    db, journal = folder / "receiver.db", folder / "journal.db"
    if db.exists() or journal.exists():
        raise ValueError("Use an empty temporary directory")
    roster = [dict(ref="A01", device="east", session="demo", due=CUT-120),
              dict(ref="B02", device="west", session="demo", due=CUT)]
    with closing(Inbox(db)) as inbox:
        for delta in (-3600, -120, 0, 240, 3600, 3660, 7200):
            now = CUT + delta
            if delta in (240, 3660):
                device = "east" if delta == 240 else "west"
                if inbox.accept(Message(device, "demo", 1, now, "walk"), now) != 201:
                    raise RuntimeError("Expected a new receipt")
            record(journal, roster, report(db, roster, now, 10800))
    return journal


def exercise():
    with TemporaryDirectory() as tmp:
        path = simulate(Path(tmp))
        shifts = [brief(path, a, b) for a, b in zip(BOUNDS, BOUNDS[1:])]
        try:
            brief(path, CUT, BOUNDS[-1]+1)
        except ValueError:
            pass
        else:
            raise RuntimeError("Accepted a future report")
    if [[e["ref"] for e in s["carry_out"]] for s in shifts] != [["A01", "B02"], ["B02"], []]:
        raise RuntimeError("Wrong outstanding incidents")
    for prev, following in zip(shifts, shifts[1:]):
        if prev["carry_out"] != following["carry_in"]:
            raise RuntimeError("Handoff mismatch")
    if [len(s["changes"]) for s in shifts] != [2, 1, 1]:
        raise RuntimeError("Counted a transition twice")
    titles = ("01 · 第一次 01:30 交班", "02 · 第二次 01:30 交班", "03 · 下一班确认恢复")
    return page([panel(s, ZONES, title) for s, title in zip(shifts, titles)], demo=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    target = ROOT / "brief.html"
    data = exercise().encode("utf-8")
    if args.check:
        if target.read_bytes() != data:
            raise SystemExit("Shift report changed")
    else:
        target.write_bytes(data)
    print("PASS | repeated 01:30, pending 2 / 1 / 0, boundary counted once, future report rejected")


if __name__ == "__main__":
    main()
