"""Generate an offline shift replay from real receiver snapshots."""
from html import escape

CSS = """
*{box-sizing:border-box}body{margin:0;background:#f5f4ee;color:#192e39;font:16px/1.55 system-ui,sans-serif}
main{width:min(920px,94%);margin:auto;padding:26px 0}
header,.strip,summary,.clocks{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
header{justify-content:space-between;border-bottom:1px solid #acbabd;padding-bottom:14px}
code,small,header{font:600 13px/1.6 ui-monospace,monospace}
h1{font-size:clamp(28px,5vw,48px);line-height:1.16;letter-spacing:-.035em;margin:32px 0 12px}
h2{font-size:20px;margin:24px 0 8px}p{margin:6px 0 12px}
.strip{background:#132f3c;color:white;padding:20px;border-radius:12px;margin:18px 0}
.strip div{flex:1;min-width:140px}.strip b{display:block;font-size:26px;color:#b1efcd}
.strip .missing{color:#ffd08e}
details{background:white;border:1px solid #c8d0d2;border-radius:10px;margin:7px 0}
summary{cursor:pointer;padding:13px 16px;list-style:none}
summary:focus-visible{outline:3px solid #126dd5}summary::-webkit-details-marker{display:none}
summary:after{content:'+';margin-left:auto;font-size:20px}details[open] summary:after{content:'−'}
summary code{width:52px}summary strong{font-size:16px}
em{font:700 13px/1.7 monospace;background:#e3edfa;color:#224882;border-radius:5px;width:64px;text-align:center}
.ALERT{color:#913900;background:#ffead2}.READY,.IDLE{background:#d9f6e9;color:#065e48}
details[open]{border-color:#597a84}article{padding:0 16px 16px}
.clocks{border-top:1px solid #dce1e1;padding-top:12px}
.clocks div{flex:1;min-width:145px}.clocks small{display:block;color:#52616b}
aside{border-left:4px solid #ab5815;background:#ffefd8;padding:10px 16px;margin:20px 0}
footer{color:#4c606b;font-size:14px;border-top:1px solid #acbabd;padding:15px 0}
@media(max-width:560px){summary{gap:6px;padding:12px 9px}summary strong{font-size:14px}
summary code{width:43px}.strip div{min-width:100px}.strip b{font-size:21px}.clocks div{min-width:125px}}
"""
NOTES = {
    0: ("第 3 条先到", "事件 #1 还没到。接收端开始计时。", "Only #3 has arrived. Start measuring its wait."),
    4: ("第 2 条补到", "现在最小编号是 2，但最早等候的是第 3 条。按第 2 条的时间重算会漏报。",
        "The lowest available number changed. The oldest waiting receipt did not."),
    5: ("第 1 条仍缺失", "重复收到第 3 条，计时没有重置。请核对发送端是否仍保留 #1，先不要跳过或补造记录。",
        "Retry #3 leaves the original arrival intact. Check the sender for #1 before any replay."),
    60: ("尝试处理，仍被挡住", "处理程序尝试写入，新增 0 条。等待超时只能提醒值班人核对。",
         "The consumer tried to advance. It cannot skip the gap, even after a minute."),
    61: ("第 1 条补到", "现在可以按顺序处理，时间线还没有更新。", "The gap has closed. The consumer still needs to run."),
    62: ("按顺序显示 3 条", "已显示 #1、#2、#3。重复处理新增 0 条。", "The consumer committed all three in sequence. Repeating the read added nothing.")
}


def frame(f):
    t, s = f["second"], f["state"]
    title, zh, en = NOTES[t]
    zone_html = "".join(
        f'<div><small>{escape(name)}</small><code>{escape(value[11:])}</code></div>'
        for name, value in f["observed"].items())
    status = escape(s["status"])
    timer = "—" if s["age"] is None else str(s["age"])+" s"
    lowest = "—" if s["first_available"] is None else "#"+str(s["first_available"])
    opened = " open" if t == 5 else ""
    return f"""<details{opened}><summary><code>+{t}s</code><em class="{status}">{status}</em>
<strong>{title}</strong></summary><article><p>{zh}</p><p lang="en">{en}</p>
<p>已显示至 {s['tail']}　·　下一个编号 #{s['next_seq']}　·　待处理最小编号 {lowest}　·　缺号等待 {timer}</p>
<div class="clocks">{zone_html}</div></article></details>"""


def render(data):
    frames = data["trace"]
    alert = next(f for f in frames if f["state"]["status"] == "ALERT")
    s = alert["state"]
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Motion Relay · 缺号交接 / Missing event</title><style>{CSS}</style></head>
<body><main><header><span>MOTION RELAY / RECEIVER</span><span>2026-11-01 · 模拟回放</span></header>
<h1>收到了两条，为什么一条都没显示？</h1>
<p>手环先传来第 3 条，再传来第 2 条。第 1 条没到，系统得等多久才提醒值班人员？</p>
<p lang="en">Two events arrived, yet the timeline is empty. See why the second arrival must not reset the clock.</p>
<div class="strip"><div>缺少的编号<b>#{s['next_seq']}</b></div><div>最早收到<b>#3</b></div>
<div>首次告警<b class="missing">+{alert['second']} s</b></div><div>恢复后显示<b>{' → '.join(map(str,frames[-1]['released']))}</b></div></div>
<h2>逐步查看 · Inspect a checkpoint</h2>
<p>点开任意时刻，对照四地时间。这里设定等待 {alert['threshold']} 秒提醒，计时从后续消息首次到达开始。</p>
{''.join(frame(f) for f in frames)}
<aside><b>为什么纽约的时间倒退了？</b><p>对比 +4 秒和 +5 秒。纽约夏令时结束，时钟从 01:59:59 回拨到 01:00:00，实际只过了 1 秒。系统用统一时间计算，不用当地钟面相减。</p>
<span lang="en">Compare +4 s with +5 s. New York repeats 01:00. UTC advances by one second.</span></aside>
<footer>AI 辅助开发 · 本机 HTTP 与 SQLite 实验 · 模拟动作和时间。只读报告不会发送通知或跳号。若最后一条丢失且没有后续消息，接收端无法单独发现。
<p lang="en">AI-assisted replay with synthetic events. No external alerts. A missing final event needs independent sender evidence.</p></footer>
</main></body></html>
"""
