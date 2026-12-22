"""Build a portable evidence page from the checked-in process ledger."""
from html import escape
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAGE = HERE / "leases.html"


def upgrade():
    data = json.loads((HERE / "guard.json").read_bytes())
    before, after = data["mixed"]
    if (data["schema"] != 1 or data["synthetic"] is not True or
            [before["guard"], after["guard"]] != [False, True] or len(data["crashes"]) != 4):
        raise ValueError("Unexpected migration report")

    def pair(item):
        status = "Guard on" if item["guard"] else "Guard off"
        deleted = "Deleted" if item["old_delete"] else "Blocked"
        confirmed = "Accepted" if item["current_confirmed"] else "Rejected"
        return f"""<div><h3>{status}</h3><dl>
        <dt>Old sender’s delete</dt><dd>{deleted}</dd>
        <dt>Current confirmation</dt><dd>{confirmed}</dd>
        <dt>Orphan leases</dt><dd>{int(item['orphan_leases'])}</dd></dl></div>"""

    def step(row):
        action = {"enable": "Install", "disable": "Remove"}[row["operation"]]
        phase = {"before": "before commit", "after": "after commit"}[row["exit"]]
        state = "on" if row["recovered_guard"] else "off"
        retry = "applied the change" if row["retry_changed"] else "made no change"
        return f"""<details><summary>{action} · exit {phase}</summary>
        <p>The guard was {state} on restart. Retrying {retry}.
        Event #{int(row['pending'][0])} remained in the queue. The next ID was #{int(row['next_seq'])}.</p></details>"""

    return f"""<article id="upgrade">
    <h2>04 · Can an older sender delete a reserved event?</h2>
    <p>A version 1 worker remembers event #1. A version 2 worker reserves it.
    The old confirmation arrives late. Compare what the same SQLite file permits under each policy.</p>
    <div class="grid">{pair(before)}{pair(after)}</div>
    <p>A database trigger protects reserved events until the current worker completes.
    Removing the guard requires draining every lease, even an expired one.</p>
    <h3>Interrupt a schema change</h3>
    <p>Choose an exit point to see what a fresh connection found.</p>
    {''.join(step(row) for row in data['crashes'])}
    <p><a href="guard.json">Migration results</a> · <a href="LEASES.md#upgrade">Rollout notes</a></p>
    </article>"""


def build():
    data = json.loads((HERE / "leases.json").read_bytes())
    old, new, crash = data["cases"]
    retry = crash["recovery"]
    if [c["mode"] for c in data["cases"]] != ["snapshot", "leased", "crash"]:
        raise ValueError("Unexpected case order")

    def ids(group):
        return " + ".join("#" + escape(str(n)) for n in group) or "None"

    def card(c, css, name, reason):
        return f"""<article class="{css}"><h2>{name}</h2>
        <div class="pair"><b>{ids(c['selected'])}</b> selected</div>
        <dl><dt>Unique events stored</dt><dd>{len(c['stored'])}</dd>
        <dt>Still waiting</dt><dd>{ids(c['pending'])}</dd></dl>
        <details><summary>Why did this happen?</summary><p>{reason}</p></details></article>"""

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>Motion Relay · Two senders, one queue</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f3f5ef;color:#123538;font:16px/1.55 system-ui,sans-serif}}
main,header div{{max-width:980px;width:91%;margin:auto}}header{{padding:18px 0;background:#103033;color:white;font-weight:650}}
header span{{color:#abef99;float:right;font:14px/1.8 monospace}}
main{{padding:36px 0}}h1,h2,p{{margin:0 0 12px}}h1{{font-size:clamp(2rem,5.5vw,3.7rem);letter-spacing:-.05em;line-height:1.08}}
h2{{font-size:1.2rem;letter-spacing:-.02em}}p{{max-width:78ch}}.grid{{display:grid;grid-template-columns:1fr 1fr;gap:18px;margin:24px 0 18px}}
article,section{{border-radius:14px;padding:clamp(16px,3vw,28px);background:white;border:1px solid #d3dfd7}}
.pair{{padding:12px 16px;border-radius:8px;background:#ffe6c9}}.new .pair{{background:#d3f4da}}
b{{font-size:1.6rem;margin-right:6px}}dl{{display:grid;grid-template-columns:1fr auto;gap:8px}}dd{{font-weight:700;text-align:right;margin:0}}
summary{{cursor:pointer;font-weight:640;color:#09604c}}details p{{margin-top:10px}}section{{background:#103033;color:white}}
section summary{{color:#b9f3ad;padding:8px 0}}section p{{color:#e1efea}}footer{{margin-top:22px;font-size:.9rem;color:#496265}}a{{color:#116452}}
@media(max-width:660px){{.grid{{grid-template-columns:1fr}}header span{{float:none;display:block}}}}
#upgrade{{margin-top:18px}}#upgrade .grid>div{{padding:14px 16px;background:#fff0dc;border-radius:10px}}
#upgrade .grid>div+div{{background:#e2f5e6}}#upgrade h3{{margin:8px 0}}#upgrade details{{border-top:1px solid #d3dfd7;padding:10px 0}}
#upgrade details p{{margin:8px 0}}#upgrade dd{{overflow-wrap:anywhere}}#upgrade dl{{grid-template-columns:1fr minmax(0,auto)}}
</style></head>
<body><header><div>Motion Relay <span>SQLite / concurrent delivery</span></div></header>
<main><h1>Two senders, one queue</h1>
<p>Two processes choose from the same two messages. Both finish choosing before either can deliver.
How much work gets done in one round?</p>
<div class="grid">
{card(old, "old", "01 · Read the oldest row", "Both workers see the same first row. The receiver accepts one write and recognizes the retry. Event #2 has to wait.")}
{card(new, "new", "02 · Reserve before sending", "One worker reserves the oldest row in a short transaction. The other skips the active reservation and takes the next row. Completion order may vary.")}
</div>
<section><h2>03 · What if a sender exits right after storage?</h2>
<p>At second {retry['first_seen']}, the receiver stored {ids(crash['stored'])}. The sender for {ids(crash['pending'])} exited before clearing its reservation. Can another worker safely take over?</p>
<details><summary>Try at {retry['blocked_at']} s · one second early</summary>
<p>Blocked. The queue still holds one message, but its five-second lease remains active.</p></details>
<details><summary>Try at {retry['reclaimed_at']} s · exact expiry</summary>
<p>Generation {retry['generation']} takes over. The receiver returns {retry['code']} for the identical event, keeps the first arrival at {retry['first_seen']} s and adds no row.
Pending after confirmation: {retry['remaining']}.</p></details></section>
{upgrade()}
<footer>Recorded process runs · Synthetic events and virtual seconds · AI-assisted study. The receiver runs locally without network transport. This comparison measures one forced interleaving, not sustained throughput.
<p><a href="wire.html">HTTP recovery</a> · <a href="handoff.html">Cross-time-zone handoff</a> · <a href="leases.json">Raw results</a> · <a href="LEASES.md">Reproduce / 中文上手</a></p></footer></main></body></html>
""".encode("utf-8")


if __name__ == "__main__":
    PAGE.write_bytes(build())
