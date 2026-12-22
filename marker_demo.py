"""Replay final-number delivery across sender restarts on loopback."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

from leased_outbox import LeasedOutbox
from loopback_inbox import serve
from marker_store import pending, received
from receiver import Inbox
from session_audit import audit
from session_seal import seal
from wire_delivery import attempt

ROOT = Path(__file__).resolve().parent
KEY = ("unit", "run")
CHILD = """
import os, sys
from marker_delivery import deliver
path, port, expected, code = sys.argv[1:]
result = deliver(path, "unit", "run", int(port))
if result != expected:
    raise RuntimeError((expected, result))
os._exit(int(code))
"""


def require(condition, stage):
    if not condition:
        raise RuntimeError(f"Unexpected result at {stage}")


def run_sender(sender, port, expected, code):
    child = subprocess.run([sys.executable, "-B", "-c", CHILD, str(sender),
                            str(port), expected, str(code)], cwd=ROOT, timeout=12)
    require(child.returncode == code, expected)
    return child.returncode


def exercise():
    with TemporaryDirectory() as directory:
        sender = Path(directory) / "sender.db"
        receiver = Path(directory) / "receiver.db"
        with closing(LeasedOutbox(sender)) as box:
            for at in range(1, 4):
                box.enqueue("walk", at)
            marker = seal(box.db, *KEY)
        with serve(receiver) as lab:
            for now in (9, 10):
                require(attempt(sender, lab.port, now) == "created", "setup")
        frames = []

        def snapshot(stage, code, posts, statuses, expected):
            with closing(sqlite3.connect(sender)) as db:
                work = pending(db, *KEY)
                require(work is None or work == marker, stage)
                queued = [r[0] for r in db.execute("SELECT seq FROM outbox_pending ORDER BY seq")]
            with closing(Inbox(receiver)) as inbox:
                saved = received(inbox.db, *KEY)
                rows = len(inbox.rows())
                coverage = dict(status="UNKNOWN", first_missing=None)
                count = 0
                if saved is not None:
                    require(saved == marker, stage)
                    count = inbox.db.execute("SELECT count(*) FROM received_markers").fetchone()[0]
                    coverage = audit(inbox.db, *KEY, saved)
            require((work is not None, count, coverage["status"], rows) == expected, stage)
            require(queued == ([3] if rows == 2 else []), stage)
            if coverage["status"] == "INCOMPLETE":
                require(coverage["first_missing"] == 3, stage)
            frames.append(dict(stage=stage, sender_exit=code, marker_posts=posts,
                               receiver_decisions=statuses, marker_pending=work is not None,
                               marker_rows=count, events=rows, event_queue=queued, **coverage))

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as offline:
            offline.bind(("127.0.0.1", 0))  # Reserved port with no listener.
            code = run_sender(sender, offline.getsockname()[1], "offline", 71)
        snapshot("offline", code, 0, [], (True, 0, "UNKNOWN", 2))
        for stage, result, exit_code, statuses in [
                ("lost_reply", "offline", 72, [201]),
                ("retry", "duplicate", 73, [200]),
                ("restart", "idle", 0, [])]:
            with serve(receiver, drop_first=stage == "lost_reply") as lab:
                code = run_sender(sender, lab.port, result, exit_code)
            require(lab.posts == len(statuses) and lab.statuses == statuses, stage)
            snapshot(stage, code, lab.posts, lab.statuses,
                     (stage == "lost_reply", 1, "INCOMPLETE", 2))
        with serve(receiver) as lab:
            require(attempt(sender, lab.port, 15) == "created", "last event")
        require(lab.posts == 1 and lab.statuses == [201], "event POST")
        snapshot("last_event", None, 0, [], (False, 1, "COMPLETE", 3))
        return dict(synthetic=True, transport="HTTP loopback", frames=frames)


def render(trace):
    titles = ["Offline · 端口未监听", "Reply lost · 已存，回执丢失", "Retry · 重发得到确认",
              "Restart · 重启无重发", "Event 3 · 最后一条到达"]
    explanations = [
        "No final number yet. Two events alone cannot prove completion. 尚不知道应有几条。",
        "The receiver committed the marker and closed the connection before replying. 发送端仍须重试。",
        "HTTP 200 confirms the same marker. Event 3 stays queued. 确认结束编号，仍缺第 3 条。",
        "A fresh sender finds its saved receipt and sends no marker. 重启读到了已保存的回执。",
        "A separate event request fills the gap. 第 3 条动作单独送到后，才算收齐。"]
    cards = []
    for i, row in enumerate(trace["frames"]):
        state = row["status"]
        total = row.get("expected", "?")
        decision = ", ".join(map(str, row["receiver_decisions"])) or "—"
        cards.append(f"""<article><span class="{state}">{state}</span>
<h2>{i+1:02} &nbsp; {titles[i]}</h2>
<p class="amount">{row['events']} / {total} <small>events · 动作</small></p>
<p>{explanations[i]}</p><details><summary>Evidence · 查看记录</summary>
<p>Marker POSTs &nbsp; {row['marker_posts']} · Receiver decision &nbsp; {decision}<br>
Stored markers &nbsp; {row['marker_rows']} · Retry pending &nbsp; {row['marker_pending']}<br>
Event queue &nbsp; {row['event_queue']} · Marker process exit &nbsp; {row['sender_exit'] if row['sender_exit'] is not None else '—'}</p></details></article>""")
    return """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Motion Relay | Final number delivery</title>
<style>
*{box-sizing:border-box}body{margin:auto;max-width:940px;padding:4vw;background:#f3f5f4;color:#132b39;font:17px/1.6 system-ui,sans-serif}
header{background:#103549;color:white;padding:clamp(20px,4vw,48px);border-radius:20px}
b{letter-spacing:.14em;color:#93e5cd;font-size:.8rem}h1{line-height:1.18;font-size:clamp(26px,4vw,42px)}
article{background:white;padding:22px 4%;border-radius:16px;margin:16px 0;border:1px solid #d7e1df}
h2{font-size:1.12rem;margin:6px 0}.amount{font:700 30px monospace;margin:10px 0}
small,footer{font:15px/1.7 system-ui;color:#415765}span{font:bold 14px monospace;color:#546575}
.COMPLETE{color:#036c56}.INCOMPLETE{color:#a64500}summary{cursor:pointer;font-weight:600;color:#075c71}
details p{font-size:.92rem} @media(min-width:640px){span{float:right;padding-top:9px}}
</style><header><b>MOTION RELAY &nbsp; / &nbsp; RECOVERY LAB</b>
<h1>A receipt can arrive before the last event.</h1>
<p>收到结束编号的回执，动作就收齐了吗？</p>
<p>Follow one three-event session across four sender processes. Open each record for the measured counts.</p>
</header><main>""" + "".join(cards) + """</main><footer>AI-assisted · Synthetic motion · Local HTTP and SQLite · Static replay<br>
201 is the receiver decision before a deliberately lost reply. Exits 71–73 are deliberate.
本机模拟故障，未使用真实设备。展开记录可看请求数与待发队列。</footer></html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    trace = exercise()
    for name, value in [("marker_results.json", json.dumps(trace, indent=2) + "\n"),
                        ("marker.html", render(trace))]:
        path = ROOT / name
        if args.check:
            require(path.read_text(encoding="utf-8") == value, name)
        else:
            path.write_text(value, encoding="utf-8")
    print("PASS | 2 marker POSTs, 1 stored, 0 after ACK restart | event 3 required")


if __name__ == "__main__":
    main()
