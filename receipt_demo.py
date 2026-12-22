"""Construct pairs of tiny ledgers with known delivery faults."""
import argparse
from contextlib import closing
from dataclasses import replace
from html import escape
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from leased_outbox import LeasedOutbox
from outbox import Outbox
from receiver import Inbox
from receipt_check import report, markdown

HERE = Path(__file__).resolve().parent
T = 1793512798
CASES = {
    "clean": ("All three keys match", "三条编号均对应", "MATCHED"),
    "substitution": ("A different session fills the gap", "另一会话的记录补齐了总数", "INVESTIGATE"),
    "lost": ("One reply is lost", "一条确认丢失", "PENDING"),
    "conflict": ("Same key, different label", "编号相同，动作标签不同", "INVESTIGATE"),
    "backlog": ("One event remains local", "一条消息仍只在本地", "PENDING"),
    "orphan": ("A legacy sender leaves a lease behind", "旧程序留下无对应消息的领取记录", "INVESTIGATE"),
    "empty": ("There was no traffic", "没有可供核对的消息", "EMPTY"),
}


def simulate(folder, case):
    a, b = folder / "sender.db", folder / "inbox.db"
    with closing(LeasedOutbox(a)) as box, closing(Inbox(b)) as inbox:
        if case != "empty":
            for i in range(1, 4):
                event = box.enqueue("walk", T - 4 + i)
                if case == "backlog" and i == 2:
                    continue
                if case in ("orphan", "lost") and i == 2:
                    ticket = box.claim("west", T, 5)
                    if ticket.message != event:
                        raise RuntimeError("Wrong event claimed")
                record = replace(event, label="review") if i == 2 and case == "conflict" else event
                if inbox.accept(record, T) != 201:
                    raise RuntimeError("Expected an initial write")
                if i == 2 and case in ("conflict", "lost"):
                    continue
                # Populate historical acknowledgements with the legacy sender API.
                with closing(Outbox(a)) as old:
                    if not old.ack(event, 201):
                        raise RuntimeError("Could not construct fixture")
                if case == "substitution" and i == 2:
                    # Fault injection in a disposable database after a successful ACK.
                    with inbox.db:
                        inbox.db.execute("UPDATE received SET session='other' WHERE seq=2")
    result = report(a, b, T)
    if result["decision"] != CASES[case][2]:
        raise RuntimeError("Unexpected handoff decision")
    return result


def exercise():
    cases = {}
    for case in CASES:
        with TemporaryDirectory() as tmp:
            cases[case] = simulate(Path(tmp), case)
    return dict(schema=1, synthetic=True, cases=cases)


def page(data):
    def row(key):
        result = data["cases"][key]
        ledger = result["ledger"]
        heading, zh, _ = CASES[key]
        state = result["decision"]
        status = ("Hold · 暂停操作，先排查" if state == "INVESTIGATE" else
                  "Queue · " + result["shift"]["snapshot"]["action"] + " / Ledger · " + ledger["verdict"])
        metrics = "".join(f"<div><strong>{ledger[field]}</strong>{label}</div>" for field, label in (
            ("issued", "Issued · 已分配"), ("stored", "Stored · 已入库"),
            ("missing", "Missing · 缺失"), ("unexpected", "Extra · 额外")))
        return f"""<details{' open' if key == 'substitution' else ''}>
        <summary><span class="{state}">{state}</span>{heading}<small lang="zh-CN">{zh}</small></summary>
        <div class="counts">{metrics}</div>
        <p>{status}</p>
        <pre>{escape(markdown(result))}</pre></details>"""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>Motion Relay · Delivery review</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f2f5ef;color:#103033;font:16px/1.5 system-ui,sans-serif}}
main,header div{{width:min(920px,92%);margin:auto}}header{{background:#103033;color:#c4fac0;font-weight:700;padding:18px 0}}
main{{padding:30px 0}}h1{{font-size:clamp(2.1rem,5vw,3.4rem);letter-spacing:-.05em;line-height:1.08;margin:0}}
h2{{font-size:1.3rem}}p{{max-width:76ch}}section,details{{padding:20px;border:1px solid #d3dfd7;background:white;border-radius:14px;margin:12px 0}}
section{{background:#103033;color:white}}section p{{margin:9px 0}}section b{{color:#c4fac0}}
summary{{cursor:pointer;font-weight:650}}small{{display:block;margin-left:18px;color:#496265;font-weight:450}}
summary span{{float:right;font:700 .8rem/1.6 monospace;padding:4px 9px;border-radius:6px;background:#e2ecea}}
.INVESTIGATE{{background:#ffd9c7}}.MATCHED{{background:#ceefce}}.PENDING{{background:#fff0bc}}
.counts{{display:grid;grid-template-columns:repeat(4,1fr);gap:9px;margin-top:16px}}
.counts div{{background:#edf5ee;padding:10px;border-radius:7px;font-size:.87rem}}strong{{display:block;font-size:1.45rem}}
pre{{background:#f3f5f6;border-radius:9px;padding:14px;white-space:pre-wrap;overflow-wrap:anywhere;font-size:.85rem}}
footer{{margin-top:20px;font-size:.91rem;color:#496265}}a{{color:#116452}}
@media(max-width:650px){{.counts{{grid-template-columns:1fr 1fr}}summary span{{float:none;display:inline-block;margin:0 6px 5px 0}}details{{padding:14px}}}}
</style></head><body><header><div>Motion Relay &nbsp; / &nbsp; Delivery review · 消息核对</div></header>
<main><h1>Three sent. Three stored.<br>Did all three arrive?</h1>
<p>Both opening cases have empty sender queues. In one export, event 2 belongs to a different session. Open each case to inspect the evidence.</p>
<section><p><b>Expected</b> &nbsp; A1 · A2 · A3</p><p><b>Observed</b> &nbsp; A1 · B2 · A3</p>
<p lang="zh-CN">两边都是三条，待发数也都是零。但 A 会话的第 2 条在接收端导出记录中缺失，B 会话恰好多出一条。先核对导出范围，不能据此认定网络丢包。</p></section>
{row("clean")}{row("substitution")}
<h2>Five more decisions · 另外五种交接场景</h2>
{''.join(row(k) for k in list(CASES)[2:])}
<footer>AI-assisted offline study · Synthetic messages, real SQLite files, simulated acknowledgements. For cleared events we can compare keys only.
<p lang="zh-CN">点击每项可查看交接单。已确认的消息从发件队列移除后，只能核对编号，不能证明内容一致或下游处理成功。</p>
<p class="links"><a href="live.html">Live review</a> · <a href="triage.html">AI handoff evaluation</a> · <a href="RECONCILE.md">Reproduce / 中文上手</a> · <a href="receipts.json">Evidence</a> · <a href="handoff.html">Shift handoff</a></p></footer></main></body></html>
""".encode()


def outputs():
    data = exercise()
    return {"receipts.json": (json.dumps(data, indent=2) + "\n").encode(), "receipts.html": page(data)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for filename, content in outputs().items():
        if args.check:
            if (HERE / filename).read_bytes() != content:
                raise SystemExit("Mismatch in " + filename)
        else:
            (HERE / filename).write_bytes(content)
    print("PASS | seven paired sender and receiver ledgers")
