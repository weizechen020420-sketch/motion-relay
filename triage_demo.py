"""Score an archived blind response alongside deterministic policies."""
import argparse
from html import escape
import json
from pathlib import Path

from triage_cases import packet
from triage_eval import grade, load_batch

ROOT = Path(__file__).resolve().parent
PROMPT = """You are a shift lead reviewing paired sender and receiver SQLite exports. Use only the table below. Do not use tools, read files, or write files. Return only a JSON array, one object per row, exactly {"id":"Txx","action":"...","evidence":["..."]}. Choose one immediate action for each row. MATCH means all issued keys accounted for with no outstanding work, EMPTY means no traffic, WAIT respects active reservations, SEND allows new work, RECLAIM takes expired work, INVESTIGATE holds work for a discrepancy. Evidence must be a nonempty set of decisive reason codes from matched, active, ready, expired, orphan, conflict, missing, unexpected, empty. Include all discrepancies that justify a hold. Otherwise give only the primary reason for your chosen action. An orphan is a reservation with no matching pending event. A conflict is a mismatched payload. An awaiting_ack row exists at both ends and still needs confirmation. Every row is an independent synthetic case. The ID format is T followed by two digits."""
NAMES = {"queue": "Queue + issued", "totals": "Queue + totals", "full": "Full rules", "agent": "AI · one run"}


def prompt(rows):
    return PROMPT + "\n" + " ".join(rows[0]) + "\n" + "\n".join(
        " ".join(map(str, row.values())) for row in rows)


def policy(row, mode):
    def pick(action, *why):
        return dict(id=row["id"], action=action, evidence=list(why))
    signs = [key for key in ("orphan", "missing", "unexpected", "conflict")
             if (mode == "full" or key == "orphan") and row[key]]
    if mode == "totals":
        # A pending event may or may not already be at the receiver.
        pending = row["active"] + row["expired"] + row["ready"]
        if row["stored"] < row["issued"] - pending:
            signs.append("missing")
        elif row["stored"] > row["issued"]:
            signs.append("unexpected")
    if signs:
        return pick("INVESTIGATE", *signs)
    for field, action in (("expired", "RECLAIM"), ("ready", "SEND"), ("active", "WAIT")):
        if row[field]:
            return pick(action, field)
    if not row["issued"]:
        return pick("EMPTY", "empty")
    return pick("MATCH", "matched")


def compare(rows):
    gold = load_batch(ROOT / "triage_gold.json")
    answers = {name: [policy(row, name) for row in rows] for name in ("queue", "totals", "full")}
    answers["agent"] = load_batch(ROOT / "triage_run.json")
    scores = {key: grade(gold, items) for key, items in answers.items()}
    return dict(schema=1, synthetic=True, scores=scores, answers=answers)


def page(rows, data):
    stats = []
    for name, label in NAMES.items():
        s = data["scores"][name]
        stats.append(f"""<tr><th>{label}</th><td>{s['exact']} / {s['total']}</td>
        <td>{s['false_match']}</td><td>{s['unsafe_dispatch']}</td></tr>""")
    choices = {k: {a["id"]: a for a in items} for k, items in data["answers"].items()}
    gold = {a["id"]: a for a in load_batch(ROOT / "triage_gold.json")}
    panels = []
    for row in sorted(rows, key=lambda r: r["id"] not in ("T05","T12")):
        key = row["id"]
        target = gold[key]
        facts = " · ".join(f"{k} {v}" for k, v in row.items() if k != "id" and
                           (v or k in ("issued","stored")))
        lines = []
        for method, label in NAMES.items():
            answer = choices[method][key]
            ok = answer["action"] == target["action"] and set(answer["evidence"]) == set(target["evidence"])
            lines.append(f"""<tr><th>{label}</th><td>{answer['action']}</td>
            <td>{', '.join(answer['evidence'])}</td><td>{'✓' if ok else '×'}</td></tr>""")
        panels.append(f"""<details><summary>{escape(key)} &nbsp; {escape(facts)}</summary>
        <p>Reference · <b>{target['action']}</b> — {', '.join(target['evidence'])}</p>
        <div class="scroll"><table><thead><tr><th>Method</th><th>Action</th><th>Evidence</th><th>Exact</th></tr></thead>
        <tbody>{''.join(lines)}</tbody></table></div></details>""")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>Motion Relay · AI handoff evaluation</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f2f5ef;color:#103033;font:16px/1.55 system-ui,sans-serif}}
main,header div{{width:min(920px,93%);margin:auto}}header{{background:#103033;color:#c4fac0;padding:16px 0;font-weight:700}}
main{{padding:28px 0}}h1{{font-size:clamp(2rem,5vw,3.5rem);letter-spacing:-.05em;line-height:1.08;margin:0}}
h2{{font-size:1.25rem}}p{{max-width:80ch}}article,details{{background:white;padding:16px 20px;border:1px solid #d5dfd7;border-radius:12px;margin:10px 0}}
.scroll{{overflow-x:auto}}table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}}
th,td{{text-align:right;padding:8px;border-bottom:1px solid #d5dfd7}}th:first-child{{text-align:left}}
article tbody tr:nth-child(n+3){{background:#e1f3e4}}section{{background:#103033;color:#f5fff5;padding:15px 20px;border-radius:12px}}
section b{{color:#afeaa3}}summary{{cursor:pointer;font-weight:600;overflow-wrap:anywhere}}footer{{margin:24px 0;color:#48605e}}a{{color:#10604f}}
@media(max-width:630px){{article,details{{padding:12px}}td,th{{padding:6px 4px;font-size:.8rem}}}}
</style></head><body><header><div>Motion Relay &nbsp; / &nbsp; AI handoff evaluation</div></header>
<main><h1>Would you close this incident?</h1>
<p>14 synthetic cases · One blind AI response · Three rule-based comparisons. Both the action and its supporting evidence must match.</p>
<article><div class="scroll"><table><thead><tr><th>Method</th><th>Exact</th><th>False match</th><th>Wrong dispatch</th></tr></thead>
<tbody>{''.join(stats)}</tbody></table></div>
<p lang="zh-CN">从上到下分别为只看队列和分配数、补充收发数量、完整规则、一次 AI 盲测。后三列分别是动作和理由全对、误报已对上、错误发送或接管。</p></article>
<section><b>Try T05 and T12</b>
<p lang="zh-CN">T05 的收发总数相同，但缺一条又多一条。T12 的队列里有一条可以发送，接收端却已经有同编号、不同内容的消息。两种情况都应先排查。</p>
<p>Full rules and the AI receive richer evidence than the first two methods. This small exercise does not establish a model advantage or a production success rate.</p></section>
<h2>Inspect a decision · 展开查看动作和依据</h2>
<p>Zero counts are hidden except for issued and stored. Each row is a separate database pair.</p>
{''.join(panels)}
<footer>AI-assisted project · Recorded predictions · Read-only results. No automated delivery.
<p lang="zh-CN">只评估合成案例中的建议。完整规则也能完成判断，实际执行仍需重新检查队列。</p>
<p class="links"><a href="TRIAGE.md">Reproduce / 中文说明</a> · <a href="triage_results.json">Scores</a> · <a href="receipts.html">Delivery review</a></p>
</footer></main></body></html>
""".encode()


def outputs():
    rows = packet()
    data = compare(rows)
    return {"triage_input.json": (json.dumps(rows, indent=2)+"\n").encode(),
            "triage_prompt.md": ("~~~text\n"+prompt(rows)+"\n~~~\n").encode(),
            "triage_results.json": (json.dumps(data, indent=2)+"\n").encode(),
            "triage.html": page(rows, data)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for name, payload in outputs().items():
        if args.check:
            if (ROOT/name).read_bytes() != payload:
                raise SystemExit("Evidence changed: " + name)
        else:
            (ROOT/name).write_bytes(payload)
    print("PASS | rebuilt 14 SQLite cases and scored the archived predictions")
