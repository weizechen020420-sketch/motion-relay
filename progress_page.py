"""Offline bilingual comparison of three thresholds on the same measured snapshots."""

ACTIONS = {
    "commit": ("#1 committed, reply lost", "第 1 条已保存，回执丢失"),
    "quiet": ("No new event", "没有新数据"),
    "retry": ("#1 retry · HTTP 200", "重发第 1 条，收到成功回执"),
    "third": ("#3 arrives before #2", "第 3 条先到，仍缺第 2 条"),
    "gap": ("Waiting for #2", "等待第 2 条补传"),
    "second": ("#2 fills the gap", "第 2 条补到，录制收齐"),
    "closed": ("No further upload needed", "收齐后无需继续上传"),
}
STATES = {"ACTIVE": "未超时", "STALLED": "进度停滞", "COMPLETE": "已收齐"}


def page(trace, limits):
    controls, panels, rules = [], [], []
    for i, limit in enumerate(limits):
        controls.append(f'<input type="radio" name="limit" id="t{i}"{" checked" if limit == 10 else ""}>'
                        f'<label for="t{i}">{limit} s</label>')
        rules.append(f"#t{i}:checked~#p{i}{{display:block}}")
        rows, alarms = [], []
        for frame in trace["frames"]:
            item = frame["checks"][i]
            row, = item["sessions"]
            state = row["status"]
            en, zh = ACTIONS[frame["action"]]
            sec = frame["seconds"]
            if item["alerts"]:
                alarms.append(f"+{sec}s")
            rows.append(f"""<article class="{state}">
<b>+{sec}s</b><div><strong>{en}</strong><small>{zh}</small></div>
<div>{row['count']} / {row['expected']}<small>Stored · 收到</small></div>
<div>{row['idle']} s<small>Idle · 未新增</small></div>
<div><strong>{state}</strong><small>{STATES[state]}</small></div></article>""")
        panels.append(f"""<section id="p{i}"><h2>{len(alarms)} / {len(rows)} 个检查点告警</h2>
<p>Alert checkpoints　{' · '.join(alarms) or 'None · 无'}</p>{"".join(rows)}</section>""")
    return """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Motion Relay · Upload progress</title>
<style>
*{box-sizing:border-box}body{margin:auto;max-width:980px;background:#f3f6f8;padding:3vw;
color:#183047;font:16px/1.5 system-ui,sans-serif;font-variant-numeric:tabular-nums}
header{background:#112f46;color:white;border-radius:16px;padding:clamp(16px,4vw,36px)}
header b{letter-spacing:.12em;color:#8ce3ce;font-size:13px}h1{line-height:1.25;font-size:clamp(25px,4vw,38px)}
header p{margin-bottom:0}h2{margin:22px 0 0;font-size:21px}section p{margin:4px 0 16px}section{display:none}
input{opacity:0;position:absolute;width:1px;height:1px}label{display:inline-block;cursor:pointer;
margin-right:8px;padding:8px 19px;border:1px solid #587185;border-radius:22px;font-weight:bold}
input:checked+label{background:#143b52;color:white}input:focus-visible+label{outline:3px solid #c67718}
article{background:white;border-left:5px solid var(--ink);padding:16px;display:grid;
grid-template-columns:65px 2fr 1fr 1fr 1fr;gap:10px;align-items:center;margin:8px 0;border-radius:10px}
small{display:block;color:#486076}.ACTIVE{--ink:#265888}.STALLED{--ink:#a12618;background:#fff0e9}
.COMPLETE{--ink:#006757}article div:last-child strong{color:var(--ink);font-size:14px}
footer{color:#405667;font-size:14px;margin:22px 0}
@media(max-width:760px){article{grid-template-columns:1fr 1fr 1.2fr;padding:12px;gap:6px;font-size:14px}
article div:first-of-type{grid-column:2/4}article div:last-child strong{font-size:12px}}
@media print{section{display:block!important;break-before:page}label,input{display:none}}
""" + "".join(rules) + """</style><header><b>MOTION RELAY / UPLOAD PROGRESS</b>
<h1>请求成功了，为什么还在告警？</h1>
At +10s the server accepts a retry. The number of stored events stays at one.
<p>第 10 秒收到成功回执，但数据库中仍然只有第 1 条。切换超时秒数，看同一批请求在不同设置下何时触发告警。</p>
</header><main><p>Timeout · 多久没收到新数据才告警</p>""" + "".join(controls+panels) + """
</main><footer>Counts refer to sampled checkpoints, not separate incidents. 同一次停滞可能在多个检查点出现。
这项检查只能发现没有新记录，无法确定设备是否断网。<br>
AI-assisted · Synthetic motion &amp; clock · Local HTTP + SQLite · 本地回放，无外部通知。</footer></html>
"""
