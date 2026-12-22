"""A self-contained handoff built from a measured replay."""
from datetime import datetime, timezone


def page(trace):
    alerts = sum(row["alarm"] for row in trace["samples"])
    spans = trace["episodes"]
    cards = []
    for item in spans:
        start, end = [datetime.fromtimestamp(item[key], timezone.utc).strftime("%H:%M:%S")
                      for key in ("opened", "recovered")]
        cards.append(f"""<article>Incident {item['episode']} · {item['ref']}
<h2>{start} – {end} UTC</h2>
Observed span · 观察间隔 <b>{item['seconds']} s</b><br>
恢复时状态 <b>{item['last_transition_status']}</b></article>""")
    notes = {
        0: "第 1 条已保存，回执丢失。",
        9: "第一次记录停滞。写入后进程立即退出，再次运行没有重复建单。",
        10: "旧数据重发成功，仍在同一次停滞中。",
        13: "收到第 3 条，上传恢复，仍缺第 2 条。",
        19: "再次停滞。两个进程同时检查，只有一个新增记录。",
        20: "第 2 条补到，3 条全部收齐。",
        60: "已结束的录制无需继续发送。"}
    details = []
    for row in trace["samples"]:
        event = row["changes"]
        tag = event[0]["kind"] if event else "—"
        desc = f"{tag} #{event[0]['episode']}" if event else "无新增"
        details.append(f"""<li><time>+{row['seconds']} s</time>
<div><strong>{row['status']} · {desc}</strong><br>{notes[row['seconds']]}</div></li>""")
    return """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<title>Motion Relay · Incident journal</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{max-width:860px;margin:auto;padding:4vw;font:16px/1.55 system-ui,sans-serif;color:#16334a;background:#f4f6f7}
header{padding:clamp(16px,4vw,38px);background:#15394c;color:white;border-radius:18px}
header b{color:#a4e4cd;letter-spacing:.1em;font-size:14px}h1{font-size:clamp(24px,4vw,38px);line-height:1.3}
h2{font-size:clamp(17px,2.4vw,21px);margin:8px 0}
section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(300px,100%),1fr));gap:14px;margin:18px 0}
article,details{background:white;border-radius:12px;padding:18px}
article{border-top:5px solid #127361}summary{font-weight:700;cursor:pointer}ol{list-style:none;padding:0;margin-bottom:0}
li{display:flex;border-top:1px solid #dce2e5;padding:12px 0}time{flex:0 0 70px;color:#8f381a;font-weight:700}
footer{font-size:14px;color:#435767;padding:16px 2px}
</style>""" + f"""<header><b>MOTION RELAY / INCIDENT JOURNAL</b>
<h1>{alerts} 次检查触发告警，实际记录了 {len(spans)} 次故障</h1>
Repeated checks share one incident until the upload resumes.<br>
第 9 秒与第 10 秒查到的是同一次停滞。第 13 秒恢复，第 19 秒再次停滞，另记一笔。</header>
<section>{"".join(cards)}</section>
<details open><summary>查看 7 个检查点 · Timeline</summary><ol>{"".join(details)}</ol></details>
<details><summary>查看重启与并发证据 · Evidence</summary>
<p>Exit {trace['post_commit_exit']} after commit · 重启重放新增 {trace['changes_after_restart']} 条<br>
Two concurrent workers · 两个进程分别新增 {trace['parallel_writes']} 条<br>
Stale report rejected · 过期报告被拒绝，历史保留。</p></details>
<footer>AI-assisted · 20 Dec 2026 · Synthetic events and clock · Local HTTP + SQLite<br>
时间取自程序模拟的检查点，观察间隔不代表实际中断时长。上传恢复时数据可能尚未收齐。只写本地记录，不发送消息。</footer></html>
"""
