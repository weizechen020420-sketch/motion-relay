# When the sender hears nothing

[Compare two failures offline](wire.html) · [Inspect the measurements](wire_results.json) · [Two-worker selection](LEASES.md)

A wrist gateway has two pending events. Its first uploader exits without receiving a reply. If the receiver never saw event 1, it needs a fresh insert. If it committed before disconnecting, the same retry should return the existing record. Both cases leave two pending events at the sender at second 10.

## Reproduce

Use Python 3.9+, SQLite 3.24+, IANA time zone data and permission to bind an ephemeral IPv4 loopback port. No third-party packages or internet connection are required. Run from the repository root.

```sh
python3 -B -m unittest -v test_wire_delivery test_wire_lab
python3 -B wire_demo.py --check
```

The second command starts five fresh sender processes per scenario and compares the measured trace to the archive byte for byte. To refresh a deliberate change, run `python3 -B wire_demo.py` followed by `python3 -B wire_page.py`. Review the JSON diff before accepting new evidence.

| Virtual second | Connection refused | Reply lost after commit |
| --- | --- | --- |
| 10 | A bound port has no listener. Sender exits 71. | Inbox commits #1 and closes without response bytes. Sender exits 72. |
| 11 | A backup delivers #2 first. | The backup delivers #2. |
| 14 | #1 remains reserved. No request. | Same reservation. No request. |
| 15 | Backup takes generation 2. Receiver inserts #1. | Receiver recognizes #1 and preserves its first arrival at 10. |
| 16 | No POST after restart. | No POST after restart. |

Both senders at second 15 exit with code 73 immediately after committing local confirmation. The experiment uses os._exit inside the child to skip normal cleanup at each forced boundary. Recovery reads SQLite, never the trace. The next sequence is 3 in both cases.

## What this proves

The retry uses the original device, session and sequence. HTTP 201 means inserted and 200 means already present with the same payload. The lab records database outcomes even when response bytes never reach the client. It also counts incoming POSTs separately. The lost-reply trial sees three POSTs and two stored rows. A 409 holds the event for investigation. A delayed response after reassignment cannot delete the new owner's lease. Independent tests exercise those cases and reopening both ledgers.

Skipping a reserved event permits out-of-order delivery. The [ordered timeline](ORDERED.md) measures the wait needed to avoid displaying a later action first. The evidence covers deduplication at the inbox only. External side effects are outside its scope.

## Scope

AI-assisted lab with synthetic labels, a virtual clock and a local HTTP adapter around Inbox.accept. These tests use real child processes, sockets and SQLite commits. A refused connection models an unavailable receiver. No physical network or wearable was disconnected. Each delivery runs at one fixed logical instant. Production work needs a fresh completion clock, authenticated transport and a retry policy. Run the unauthenticated server only on trusted loopback with disposable data.

## 中文上手

打开 wire.html，切换“连接被拒”和“写入后丢回执”。两种情况里，发送端都以为第一条还没完成。备用程序在第 11 秒先发第二条，第 15 秒再接手第一条。接收端用原编号识别重发，已经存过的内容只确认一次，不再新增记录。确认后强制退出，重新启动也没有新请求。

注意到达顺序可能变化。打开[乱序恢复演示](ordered.html)，查看按编号重排需要等多久。这里只验证本机模拟环境，未测试真实手表或公网。
