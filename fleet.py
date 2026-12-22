"""AI-assisted, read-only handoff across Motion Relay receiver sessions."""
import argparse
from collections import Counter
from html import escape
import json
import sqlite3
import time

from fleet_audit import scan
from handoff import clocks

ACTIONS = {
    "CONFLICT": ("总数冲突", "Hold for reconciliation", "有编号超过声明的总数。先核对来源，保留原记录。"),
    "INCOMPLETE": ("尚未收齐", "Check pending uploads", "核对缺号对应的待发记录，避免整批重传。"),
    "UNKNOWN": ("总数未知", "Check recording status", "确认是否仍在录制，结束后再核对总数。"),
    "COMPLETE": ("已收齐", "No receipt gap", "所有预期编号均已到达，内容质量需另查。"),
}


def report(path, *, at=None, limit=5, local_keys=False):
    """The timestamp labels a scan. It never requests historical database state."""
    observed = clocks(int(time.time()) if at is None else at)
    rows = scan(path, limit)
    totals = Counter(item["status"] for item in rows)
    for number, row in enumerate(rows, 1):
        row["ref"] = f"S{number:02}"
        if not local_keys:
            del row["device"], row["session"]
    rows.sort(key=lambda row: tuple(ACTIONS).index(row["status"]))
    return dict(observed=observed, counts={s: totals[s] for s in ACTIONS}, sessions=rows)


def holes(row):
    parts = [str(a) if a == b else f"{a}–{b}" for a, b in row["ranges"]]
    if row["truncated"]:
        parts.append("…")
    return ", ".join(parts) or "—"


def panel(data):
    times = "".join(f'<div>{escape(zone)}<br><strong>{escape(value.replace("T", " "))}</strong></div>'
                    for zone, value in data["observed"].items())
    stats = "".join(f'<div class="{key}">{ACTIONS[key][0]}<br><b>{count}</b></div>'
                    for key, count in data["counts"].items())
    cards = []
    for row in data["sessions"]:
        key = row["status"]
        zh, action, advice = ACTIONS[key]
        name = row["ref"]
        if "device" in row:
            name += " · " + row["device"] + " / " + row["session"]
        total = row["expected"] if row["expected"] is not None else "?"
        suffix = "已知缺号" if key == "UNKNOWN" else "缺号"
        cards.append(f"""<article class="{key}"><strong>{escape(name)}</strong>
<span>{zh} · {key}</span><h3>{action}</h3>
<p>Received / expected · 收到 / 声明 <b>{row['count']} / {total}</b>　Extra · 超出 <b>{row['extra']}</b></p>
<p>Missing · {suffix} <b>{holes(row)}</b>　共 {row['missing']} 条</p><small>{advice}</small></article>""")
    empty = "<p>No evidence · 没有收到任何记录，无法判断设备是否正常。</p>"
    return (f'<section><div class="times">{times}</div><div class="stats">{stats}</div>'
            f'<div class="cards">{"".join(cards) or empty}</div></section>')


def page(reports, demo=False):
    if demo:
        title = "两次凌晨 1:30，哪次还缺数据？"
        intro = ("New York repeats 01:30 when daylight saving ends. Compare the UTC offsets. "
                 "纽约时钟回拨，两次交接实际相隔一小时。S02 补回 3 条，S03 收到了总数，S04 仍只有总数，S01 的冲突依旧。")
        source = "Synthetic replay · 模拟动作与时钟，真实 SQLite 读写。"
        body = """<input id="before" name="clock" type="radio" checked>
<label for="before">05:30 UTC · 首次</label>
<input id="after" name="clock" type="radio">
<label for="after">06:30 UTC · +1h</label>"""
    else:
        title = "接收端交接清单"
        intro = "Compare counts and missing numbers before scheduling a retry. 安排补发前请重新核对。"
        source = "Receiver snapshot · 数据库当前快照。"
        body = ""
    body += "".join(panel(item) for item in reports)
    return """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Motion Relay · Receiver handoff</title>
<style>
*{box-sizing:border-box}body{max-width:1040px;margin:auto;padding:3vw;background:#f4f6fa;color:#152743;font:16px/1.55 system-ui,sans-serif}
header{border-top:5px solid #17685c;padding:20px 0}h1{font-size:clamp(24px,4vw,40px);margin:10px 0;line-height:1.3}
header strong{font:700 14px monospace;letter-spacing:.12em;color:#17685c}
header p{max-width:760px;margin:0}.times,.stats,.cards{display:grid;gap:12px;margin:18px 0;grid-template-columns:repeat(4,minmax(0,1fr))}
.times{font-size:13px}.times strong{font-family:monospace}.cards{grid-template-columns:repeat(2,minmax(0,1fr))}
.CONFLICT{--ink:#a33230}.INCOMPLETE{--ink:#874610}.UNKNOWN{--ink:#484693}.COMPLETE{--ink:#096a5a}
article,.stats div{border-radius:10px;background:white;padding:16px;border-left:4px solid var(--ink);overflow-wrap:anywhere}
.stats div,span{color:var(--ink);font-weight:700}.stats b{font-size:30px}span{display:block;font-size:14px}
article p,h3{margin:6px 0}small,footer{color:#445473}label{display:inline-block;cursor:pointer;background:#dfe6ef;padding:9px;border-radius:7px;font-size:14px}
input:checked+label{background:#152743;color:white}input:focus-visible+label{outline:3px solid #df8400}
#before:checked~section:last-of-type,#after:checked~section:first-of-type{display:none}
footer{font-size:14px;padding:12px 0;border-top:1px solid #b9c4d4}
@media(max-width:920px){.times,.stats{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:600px){.cards,.times{grid-template-columns:1fr}.times{gap:6px}label{font-size:12px;padding:6px}}
@media print{section{display:block!important}input,label{display:none}article{break-inside:avoid}}
</style><header><strong>MOTION RELAY / RECEIVER HANDOFF</strong><h1>""" + title + "</h1><p>" + intro + "</p></header><main>" + body + """</main>
<footer>AI-assisted · """ + source + """ Gaps without a final number are lower bounds. Only visible sessions are counted. 未声明总数时，只列已知缺号。省略号代表还有缺号区间。S 编号只在本次快照内有效。
完全没有发来数据或结束编号的设备不会出现。收齐仅代表编号齐全。</footer></html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database")
    parser.add_argument("--limit", type=int, default=5, help="Ranges per session (1 to 100)")
    parser.add_argument("--local-keys", action="store_true", help="Include local identifiers. Keep private.")
    parser.add_argument("--html", action="store_true", help="Print standalone HTML instead of JSON")
    args = parser.parse_args()
    try:
        data = report(args.database, limit=args.limit, local_keys=args.local_keys)
    except (OSError, ValueError, sqlite3.Error, RuntimeError):
        parser.exit(2, "No report. Check the receiver database, range limit and time zones.\n")
    print(page([data]) if args.html else json.dumps(data, indent=2))
    return 0 if data["sessions"] and all(row["status"] == "COMPLETE" for row in data["sessions"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
