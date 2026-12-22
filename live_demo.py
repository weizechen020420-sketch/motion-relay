"""Reproduce a reservation race with a real second process on local SQLite."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import multiprocessing
from tempfile import TemporaryDirectory
from unittest.mock import patch

import receipt_check
from leased_outbox import LeasedOutbox
from receipt_demo import simulate, T

HERE = Path(__file__).resolve().parent


def write(sender, event):
    with closing(LeasedOutbox(sender)) as box:
        if event == "claim":
            if box.claim("east", T, 30) is None:
                raise RuntimeError("Expected one ready message")
        elif event == "enqueue":
            box.enqueue("walk", T)


def run_case(mode):
    from live_review import review, UnstableReview
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        simulate(folder, "backlog")
        a, b = folder/"sender.db", folder/"inbox.db"
        original = receipt_check.handoff
        reads = []
        writes = []

        def interleave(path, now):
            shift = original(path, now)
            state = shift["snapshot"]
            reads.append([state["pending"], state["action"]])
            if mode == "busy" or (mode != "quiet" and len(reads) == 1):
                event = "enqueue" if mode == "busy" else "claim"
                # A deterministic barrier, not a sleep or a simulated database.
                worker = multiprocessing.get_context("spawn").Process(
                    target=write, args=(a, event))
                worker.start()
                worker.join(timeout=10)
                if worker.is_alive():
                    worker.kill()
                    worker.join()
                if worker.exitcode != 0:
                    raise RuntimeError("Writer failed")
                writes.append(event)
            return shift

        with patch.object(receipt_check, "handoff", interleave):
            try:
                if mode == "unguarded":
                    result = receipt_check.report(a, b, T)
                else:
                    result = review(a, b, T)["report"]
                shown = result["shift"]["snapshot"]["action"]
            except UnstableReview:
                shown = "HOLD"
        current = original(a, T)["snapshot"]
        return dict(reads=reads, commits=writes, shown=shown,
                    final_pending=current["pending"], final_active=current["active"])


def exercise():
    cases = {mode: run_case(mode) for mode in ("quiet", "unguarded", "guarded", "busy")}
    expected = [("SEND", 1, 1, 0), ("SEND", 1, 1, 1), ("WAIT", 2, 1, 1), ("HOLD", 3, 4, 0)]
    for item, goal in zip(cases.values(), expected):
        if (item["shown"], len(item["reads"]), item["final_pending"], item["final_active"]) != goal:
            raise RuntimeError("Unexpected interleaving result")
    return cases


def page(cases):
    labels = {
        "unguarded": ("Frozen reader on a moving queue", "直接拿静态工具查运行中的队列", "The worker already owns it. The old suggestion is stale.", "任务已被领走，建议却没变。"),
        "guarded": ("Check both ledgers", "检查两端是否有新提交", "Discard the first result. Read the active reservation on the next pass.", "丢弃第一次结果，第二次读到任务已被领取。"),
        "quiet": ("Quiet queue", "无人抢先领取", "One pass is enough. A sender must still claim the event.", "一次通过。发送程序仍须先领取任务。"),
        "busy": ("Writes on every pass", "每次核对都有新写入", "Three reads were discarded. No recommendation was released.", "三次读数全部作废，暂停交接，改用协调好的快照。"),
    }
    decisions = {"SEND": "建议领取并发送", "WAIT": "等待当前处理人", "HOLD": "暂停交接"}
    commits = {"claim": "Worker claims · 另一进程领取", "enqueue": "New arrival · 新增一条"}
    def card(key):
        row = cases[key]
        en, zh, why, explanation = labels[key]
        action = row["shown"]
        steps = []
        for n, (count, advice) in enumerate(row["reads"]):
            event = commits[row["commits"][n]] if n < len(row["commits"]) else "No write · 无新提交"
            steps.append(f"<li>Read {n+1} · 待发 {count} · {advice}<br>{event}</li>")
        return f"""<article class="{key}"><h2>{en}<small>{zh}</small></h2>
        <strong>{action} · {decisions[action]}</strong>
        <p>{explanation}<small>{why}</small></p>
        <details><summary>Read log · 展开读数</summary><ol>{''.join(steps)}</ol>
        <p>Final · 待发 {row['final_pending']} / 已领取 {row['final_active']}</p></details></article>"""
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>Motion Relay · 并发交接 / Live review</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#edf2f3;color:#163344;font:16px/1.55 system-ui,sans-serif}}
main,header div{{max-width:940px;width:92%;margin:auto}}header{{background:#123146;color:#9fead9;padding:18px 0;font-weight:700}}
h1{{font-size:clamp(1.9rem,4vw,3rem);line-height:1.2;margin:32px 0 12px}}h2{{font-size:1.15rem;margin:0 0 18px}}
small{{display:block;color:#496271;font-size:.93rem;font-weight:400;margin-top:4px}}
section{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(350px,100%),1fr));gap:16px;margin:24px 0}}
article{{padding:20px;background:white;border-radius:14px;border-top:5px solid #668498}}
strong{{background:#e6edf1;border-radius:6px;padding:5px 10px;display:inline-block}}
.unguarded{{border-color:#bf522c}}.unguarded strong{{background:#ffe8de;color:#872e0c}}
.guarded{{border-color:#00806c}}.guarded strong{{background:#d5f7ed;color:#005a4a}}
details{{border-top:1px solid #dae4e7;padding-top:12px}}summary{{cursor:pointer;font-weight:600}}
li{{margin:8px 0}}footer{{padding:0 0 24px}}code{{font-size:1rem}}
</style><body><header><div>Motion Relay &nbsp; / &nbsp; SQLite · Live shift review</div></header>
<main><h1>待发始终只有一条，谁在处理？</h1>
<p>程序刚看完队列，另一个进程就领走了任务。下面两次实验从相同状态开始，分别展示直接使用旧读数和检查数据库变化的结果。
<small>One pending event, two possible owners. Both runs start from the same synthetic state. A second process commits a reservation between reads.</small></p>
<section>{''.join(card(key) for key in labels)}</section>
<footer>AI 辅助开发 · 本机 SQLite 双进程实测 · 合成消息与固定时钟。这里只展示建议，没有发送网络请求。最后一次检查后数据仍可能变化。
<small>AI-assisted. Local processes, synthetic events and a fixed clock. No network dispatch or distributed snapshot guarantee. Run <code>python3 -B live_demo.py --check</code> to reproduce.</small></footer>
</main></body></html>
""".encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    cases = exercise()
    for mode, item in cases.items():
        print(mode, item)
    payload = (json.dumps(cases, indent=2) + "\n").encode()
    for name, data in (("live_results.json", payload), ("live.html", page(cases))):
        path = HERE/name
        if args.check:
            if path.read_bytes() != data:
                raise SystemExit("Recorded evidence differs in " + name)
        else:
            path.write_bytes(data)


if __name__ == "__main__":
    main()
