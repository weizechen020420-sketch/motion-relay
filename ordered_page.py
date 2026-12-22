"""Render an offline, script-free replay of the measured SQLite snapshots."""
from html import escape

STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f2f4ef;color:#182f34;font:16px/1.6 system-ui,sans-serif}
main{max-width:940px;margin:auto;padding:28px 5%}header,footer{border-top:1px solid #b2c4c0;padding-top:15px}
header{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap}
header,b,small{font:600 12px/1.6 ui-monospace,monospace;letter-spacing:.06em}
h1{font-size:clamp(26px,5vw,54px);line-height:1.16;letter-spacing:-.03em;margin:32px 0 12px}
p{margin:6px 0 14px}fieldset{border:0;margin:20px 0;padding:0;min-inline-size:0}
legend{font-weight:700;margin-bottom:12px}label{cursor:pointer;display:inline-block;margin:0 8px 10px 0;
border:1px solid #8da39f;border-radius:8px;padding:10px 15px;font-weight:600}
input{position:absolute;opacity:0;width:1px;height:1px}
input:focus-visible+label,summary:focus-visible{outline:3px solid #2764ff;outline-offset:3px}
input:checked+label{color:white;background:#183c41;border-color:#183c41}
section{display:none;background:#fff;border:1px solid #d7dfdd;border-radius:14px;padding:clamp(14px,3vw,26px)}
#refused:checked~.refused,#lost:checked~.lost{display:block}
h2{font-size:22px;margin:0}.pair{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:18px 0}
article{padding:16px;background:#f9eee4;color:#783a18;border-radius:10px}
article:last-child{background:#e1f4ed;color:#075a4b}strong{display:block;font-size:clamp(18px,3.3vw,29px)}
table{width:100%;text-align:left;border-collapse:collapse;font-size:14px;font-variant-numeric:tabular-nums}
td,th{padding:9px 3px;border-bottom:1px solid #d8e1de}
td:first-child{font-family:monospace}th{font-size:13px}tr.wait{background:#fff4da}tr.add{background:#eaf7f1}
details{margin-top:14px}summary{cursor:pointer;font-weight:650}footer{font-size:14px;color:#40595a}
@media(max-width:560px){.pair{grid-template-columns:1fr}label{font-size:14px;padding:8px}
table{font-size:12px}th{font-size:11px}article{padding:10px}main{padding:20px 12px}}
@media print{section{display:block;break-inside:avoid}label,legend{display:none}}
"""


def ids(numbers):
    return " → ".join("#"+str(x) for x in numbers) or "—"


def panel(case, data):
    events, frames = data["events"], data["trace"]
    labels = {"standup_chair": "起身", "walk": "走路"}
    names = {e["seq"]: labels[e["label"]] for e in events}

    def sequence(key):
        return " → ".join(names[x] for x in frames[-1][key])

    delay = events[1]["held_seconds"]
    if case == "refused":
        title = f"等了 {delay} 秒，动作顺序恢复了"
        reason = "第 11 秒只收到走路。第 15 秒起身记录补到，两条才一起显示。"
        note = f"Walk arrived first. Waiting {delay} simulated seconds preserved the device sequence."
    else:
        title = "重发一次，时间线仍只有两条"
        reason = "起身已经存好，只是回执丢了。第 15 秒重发时，接收端认出原编号，没有再显示一次。"
        note = "The first insert survived a lost reply. Three requests produced two timeline entries."
    rows = ""
    for f in frames:
        style = "wait" if f["held"] else ("add" if f["added"] else "")
        rows += (f'<tr class="{style}"><td>{f["second"]} s</td><td>{ids(f["arrival"])}</td>'
                 f'<td>{f["held"]}</td><td>{ids(f["added"])}</td><td>{ids(f["visible"])}</td></tr>')
    detail = "".join(f'<tr><td>#{e["seq"]}</td><td>{escape(e["label"])}</td>'
                     f'<td>{e["captured"]}</td><td>{e["received"]}</td><td>{e["visible"]}</td></tr>'
                     for e in events)
    codes = " / ".join(str(x) for x in frames[-1]["http"])
    return f"""<section class="{case}" aria-labelledby="{case}-title">
<h2 id="{case}-title">{title}</h2><p>{reason}</p>
<div class="pair"><article><b>按到达时间 · ARRIVAL</b><strong>{sequence("arrival")}</strong>
{ids(frames[-1]["arrival"])}</article><article><b>按设备编号 · TIMELINE</b>
<strong>{sequence("visible")}</strong>{ids(frames[-1]["visible"])}</article></div>
<p lang="en">{note}</p>
<table aria-label="按时刻复盘"><thead><tr><th>模拟时间</th><th>收到顺序</th><th>暂存数</th><th>本次新增</th><th>已显示</th></tr></thead>
<tbody>{rows}</tbody></table>
<p><small>— 表示空。第 16 秒重启，时间线没有重复新增。</small></p>
<details><summary>查看原始时间和接收端记录</summary>
<table aria-label="原始事件时间，单位秒"><thead><tr><th>编号</th><th>设备动作</th><th>发生</th><th>收到</th><th>显示</th></tr></thead>
<tbody>{detail}</tbody></table><p>单位为模拟秒。接收端记录的 HTTP 状态为 {codes}。201 表示首次保存，200 表示已有同一条记录。回执丢失时，发送端看不到该次状态。</p></details>
</section>"""


def render(data):
    return f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Motion Relay · 断线后的动作顺序 / Ordered delivery</title><style>{STYLE}</style>
<main><header><span>MOTION RELAY / 运动数据</span><span>SQLITE · HTTP · LOCAL REPLAY</span></header>
<h1>明明先起身，怎么先走了？</h1>
<p>手环依次记录了 <b>#1 起身</b> 和 <b>#2 走路</b>。第一条上传中断后，备用程序先发了第二条。切换故障，看看哪些动作能立即显示。</p>
<p lang="en">The wrist device recorded standing up before walking. What should the app show when the first sender exits without a reply?</p>
<fieldset><legend>选择故障 · Compare failures</legend>
<input id="refused" type="radio" name="case" checked><label for="refused">连接被拒 · Refused</label>
<input id="lost" type="radio" name="case"><label for="lost">回执丢失 · Lost reply</label>
{panel("refused",data["refused"])}
{panel("lost",data["lost"])}
</fieldset><footer><p>同一设备、同一次记录从 1 开始排。缺号一直不补，这条时间线就会一直等，其他设备仍可处理。这里的“显示”指写入可供读取的时间线。</p>
<p lang="en">AI-assisted lab · Synthetic actions and clock · Real local HTTP, process exits and SQLite commits. This page replays saved results. A permanent gap stalls that stream. No clinical use or external delivery guarantee.</p>
<p>AI 辅助开发。动作和时间均为模拟，页面展示实验记录，未连接真实手环。</p></footer></main></html>
"""
