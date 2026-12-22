"""Rehearse a sender move using temporary SQLite databases and a new process."""
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

from backup import compare, snapshot
from lease_guard import set_guard
from leased_outbox import LeasedOutbox
from receiver import Inbox

ROOT = Path(__file__).resolve().parent


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def inspect_copy(source, copy):
    with closing(sqlite3.connect(copy.as_uri() + "?mode=ro", uri=True)) as db:
        count = db.execute("SELECT count(*) FROM outbox_pending").fetchone()[0]
        last = db.execute("SELECT coalesce(max(last_seq),0) FROM outbox_streams").fetchone()[0]
        leases = db.execute("SELECT count(*) FROM outbox_leases").fetchone()[0]
        healthy = db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as db:
        total = db.execute("SELECT count(*) FROM outbox_pending").fetchone()[0]
    return [total, count, last+1, leases, healthy, compare(source, copy)]


def resume(folder):
    # No source connection or sender state is passed to the replacement process.
    with closing(LeasedOutbox(folder / "final.db")) as box, closing(Inbox(folder / "in.db")) as inbox:
        attempts = []
        for now in (11, 12, 14, 15):
            ticket = box.claim("new", now, 5)
            if not ticket:
                attempts.append([now, None, None])
                continue
            status = inbox.accept(ticket.message, now)
            require(box.complete(ticket, status, now), "Failed to clear a confirmed event")
            attempts.append([now, ticket.message.seq, status])
        rows = inbox.rows()
        return dict(attempts=attempts, arrivals=[[r[2], r[-1]] for r in rows],
                    remaining=len(box.pending()), next_id=box.next_seq())


def replay():
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        source, raw, live, final = [root / (name+".db") for name in
                                    ("source", "raw", "live", "final")]
        with closing(LeasedOutbox(source)) as box:
            set_guard(box.db, True)
        with closing(LeasedOutbox(source)) as box, closing(Inbox(root / "in.db")) as inbox:
            require(box.db.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",), "Need WAL")
            box.db.execute("PRAGMA wal_autocheckpoint=0").fetchall()
            require(box.db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0,
                    "Could not checkpoint empty schema")
            box.enqueue("walk", 7)
            box.enqueue("review", 8)
            ticket = box.claim("old", 10, 5)
            require(inbox.accept(ticket.message, 10) == 201, "Expected a new row")
            # Withhold the ACK. No writes race the deliberately incomplete file copy.
            shutil.copyfile(source, raw)
            checks = [inspect_copy(source, raw)]
            snapshot(source, live)
            checks.append(inspect_copy(source, live))
            box.enqueue("climb_stairs", 11)
            checks.append(inspect_copy(source, live))
        # Old workers are stopped before the final snapshot and stay stopped.
        snapshot(source, final)
        checks.append(inspect_copy(source, final))
        require(checks == [[2,0,1,0,True,False], [2,2,3,1,True,True],
                           [3,2,3,1,True,False], [3,3,4,1,True,True]], "Unexpected comparison")
        result = subprocess.run([sys.executable, "-B", "-c",
                                 "from backup_demo import *; print(json.dumps(resume(Path(sys.argv[1]))))",
                                 tmp], cwd=ROOT, capture_output=True, text=True, timeout=15, check=True)
        restored = json.loads(result.stdout)
        require(restored == dict(attempts=[[11,2,201],[12,3,201],[14,None,None],[15,1,200]],
                                 arrivals=[[1,10],[2,11],[3,12]], remaining=0, next_id=4),
                "Unexpected receiver or lease state")
        return dict(checks=checks, restored=restored)


def build():
    return PAGE.replace("@@DATA@@", json.dumps(replay(), separators=(",", ":")))


def main(args):
    if args not in ([], ["--check"]):
        raise SystemExit("Usage: backup_demo.py [--check]")
    page = build().encode()
    output = ROOT / "backup.html"
    if args:
        require(output.read_bytes() == page, "Stale backup.html")
    else:
        output.write_bytes(page)
    print("PASS | WAL copy fault, stale snapshot, stopped sender and recovery in a fresh process")


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>Motion Relay • Moving the sender / 发送端迁移</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f4f6f8;font:16px/1.55 system-ui,sans-serif;color:#142c43}
main{max-width:920px;margin:auto;padding:24px 5% 60px}header{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid #becbd0;padding-bottom:16px;letter-spacing:.1em;font-size:13px;font-weight:750}
h1{font-size:clamp(29px,5vw,45px);line-height:1.14;letter-spacing:-.035em;margin-bottom:12px}
nav,section{display:grid;grid-template-columns:repeat(4,1fr);gap:9px;margin:20px 0}
button{cursor:pointer;background:#fff;border:1px solid #9badbc;color:inherit;border-radius:8px;font:inherit;padding:10px}
button[aria-pressed=true]{background:#193d5d;color:white;border-color:#193d5d}
article{background:white;padding:15px;border-radius:10px;font-size:14px}
b{display:block;font-size:29px;line-height:1.35}aside{padding:20px;border-left:5px solid #087967;background:#dcf2ec}
.warn{background:#ffedd5;border-color:#cb530a}h2{font-size:21px;margin:0 0 6px}p{margin:8px 0 16px}
table{width:100%;border-collapse:collapse;background:white}th,td{text-align:left;padding:10px;border-bottom:1px solid #d7dfe4}footer{font-size:14px;color:#455d72;margin-top:18px}
@media(max-width:650px){nav,section{grid-template-columns:1fr 1fr}td,th{font-size:14px;padding:7px}}
</style></head><body><main>
<header>MOTION RELAY / SQLITE <button id="lang">中文</button></header>
<h1 id="title"></h1><p id="intro"></p>
<nav><button id="s0"></button><button id="s1"></button><button id="s2"></button><button id="s3"></button></nav>
<div aria-live="polite">
<section><article><span id="src"></span><b id="a"></b></article><article><span id="dst"></span><b id="b"></b></article><article><span id="seq"></span><b id="c"></b></article><article><span id="held"></span><b id="d"></b></article></section>
<aside id="panel"><h2 id="verdict"></h2><div id="why"></div></aside></div>
<div id="detail" hidden><p id="story"></p><table><thead><tr><th id="clock"></th><th id="event"></th><th id="result"></th></tr></thead><tbody id="rows"></tbody></table><p id="end"></p></div>
<footer id="limits"></footer>
</main><script>
const data=@@DATA@@;
const el=id=>document.getElementById(id);
let cn=false, step=0;
function render(){
 const t=(en,zh)=>cn?zh:en, put=(id,v)=>el(id).textContent=String(v);
 document.documentElement.lang=t("en","zh-CN");
 put("lang",t("中文","English"));
 put("title",t("A healthy database can be missing messages","数据库检查正常，消息却少了"));
 put("intro",t("A wrist tracker gateway is moving. Event 1 reached the receiver, but its reply was lost. Follow the queue before switching senders.","手环网关要换机器。第 1 条消息已经入库，回执却丢了。按顺序点下面四步，看看什么时候能接手。"));
 t(["1 · Copy file","2 · Live backup","3 · New event","4 · Stop and move"],["1 · 只复制主文件","2 · 在线备份","3 · 新消息到达","4 · 停写后迁移"]).forEach((v,i)=>{
  put("s"+i,v);el("s"+i).setAttribute("aria-pressed",String(i===step));
 });
 const [source,copy,next,leases,ok,equal]=data.checks[step];
 put("src",t("Source pending","原机待确认"));put("dst",t("Copy pending","副本待确认"));
 put("seq",t("Next ID in copy","副本下个编号"));put("held",t("Reserved in copy","副本已预留"));
 put("a",source);put("b",copy);put("c",next);put("d",leases);
 el("panel").className=equal?"":"warn";
 put("verdict",(ok?t("Integrity OK","结构检查通过"):t("Damaged","损坏"))+" · "+(equal?t("Contents match","内容一致"):t("Hold the move","暂停迁移")));
 put("why",[
 t("Only the main file was copied. Both commits are still in the separate SQLite write-ahead log (WAL). This copy would reuse ID 1.","两条消息已经提交，但仍在 SQLite 的单独日志文件里。只复制主文件会漏掉它们，还会从编号 1 重新开始。"),
 t("SQLite read the committed log too. The old sender is still running. Keep the copy offline.","SQLite 在线备份读到了日志里的提交。原机还在运行，副本此时不能上线。"),
 t("Event 3 arrived after the backup. The old copy still opens, but its next ID now collides with the new event.","备份后又来了第 3 条。旧副本还能打开，但它下次分配的编号会和这条新消息冲突。"),
 t("All old writers stopped. A fresh snapshot matches, including the reservation for event 1. Only the new process resumes.","停掉原机的所有写入后重新备份，连第 1 条的预留状态也一致。接下来只启动新进程。")
 ][step]);
 el("detail").hidden=step!==3;
 const r=data.restored;
 put("story",t("Event 1 remains reserved until second 15. Other events can go first.","第 1 条到第 15 秒才解除预留。新进程可以先发后两条。"));
 put("clock",t("Second","秒"));put("event",t("Event ID","消息编号"));put("result",t("Receiver response","接收结果"));
 el("rows").innerHTML=r.attempts.map(([s,id,status])=>"<tr><td>"+s+"</td><td>"+(id||"—")+"</td><td>"+(status===201?t("201 · stored","201 · 新增"):status===200?t("200 · already stored","200 · 已有，未重复写入"):t("Wait for expiry","等待预留到期"))+"</td></tr>").join("");
 put("end",t("Unique events","接收端不同消息数")+" "+r.arrivals.length+" · "+t("Pending","待确认")+" "+r.remaining+" · "+t("Next ID","下个编号")+" "+r.next_id);
 put("limits",t("AI-assisted offline replay of real SQLite files and a process restart. Synthetic readings, virtual seconds and simulated reply loss. No hardware or live transfer.","AI 辅助制作。离线回放真实 SQLite 文件和新进程恢复结果。读数、时钟和丢回执为模拟，未用真实手环或跨机传输。"));
}
for(let i=0;i<4;i++) el("s"+i).onclick=()=>{step=i;render()};
el("lang").onclick=()=>{cn=!cn;render()};
render();
</script></body></html>
"""


if __name__ == "__main__":
    main(sys.argv[1:])
