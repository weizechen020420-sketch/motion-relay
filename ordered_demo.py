"""Measure ordering across real sender exits using synthetic wrist events."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory

from lease_guard import set_guard
from leased_outbox import LeasedOutbox
from loopback_inbox import serve
from ordered_consumer import drain
from receiver import Inbox
from wire_demo import launch, require

ROOT = Path(__file__).resolve().parent


def snapshot(path, stream, now):
    """This lab has a single stream and no writer active during observation."""
    with closing(Inbox(path)) as box:
        before = box.rows()
        added = drain(box.db, *stream)
        ordered = box.db.execute("""
            SELECT device,session,seq,at,label,first_seen FROM ordered_events
            WHERE device=? AND session=? ORDER BY seq""", stream).fetchall()
        require(before == box.rows(), "Consumer altered the inbox")
        require(ordered == before[:len(ordered)], "Consumer altered an event")
        arrival = sorted(before, key=lambda row: (row[5], row[2]))
        return dict(second=now, arrival=[r[2] for r in arrival], added=added,
                    visible=[r[2] for r in ordered], held=len(before)-len(ordered))


def scenario(lost):
    with TemporaryDirectory() as tmp:
        sender, receiver = Path(tmp)/"out.db", Path(tmp)/"in.db"
        with closing(LeasedOutbox(sender)) as box:
            events = [box.enqueue("standup_chair", 8), box.enqueue("walk", 9)]
            set_guard(box.db, True)
            stream = box.stream
        trace = []
        with serve(receiver, drop_first=lost) as lab:
            def step(t, phase, port=None):
                code = launch(sender, port or lab.port, t, phase)
                frame = snapshot(receiver, stream, t)
                trace.append(dict(**frame, sender_exit=code, http=list(lab.statuses)))
                require(lab.posts == len(lab.statuses), "Unaccounted request")

            if lost:
                step(10, "lost")
            else:
                with socket.socket() as reserved:
                    reserved.bind(("127.0.0.1", 0))
                    step(10, "refused", reserved.getsockname()[1])
            step(11, "created")
            step(14, "idle")
            step(15, "confirmed")
            step(16, "idle")

        expected = [[1], [2], [], [], []] if lost else [[], [], [], [1, 2], []]
        require([s["added"] for s in trace] == expected, "Unexpected release sequence")
        require(trace[-1]["arrival"] == ([1, 2] if lost else [2, 1]), "Fault not reproduced")
        require(trace[-1]["http"] == ([201, 201, 200] if lost else [201, 201]),
                "Unexpected receiver outcomes")
        with closing(Inbox(receiver)) as box:
            rows = box.rows()
        require(rows == [(*m.key, m.at, m.label, t)
                         for m, t in zip(events, (10 if lost else 15, 11))],
                "Original timestamps or payloads lost")
        released = {seq: s["second"] for s in trace for seq in s["added"]}
        return dict(trace=trace, events=[
            dict(seq=r[2], label=r[4], captured=r[3], received=r[5],
                 visible=released[r[2]], held_seconds=released[r[2]]-r[5])
            for r in rows])


def main():
    from ordered_page import render
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = dict(synthetic=True, refused=scenario(False), lost=scenario(True))
    for name, content in (("ordered_results.json", (json.dumps(data, indent=2)+"\n").encode()),
                          ("ordered.html", render(data).encode())):
        if args.check:
            require((ROOT/name).read_bytes() == content, name + " differs from this run")
        else:
            (ROOT/name).write_bytes(content)
    for case in ("refused", "lost"):
        final = data[case]["trace"][-1]
        print(case, "arrival", final["arrival"], "visible", final["visible"],
              "hold (s)", [e["held_seconds"] for e in data[case]["events"]])


if __name__ == "__main__":
    main()
