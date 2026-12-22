"""AI-assisted synthetic shift replay using a real disposable Motion Relay inbox."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from arrival import check, read_roster
from fleet_audit import scan as visible
from marker_store import accept
from receiver import Inbox
from relay import Message

ROOT = Path(__file__).resolve().parent
DUE = 1797757200


def exercise():
    roster = read_roster(ROOT / "arrival_roster.json")
    snapshots = []
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "inbox.db"

        def event(device, seq, offset, session="run", code=201):
            with closing(Inbox(path)) as inbox:
                msg = Message(device, session, seq, DUE-90, "walk")
                if inbox.accept(msg, DUE+offset) != code:
                    raise RuntimeError("Unexpected event decision")

        def observe(offset, expected):
            result = check(path, roster, DUE+offset)
            if result["alerts"] != expected:
                raise RuntimeError("Unexpected deadline result")
            snapshots.append(result)

        event("west", 1, -60, "old")
        event("east", 1, -10)
        with closing(Inbox(path)) as inbox:
            if accept(inbox.db, dict(device="north", session="run", final_seq=2)) != 201:
                raise RuntimeError("Expected end marker")
        observe(-1, [])
        if ("west", "run") in {(r["device"], r["session"]) for r in visible(path)}:
            raise RuntimeError("The silent session should be invisible without a roster")
        observe(0, ["A02", "A03"])
        event("west", 2, 12)
        observe(12, ["A03"])
        event("west", 2, 25, code=200)
        event("north", 1, 45)
        event("south", 1, 60)
        observe(60, [])
        remaining = [r for r in visible(path) if r["session"] == "run" and r["missing"]]
        if len(remaining) != 2 or snapshots[-1]["sessions"][1]["delay"] != 12:
            raise RuntimeError("First contact and completeness must stay separate")
    return dict(synthetic=True, snapshots=snapshots, known_incomplete=len(remaining))


def clock(value):
    return datetime.fromtimestamp(value, timezone.utc).strftime("%H:%M:%S")


def page(trace):
    names = {"SILENT": "到期未收到", "WAITING": "等待中", "ON_TIME": "按时到达", "LATE": "迟到已恢复"}
    notes = [
        "A02 上次录制传过数据，这次还没有。A03 只发了总数。现在都没到期限。",
        "A02 和 A03 都缺首条动作。A04 还有一分钟，暂不告警。",
        "A02 先传来第 2 条，解除首条到达告警，但仍缺第 1 条。A03 继续告警。",
        "A03 迟到 45 秒。A04 刚好按时。A02 重传同一条，首次到达仍记为迟到 12 秒。"]
    panels = []
    buttons = []
    for i, snap in enumerate(trace["snapshots"]):
        at = clock(snap["observed"])
        buttons.append(f'<input id="t{i}" type="radio" name="time"{" checked" if i == 1 else ""}>'
                       f'<label for="t{i}">{at}</label>')
        cells = []
        for row in snap["sessions"]:
            status = row["status"]
            seen = "—" if row["first_seen"] is None else clock(row["first_seen"])
            cells.append(f"""<article class="{status}"><b>{row['ref']}</b> · {status}
<h3>{names[status]}</h3>Due 截止　{clock(row['due'])}<br>First 首到　{seen}<br>Delay 延迟　{row['delay']} s</article>""")
        panels.append(f"""<section id="p{i}"><h2>{at} UTC　·　{len(snap['alerts'])} active alerts</h2>
<p>{notes[i]}</p><div>{"".join(cells)}</div></section>""")
    return """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Motion Relay · First upload</title>
<style>
*{box-sizing:border-box}body{max-width:1080px;margin:auto;background:#f0f4f5;color:#153047;padding:4vw;font:16px/1.6 system-ui,sans-serif}
header{background:#103749;color:white;padding:clamp(16px,4vw,40px);border-radius:18px}
header b{font:700 14px monospace;letter-spacing:.1em;color:#9ee4ca}h1{font-size:clamp(23px,4vw,38px);line-height:1.22}
main{margin:22px 0}label{display:inline-block;padding:9px 12px;margin:4px 4px 4px 0;border:1px solid #8ba4b1;border-radius:8px;cursor:pointer;font:bold 16px monospace}
input{position:absolute;opacity:0;width:1px;height:1px}input:checked+label{background:#103749;color:white}
input:focus-visible+label{outline:3px solid #c46500}section{display:none}
#t0:checked~#p0,#t1:checked~#p1,#t2:checked~#p2,#t3:checked~#p3{display:block}
div{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,195px),1fr));gap:12px}
article{background:white;padding:16px;border-top:5px solid var(--ink);border-radius:10px;font-size:15px;font-variant-numeric:tabular-nums}
h3{color:var(--ink);margin:6px 0}h2{font-size:20px}.SILENT{--ink:#ae3430}.WAITING{--ink:#465d77}.ON_TIME{--ink:#006651}.LATE{--ink:#8e5100}
footer{border-top:1px solid #9bafb7;padding-top:14px;color:#435569;font-size:14px}
@media print{section{display:block!important;break-inside:avoid}input,label{display:none}}
</style><header><b>MOTION RELAY / FIRST UPLOAD</b>
<h1>谁到点还没传来第一条数据？</h1>
Four scheduled sessions · 20 Dec 2026 · UTC<br>
A previous recording or an end marker alone cannot satisfy a new upload deadline.</header>
<main>切换时间查看告警 · Select a checkpoint<br>""" + "".join(buttons+panels) + """
</main><footer>最后一次检查，首条告警归零，仍有两次录制缺号。<br>
First contact does not guarantee complete delivery. Two sessions still have known gaps.<br>
AI-assisted · Simulated events and clock · SQLite · Offline replay · 本机模拟，无外部通知。</footer></html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = exercise()
    for name, value in [("arrival_results.json", json.dumps(data, indent=2)+"\n"),
                        ("arrival.html", page(data))]:
        path = ROOT / name
        if args.check:
            if path.read_bytes() != value.encode():
                raise SystemExit("Stale output " + name)
        else:
            path.write_bytes(value.encode())
    print("PASS | first upload alerts 0, 2, 1, 0 | two sessions still have holes")


if __name__ == "__main__":
    main()
