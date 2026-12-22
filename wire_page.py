"""Render two verified, synthetic HTTP traces as a standalone page."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NOTES = (
    ("连接被拒，进程退出", "No connection", "写入后丢回执，进程退出", "Reply lost after commit"),
    ("备用进程先发第 2 条", "Backup delivers #2"),
    ("第 1 条还没到接管时间", "Lease still active"),
    ("第 1 条首次入库，确认后退出", "Insert #1, confirm, exit",
     "识别出第 1 条已入库，确认后退出", "Recognize #1, confirm, exit"),
    ("再次启动，没有新请求", "Restart stays silent"),
)


def panel(data, lost):
    case = data["lost" if lost else "refused"]
    rows = []
    for i, item in enumerate(case["trace"]):
        notes = NOTES[i]
        zh, en = notes[-2:] if lost else notes[:2]
        ids = lambda field: " ".join(f"#{n}" for n in item[field]) or "—"
        rows.append(f"""<tr><th>{item['second']} s</th>
        <td>{zh}<small>{en}</small></td><td>{ids('pending')}</td>
        <td>{ids('received')}</td><td>{item['posts']}</td></tr>""")
    final = case["trace"][-1]
    seen = case["first_seen"]
    lesson = ("第 1 条早已存好。补发时接收端认出原编号，保留首次到达时间。"
              if lost else "第 2 条先到了。依赖先后顺序的应用仍需按编号重排。")
    return f"""<section id="{'lost' if lost else 'refused'}">
    <div class="score"><span>收到请求 · POST <b>{final['posts']}</b></span>
    <span>独立记录 · Rows <b>{len(final['received'])}</b></span>
    <span>剩余待发 · Pending <b>{len(final['pending'])}</b></span></div>
    <p>{lesson}</p>
    <div class="scroll"><table><thead><tr><th>时刻<small>Clock</small></th>
    <th>发生了什么<small>Event</small></th><th>待发编号<small>Pending</small></th>
    <th>已入库编号<small>Stored</small></th><th>累计请求<small>POSTs</small></th>
    </tr></thead><tbody>{''.join(rows)}</tbody></table></div>
    <details><summary>查看数据库记录 · Inspect evidence</summary>
    <p>首次入库 · First seen &nbsp; #1 = {seen[0]} s &nbsp; #2 = {seen[1]} s</p>
    <p>接收端处理结果 · Server outcomes &nbsp; {' / '.join(map(str, final['server_codes']))}</p>
    <p>201 表示新写入，200 表示识别出相同消息。这里记录接收方的结果，即使回执没送达。</p>
    <small>201 inserted, 200 already present. A server outcome can be lost on the way back.</small></details></section>"""


def build():
    data = json.loads((ROOT/"wire_results.json").read_bytes())
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>Motion Relay · 断网与丢回执 / Delivery recovery</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#f2f4ef;color:#143334;font:16px/1.5 system-ui,sans-serif}}
main,header div{{width:min(920px,94%);margin:auto}}header{{padding:16px 0;background:#123e40;color:#afe9ce;font-weight:700}}
main{{padding:22px 0}}h1{{font-size:clamp(1.65rem,4vw,2.8rem);line-height:1.2;margin:10px 0}}small{{display:block;color:#4a6366;font-size:.86em}}
input{{position:absolute;opacity:0}}label{{display:inline-block;padding:10px 14px;border-radius:10px;cursor:pointer;font-weight:700}}
input:focus-visible+label{{outline:3px solid #cf632a}}input:checked+label{{background:#123e40;color:white}}
label span{{display:block;font-size:.84rem;font-weight:450}}
section{{display:none;background:white;padding:20px;border-radius:14px;margin:14px 0}}
#a:checked~#lost,#b:checked~#refused{{display:block}}
.score{{display:flex;gap:8px}}.score span{{flex:1;background:#e1f3e5;border-radius:9px;padding:12px;font-weight:600}}b{{display:block;font-size:2rem}}
.scroll{{overflow-x:auto}}table{{font-variant-numeric:tabular-nums;border-collapse:collapse;width:100%;min-width:490px}}
td,th{{text-align:left;padding:10px 5px;border-bottom:1px solid #e0e7e2}}tbody tr:first-child{{background:#fff1db}}
details{{margin:16px 0 4px}}summary{{cursor:pointer;color:#116050;font-weight:650}}footer{{font-size:.9rem;color:#4a6366}}
@media(max-width:600px){{section{{padding:10px}}.score span{{font-size:.79rem;padding:8px}}td,th{{font-size:.85rem}}label{{padding:8px}}}}
</style></head><body><header><div>Motion Relay &nbsp; / &nbsp; HTTP recovery lab</div></header>
<main><h1>没收到回执，第 1 条到底到了吗？</h1>
<small>Did the first event reach the receiver? Compare two recorded runs.</small>
<p>两条手腕动作记录等着上传。第一条没收到确认，发送程序就退出了。切换故障类型，看看备用程序如何接手。</p>
<input id="a" type="radio" name="case" checked><label for="a">写入后丢回执<span>Lost reply</span></label>
<input id="b" type="radio" name="case"><label for="b">连接被拒<span>Connection refused</span></label>
{panel(data, True)}{panel(data, False)}
<footer>AI 辅助开发 · 合成消息和模拟时钟，真实本机 HTTP、SQLite 和进程退出。页面展示已记录的结果，切换时不联网。
<small>AI-assisted. Synthetic events and fixed times. Real loopback HTTP, SQLite and child processes. Recorded results only. No hardware or external network test.</small></footer>
</main></body></html>""".encode()


if __name__ == "__main__":
    (ROOT/"wire.html").write_bytes(build())
