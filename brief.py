"""AI-assisted read-only handoff. Write a private HTML note or JSON to stdout."""
import argparse
from datetime import datetime, timezone
from html import escape
import json
import re
import sys

from handoff import clocks, ZONES
from shift_brief import brief

ADVICE = {
    "SILENT": "Check the first upload and schedule. 核对首条上传和计划时间。",
    "STALLED": "Check for new event IDs. 查有没有新编号，重发旧消息不算进展。",
    "CONFLICT": "Compare the final marker with received IDs. 核对结束编号，先别判定收齐。",
}
LABEL = {"OPEN": "新发现", "CHANGE": "原因变化", "RECOVER": "告警解除"}


def instant(value):
    """Require explicit offset so a repeated local time cannot silently pick a shift."""
    if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])', value):
        raise ValueError("Use whole seconds and a UTC offset")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return int((dt - datetime(1970, 1, 1, tzinfo=timezone.utc)).total_seconds())


def local_times(at, zones):
    return " · ".join(f'{escape(name)} {stamp.replace("T"," ")}'
                      for name, stamp in clocks(at, zones).items())


def panel(data, zones, title):
    events = data["changes"]
    opened = sum(e["kind"] == "OPEN" for e in events)
    cleared = sum(e["kind"] == "RECOVER" for e in events)
    counts = (len(data["carry_in"]), opened, cleared, len(data["carry_out"]))
    if counts[0] + opened - cleared != counts[3]:
        raise ValueError("Unbalanced report")

    def item(e, pending=False):
        kind, status = e["kind"], e["status"]
        detail = ADVICE[status] if pending else f'{kind} · {LABEL[kind]}'
        return (f'<li><b>{escape(e["ref"])} #{e["episode"]} · {escape(status)}</b> {detail}'
                f'<small>{local_times(e["at"], zones)}</small></li>')

    def rows(values, pending=False):
        return '<ul>' + (''.join(item(e, pending) for e in values) or '<li>None recorded · 无记录</li>') + '</ul>'

    labels = ("Carry in 接入", "New 新增", "Cleared 解除", "Carry out 待交接")
    stats = ''.join(f'<div><strong>{n}</strong>{label}</div>' for label, n in zip(labels, counts))
    return f"""<article><h2>{escape(title)}</h2>
<p>After · 起点不含<small>{local_times(data['start'], zones)}</small></p>
<p>Through · 截止含<small>{local_times(data['end'], zones)}</small></p>
<section>{stats}</section>
<h3>Next shift · 待跟进</h3>{rows(data['carry_out'], True)}
<details><summary>Carry in · 上班次留下的记录</summary>{rows(data['carry_in'])}</details>
<details open><summary>Changes · 本班次变化</summary>{rows(events)}</details></article>"""


def page(panels, demo=False):
    title = "两次凌晨 1 点半，交班别漏单" if demo else "故障交接记录"
    note = ("Synthetic replay · 模拟数据和时钟，真实本地 SQLite。纽约回拨一小时，"
            "香港从 13:30 到 14:30。B02 在第一次交班时触发，第二班接手，第三班才解除。"
            if demo else "Private local export · 仅供内部核查，请勿公开实际记录。")
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Motion Relay · {title}</title>
<style>
body{{font:16px/1.55 system-ui,sans-serif;color:#162c37;background:#eff4f5;margin:auto;max-width:850px;padding:4vw}}
header,article{{padding:clamp(14px,4vw,30px);border-radius:14px;margin-bottom:18px;background:white}}
header{{background:#10384a;color:white}}h1,h2,h3,p{{margin:.4em 0}}h1{{font-size:clamp(22px,4vw,34px)}}
section{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(144px,100%),1fr));gap:6px;margin:18px 0}}
section div{{background:#e7f4ef;padding:12px;border-radius:8px}}section div:last-child{{background:#ffeacd}}
strong,small{{display:block}}strong{{font-size:28px}}small{{color:#465f70;overflow-wrap:anywhere}}
summary{{cursor:pointer;padding:6px 0;font-weight:600}}ul{{padding:0;list-style:none;margin:0 0 12px}}
li{{border-top:1px solid #d8e3e7;padding:10px 0}}li b{{color:#086354;display:block}}
@media print{{article{{break-inside:avoid}}}}
</style><header>MOTION RELAY / SHIFT HANDOFF<h1>{title}</h1>{note}</header>
<p>Times show the last recorded transition for each entry. An alert can clear before all data arrives.<br>
每条记录标注的是状态变化时间。告警解除时，数据可能还没收齐。交班时刻的变化只计入上一班。</p>
{''.join(panels)}
<footer>AI-assisted · Journal observations only. Gaps can hide incidents. 仅依据已有检查记录，未持续监控，也不发送通知。</footer></html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal")
    parser.add_argument("start", help="Exclusive ISO time with offset")
    parser.add_argument("end", help="Inclusive ISO time with offset")
    parser.add_argument("--zone", action="append", help="IANA zone, repeatable. UTC is always shown in HTML")
    parser.add_argument("--json", action="store_true", help="Raw transitions in Unix seconds")
    args = parser.parse_args()
    try:
        data = brief(args.journal, instant(args.start), instant(args.end))
        if args.json:
            result = json.dumps(data, indent=2) + "\n"
        else:
            result = page([panel(data, args.zone or ZONES, "Shift summary · 本班记录")])
    except (ValueError, OverflowError, OSError, RuntimeError):
        parser.exit(2, "No report. Check the journal, time offsets, zones and last observation.\n")
    sys.stdout.buffer.write(result.encode("utf-8"))


if __name__ == "__main__":
    main()
