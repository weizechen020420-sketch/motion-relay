# Delivery review across two SQLite ledgers

[Try the seven cases](receipts.html) · [Recorded output](receipts.json) · [Queue-only handoff](handoff.html)

A quiet sender can conceal an incomplete receiver export. Two examples each allocate three IDs, store three rows and finish with an empty queue. In the first, all three keys match. In the second, the receiver's export has a different session for event 2. Checking the full key finds **one absent key and one unexpected key**. This discrepancy alone cannot establish network loss.

## Run the comparison

Use Python 3.9+, SQLite 3.24+ and system IANA time zone data. In the repository checkout, run the following from the project root.

```sh
python3 -B receipt_demo.py --check
python3 -B -m unittest -v test_reconcile test_receipt_demo
```

The demo creates temporary files, constructs seven examples and compares the resulting JSON and offline page byte for byte. Without --check it regenerates both files. For existing **stationary, aligned** files with the leased sender schema, the CLI prints a bilingual note or JSON.

```sh
python3 -B receipt_check.py sender.db receiver.db --at 1793512798
python3 -B receipt_check.py sender.db receiver.db --at 1793512798 --json
```

Replace the example second with the observation instant in the same Unix clock as the sender. The time classifies active leases. It cannot reconstruct past data. An INVESTIGATE decision is a valid report. Automation should check the decision field in JSON. A nonzero command exit indicates failure to produce the report.

## Count the right thing

Each stream has a device, a session and a durable counter N. The issuer must allocate contiguous sequence numbers 1 through N and keep its counter after draining. The comparison reads only the counters and existing rows. It never generates a list of all expected IDs. Python sums counters to avoid overflowing SQLite's signed integer total. SQLite joins the rows on **device, session and sequence**.

| Bucket | Meaning |
| --- | --- |
| confirmed | Receiver has an allocated key and no pending copy remains. Only key presence is verifiable. |
| awaiting_ack | Both sides retain the same timestamp and label. The sender has work outstanding. |
| unsent | Pending without a receiver row. A delivery attempt may already have occurred. |
| conflict | Same key, different timestamp or label. Stop automated retries and investigate. |
| missing | An allocated key appears on neither side. Check retention and export scope. |
| unexpected | A receiver key belongs to another stream or exceeds the counter. |

The first five buckets sum to issued. Stored equals confirmed plus awaiting_ack plus conflict plus unexpected. A valid pair with no traffic yields EMPTY. The combined decision also checks for a reservation without a pending event. This condition overrides a successful key comparison.

## What to do next

1. Identify the expected streams and retention window. Pause writers or obtain coordinated SQLite backups. A naive file copy can omit committed data in the write-ahead log.
2. Check for INVESTIGATE before acting on a queue recommendation. A conflict needs reconciliation, even if the queue alone says SEND. An orphan reservation blocks a clean handoff.
3. If a pending row matches one already at the receiver, respect the current lease. Recovery must use the same event key. No part of this tool resends, repairs or deletes events.
4. Compare receiver-side business records separately if downstream effects matter. A key match alone cannot demonstrate content integrity after the pending copy is deleted.

The reader uses read-only URI connections and aggregate counts. A transaction for each database does not produce a distributed snapshot. The extra pending-count check detects some concurrent changes but cannot establish alignment. Mismatched retention, resets, gaps in allocation or clock units invalidate the assumptions. The JSON includes only aggregate observations, instructions by code and timestamps. The CLI performs no external transmission.

## 中文上手

打开 receipts.html，先看前两组。两边都是三条，待发数也都是零，但第二组里 A 会话的第 2 条被换成了 B 会话的第 2 条。仅比较数量会漏掉这个问题。工具按设备、会话、序号一起核对，发现少一条、多一条。此时要先检查导出范围和保留时间。

再看丢回执和内容冲突。前者在接收端已经有相同记录，先等原处理权到期。后者虽然队列显示可发送，但同一编号下的内容不同，因此交接单会提示暂停自动重试。

面试时可以说明，清空发件队列只能说明发送端不再保留这些消息。核对接收记录能发现编号差异。要证明内容正确或后续操作执行成功，还需要其他证据。

This AI-assisted study uses synthetic messages, simulated responses and real local SQLite files. The altered export and stale acknowledgement are deliberate fault injections. It uses no real devices, network traffic, patient information or production records.
