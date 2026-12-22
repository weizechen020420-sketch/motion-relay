"""Offline HTML replay of the synthetic end-of-session experiment."""
CSS = """
*{box-sizing:border-box}body{margin:0;color:#112e39;background:#f4f6fa;font:16px/1.6 system-ui,sans-serif}
main{max-width:900px;margin:auto;padding:26px 4%}header{display:flex;justify-content:space-between;
gap:10px;flex-wrap:wrap;border-bottom:1px solid #b7c7d1;padding-bottom:15px}
header,code,small{font:600 13px/1.6 ui-monospace,monospace}h1{font-size:clamp(28px,5vw,50px);
line-height:1.15;margin:30px 0 10px;letter-spacing:-.035em}h2{font-size:21px;margin:22px 0 8px}
p{margin:4px 0 10px}.pair{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:20px 0}
article,section{border:1px solid #cbd8dc;border-radius:14px;background:white;padding:20px}
article b{font-size:23px;display:block;margin:10px 0}article span{display:inline-block;padding:6px 13px;
border-radius:7px;background:#daefe9;color:#045a4d;margin:6px 4px 6px 0;font-weight:700}
article .absent{background:#fff1df;border:1px dashed #c06317;color:#8d4200}
article:last-child b{color:#954307}article:first-child b{color:#075b4b}
fieldset{border:0;margin:0;padding:0;min-inline-size:0}legend{font-weight:700;margin-bottom:10px}
input{position:absolute;opacity:0;width:1px;height:1px}
label{display:inline-block;cursor:pointer;font-weight:600;font-size:14px;
padding:8px 10px;margin:0 5px 8px 0;border:1px solid #aec4d2;border-radius:10px}
input:focus-visible+label{outline:3px solid #0780df;outline-offset:2px}
input:checked+label{background:#112e39;color:white}
section{display:none}#s0:checked~.s0,#s1:checked~.s1,#s2:checked~.s2{display:block}
.metrics{display:flex;flex-wrap:wrap;gap:15px;margin-bottom:12px}
.metrics div{flex:1;min-width:100px}.metrics b{font-size:25px;display:block}
footer{margin:24px 0;font-size:14px;color:#425963}p[lang=en]{color:#405665}
@media(max-width:580px){.pair{grid-template-columns:1fr}article,section{padding:14px}label{font-size:13px}}
@media print{section{display:block}label{display:none}}
"""
STEPS = (
    ("末条未到", "第 3 条仍在发送端，接收端没有后续编号可以对照。结束记录说明应有 3 条。",
     "The sender sealed at #3. The receiver has only #1 and #2."),
    ("已收到，回执丢失", "第 3 条已经入库，但发送端没收到确认。此时两边各有一份。",
     "The receiver committed #3. The sender still has one pending copy."),
    ("重启后重发", "接收端认出原编号并返回 200。发送端清空待发记录，时间线没有重复新增。",
     "After reopening both databases, a retry returns HTTP 200. No duplicate appears.")
)


def card(name, state):
    total = state["expected"]
    count = state["covered"]
    cells = ''.join(f'<span>#{n}</span>' for n in range(1, count+1))
    missing = state["first_missing"]
    if missing:
        cells += f'<span class="absent">#{missing} 缺失</span>'
    title = f"还缺第 {missing} 条" if missing else "编号已收齐"
    return f"""<article><small>{name} · {state['receiver']}</small><br>{cells}
<b>{title}</b>实收 {count} / 应收 {total}　<code>{state['status']}</code></article>"""


def render(data):
    tabs, panels = [], []
    for i, frame in enumerate(data["long"]):
        title, zh, en = STEPS[i]
        checked = " checked" if i == 0 else ""
        tabs.append(f'<input id="s{i}" type="radio" name="stage"{checked}>'
                    f'<label for="s{i}">{i+1} · {title}</label>')
        panels.append(f"""<section class="s{i}"><div class="metrics">
<div>已收到<b>{frame['covered']} / {frame['expected']}</b></div>
<div>发送端待确认<b>{frame['pending']}</b></div>
<div>时间线本次新增<b>+{len(frame['added'])}</b></div></div>
<p>{zh}</p><p lang="en">{en}</p></section>""")
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Motion Relay · 最后一条去哪了？ / Final event</title><style>{CSS}</style></head>
<body><main><header><span>MOTION RELAY / SESSION CLOSE</span><span>本地回放 · SQLite + HTTP</span></header>
<h1>两台手环都传来两条，<br>怎么知道哪台少传了？</h1>
<p>两组模拟记录里，接收端都显示空闲。让手环在记录结束时保存最后一个编号，就能发现差别。</p>
<p lang="en">Both inboxes look idle. Only the sender knows how many events to expect.</p>
<div class="pair">{card("A", data['short'][0])}{card("B", data['long'][0])}</div>
<fieldset><legend>B 组 · 切换时间点，追踪第 3 条 / Follow event #3</legend>
{''.join(tabs)}{''.join(panels)}</fieldset>
<h2>收齐和收到回执，为什么要分开看？</h2>
<p>点第 2 步。接收端已收齐 3 条，发送端还在等最后一次确认。此时再次上传相同编号即可核对，无需生成第 4 条。</p>
<footer>AI 辅助开发 · 模拟动作与时间，真实本机 HTTP 和 SQLite。需要可信的结束记录，缺少它就无法判断末条是否缺失。只核对编号，不验证动作识别是否正确。
<p lang="en">AI-assisted lab with synthetic events. A trusted final marker is required. Key coverage cannot establish payload accuracy or clinical validity.</p></footer></main></body></html>
"""
