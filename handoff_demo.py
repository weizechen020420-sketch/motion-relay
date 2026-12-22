"""Build the offline shift handoff study from fresh synthetic SQLite snapshots."""
import argparse
from contextlib import closing
from datetime import datetime
from html import escape
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from handoff import handoff, note, NOTES
from leased_outbox import LeasedOutbox
from lease_guard import set_guard
from outbox import Outbox
from receiver import Inbox

HERE = Path(__file__).resolve().parent
START = int(datetime.fromisoformat("2026-11-01T05:59:58+00:00").timestamp())


def require(ok):
    if not ok:
        raise RuntimeError("Unexpected handoff observation")


def exercise():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "queue.db"
        with closing(LeasedOutbox(path)) as box, closing(Inbox(Path(tmp) / "receiver.db")) as inbox:
            set_guard(box.db, True)
            event = box.enqueue("walk", START - 1)
            ready = handoff(path, START)
            first = box.claim("east", START, 5)
            require(inbox.accept(first.message, START) == 201)
            # The original response never reaches the first worker.
            waiting = handoff(path, START)
            require(box.claim("west", START + 4, 5) is None)
            due = handoff(path, START + 5)
            retry = box.claim("west", START + 5, 5)
            require(retry.message == event and retry.generation == 2)
            require(not box.complete(first, 201, START + 5))
            code = inbox.accept(retry.message, START + 5)
            require(code == 200 and box.complete(retry, code, START + 5))
            cleared = handoff(path, START + 6)
            require(inbox.rows() == [(*event.key, event.at, event.label, START)])
        # A separate unguarded database reproduces the previous release's old-ACK race.
        other = Path(tmp) / "legacy.db"
        with closing(LeasedOutbox(other)) as box, closing(Outbox(other)) as old:
            msg = old.enqueue("review", START)
            require(box.claim("east", START, 5) is not None and old.ack(msg, 201))
            broken = handoff(other, START + 1)
        cases = [ready, waiting, due, cleared, broken]
        require([c["snapshot"]["action"] for c in cases] ==
                ["SEND", "WAIT", "RECLAIM", "CLEAR", "INVESTIGATE"])
        return dict(synthetic=True, schema=1, cases=cases, retry_code=code)


def page(data):
    cases = data["cases"]
    waiting = cases[1]
    times = []
    for zone, observed in waiting["observed"].items():
        end = waiting["earliest_active_expiry"][zone]
        times.append(f'<tr><th scope="row">{escape(zone)}</th><td>{observed[11:]}</td><td>{end[11:]}</td></tr>')
    panels = []
    for i, case in enumerate(cases):
        state = case["snapshot"]
        name = state["action"]
        en, zh = NOTES[name]
        title = "Independent failure" if i == 4 else f"Step {i + 1}"
        counts = "".join(f'<div><b>{state[k]}</b>{k.title()}</div>'
                         for k in ("pending","ready","active","expired","orphan"))
        panels.append(f"""<details{' open' if i == 1 else ''}>
        <summary>{title} · {name} <small>{case['observed']['UTC'][11:19]} UTC</small></summary>
        <div class="counts">{counts}</div><p>{en}</p><p lang="zh-CN">{zh}</p>
        <details class="note"><summary>View bilingual shift note</summary>
        <pre>{escape(note(case))}</pre></details></details>""")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>Motion Relay · Across time zones</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;color:#123538;background:#f2f5ef;font:16px/1.55 system-ui,sans-serif}}
header{{background:#103033;color:#c4fac0;padding:17px 0;font-weight:650}}
main,header div{{width:min(940px,92%);margin:auto}}main{{padding:26px 0}}h1,h2,p{{margin:0 0 12px}}
h1{{font-size:clamp(2rem,5vw,3.4rem);line-height:1.1;letter-spacing:-.045em}}h2{{font-size:1.3rem;margin-top:22px}}
section,details{{border-radius:12px;padding:18px 22px;background:white;margin:12px 0;border:1px solid #d3dfd7}}
section{{background:#103033;color:white}}section p{{color:#c4fac0;margin:12px 0 0}}
table{{width:100%;font-variant-numeric:tabular-nums;border-collapse:collapse}}td,th{{padding:9px 3px;border-bottom:1px solid #426163;text-align:left}}
tr:nth-child(2){{color:#ffd699}}summary{{cursor:pointer;font-weight:670}}small{{float:right;color:#496265}}
.counts{{display:grid;grid-template-columns:repeat(5,1fr);gap:8px;margin:16px 0}}.counts div{{background:#edf5ee;padding:9px;border-radius:7px}}
b{{display:block;font-size:1.5rem}}.note{{padding:12px;background:#f2f5ef}}pre{{overflow:auto;font-size:.86rem}}
a{{color:#126253}}footer{{border-top:1px solid #bdcfc4;padding:14px 0;margin-top:20px;color:#496265;font-size:.9rem}}
@media(max-width:630px){{section,details{{padding:12px}}td,th{{font-size:.78rem;overflow-wrap:anywhere}}table{{table-layout:fixed}}small{{float:none;display:block}}.counts{{grid-template-columns:repeat(3,1fr);font-size:.84rem}}}}
</style></head><body><header><div>Motion Relay &nbsp; / &nbsp; Shift handoff</div></header>
<main><h1>Five seconds across a clock change</h1>
<p>1 November 2026 · A receiver stores an event, but its reply never arrives. When can the next team take over?</p>
<section><table><thead><tr><th>Team clock</th><th>Claimed</th><th>Expires</th></tr></thead>
<tbody>{''.join(times)}</tbody></table>
<p>New York turns its clock back. The UTC offset changes from −04:00 to −05:00. The lease still lasts {waiting['seconds_until_active_expiry']} seconds.</p></section>
<h2>Read the queue before acting</h2>
<p>Expand a snapshot to see the next action. The first four belong to one queue. The last reproduces an older sender deleting a reserved event in a separate database.</p>
{''.join(panels)}
<p>The retry returned {data['retry_code']}. The receiver kept one event and its original time. A clear queue alone cannot establish delivery.</p>
<footer>AI-assisted study · Local SQLite · Synthetic events and clock · Recorded decisions only. No live messages or alerts.
<p><a href="receipts.html">Compare receiver records</a> · <a href="handoff.json">Evidence</a> · <a href="HANDOFF.md">Reproduce / 中文上手</a> · <a href="leases.html">Concurrency lab</a></p></footer></main></body></html>
""".encode()


def outputs():
    data = exercise()
    return {"handoff.json": (json.dumps(data, indent=2) + "\n").encode(), "handoff.html": page(data)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for filename, contents in outputs().items():
        if args.check:
            if (HERE / filename).read_bytes() != contents:
                raise SystemExit("Mismatch in " + filename)
        else:
            (HERE / filename).write_bytes(contents)
    print("PASS | five queue decisions and four team clocks")
