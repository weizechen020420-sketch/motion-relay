# On-call handoff across time zones

[Open the offline case study](handoff.html) · [Inspect the ledger](handoff.json) · [Concurrency and upgrade](LEASES.md)

An uploader loses a reply just before New York clocks roll back. Two teams must decide when a backup may reclaim the event. This AI-assisted study uses the existing SQLite queue and inbox, a synthetic event, a simulated five-second lease and a deliberately withheld reply. The receiver runs locally without HTTP. No incident is sent to an external service.

## Try the example

Open handoff.html in a browser and expand WAIT, RECLAIM and the separate INVESTIGATE example. The recorded notes work offline. To regenerate the evidence in a repository checkout, use Python 3.9+ with SQLite 3.24+ and IANA time zone data available to zoneinfo.

```sh
python3 -B handoff_demo.py --check
python3 -B -m unittest -v test_shift_snapshot test_handoff
```

The demo creates temporary databases, records snapshots, retries with the same key and verifies the original receive time. Running handoff_demo.py without --check regenerates both handoff files. The CLI below only reads an existing, compatible leased queue.

```sh
python3 -B handoff.py sender.db --at 1793512798
python3 -B handoff.py sender.db --at 1793512798 --zone Asia/Hong_Kong --zone America/New_York --json
```

Substitute the observation instant from the same clock as the queue. The examples use 2026-11-01 at 05:59:58 UTC. The command reads current rows. Changing --at does not reconstruct historical rows. Only use this tool when the queue stores whole Unix seconds. The virtual ticks in the earlier lease experiment have no calendar meaning. The database does not declare its clock origin, so the reader cannot detect every unit mismatch.

[Compare the receiver export](RECONCILE.md) before closing an incident. A clear queue alone does not certify delivery.

## Decision order

| Priority | Snapshot | Action | Next step |
| --- | --- | --- | --- |
| 1 | Reservation without a matching event | INVESTIGATE | Pause rollout and reconcile the orphan before retrying. |
| 2 | Expired reservation with an event | RECLAIM | Ask a worker to claim again. Preserve the event key. |
| 3 | Pending event without a reservation | SEND | Have a worker request an available event. |
| 4 | Only active reservations remain | WAIT | Recheck at the earliest expiry. |
| 5 | No pending rows and no reservations | CLEAR | Confirm receiver state separately. |

Pending equals ready plus active plus expired. Orphans are separate. Each snapshot aggregates every device and session in one read transaction. A missing database, incompatible schema, malformed lease or observation before a lease was issued fails the command. Counts and instructions are advisory. The queue can change between observation and action. A claim selects the earliest available sequence and may return a different event. A lease expires exactly at its deadline.

## Failure analysis

On 1 November 2026, 01:59:58 at UTC−04:00 in New York is followed five seconds later by 01:00:03 at UTC−05:00. Subtracting the two displayed times without offsets produces −3,595 seconds. Subtracting Unix timestamps gives +5 seconds. The test suite checks both results, the spring jump, and a date boundary in Kathmandu. Only presentation uses local time.

The second database deliberately disables the upgrade guard to show why zero pending rows alone can mislead. A legacy acknowledgement deletes a reserved event but leaves one lease. An independent test also commits a change between two reads in WAL mode. The current note still describes one coherent state. The next note reflects the commit.

The reader exports aggregate counts, time zones, offsets and an action. It omits raw device IDs, owner names, session IDs, paths and motion labels. It neither acquires a lease nor sends a notification. Read access can still require SQLite sidecar files. No real devices, operator response times, clinical data or multi-host deployments were measured.

## 中文上手

先看演示页顶上的四行时间。纽约当地时钟往回拨了一个小时，香港从 13:59:58 走到 14:00:03。两个地方实际都只过了 5 秒。系统用统一时间计算是否到期，给同事看时才换成当地时间。

1. 展开 WAIT。原程序还有处理权，先等到最早到期时刻。
2. 展开 RECLAIM。到期后重新领取，沿用原消息编号。接收端发现之前已经存过，返回 200，保留第一次写入的时间。
3. 展开 CLEAR。队列已清空。仍需另查接收端，不能仅凭队列为空就宣布送达。
4. 最后一项 INVESTIGATE 是另一个故障案例。旧程序删除了消息，却留下领取记录，接班人应先排查。展开各项里的 View bilingual shift note 就能查看中英文交接文字。

面试可以重点讲两点。时间计算和本地显示分开，避免夏令时造成误判。队列数量与领取记录放在同一次数据库读取事务里，避免把前后两个时刻的数据拼成一个错误结论。
