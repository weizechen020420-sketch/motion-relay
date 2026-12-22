# Two senders, one SQLite queue

[Open the offline comparison](leases.html) · [Recorded ledger](leases.json) · [Queue implementation](leased_outbox.py)

A sensor gateway may start a second uploader while the first is slow. Reading the oldest pending row twice wastes a send opportunity. The experiment forces both processes to select before either can deliver. Each process has a separate SQLite connection.

| One round at virtual second 10 | Selected IDs | Unique rows stored | Still pending |
| --- | --- | ---: | --- |
| Snapshot reads | 1 and 1 | 1 | 2 |
| Five-second leases | 1 and 2 | 2 | None |
| Leases with a crash after storing event 1 | 1 and 2 | 2 | 1 |

The table lists event IDs in the last column. In the third trial the sender for event 1 exits with code 73 after the receiver commits. At second 14 a backup worker gets no work. At second 15 it takes generation 2 and retries the original event. The inbox returns 200 and preserves the first arrival at second 10. The queue drains without inserting another row. These are direct Inbox.accept return codes. No network is involved.

## Reproduce

Run in the Motion Relay repository root with Python 3.9+ and SQLite 3.24+.

```sh
python3 -B -m unittest -v test_leased_outbox test_lease_demo
python3 -B lease_demo.py --check
```

The check starts two child processes per trial, uses temporary databases and compares the normalized evidence byte for byte. Which process wins is deliberately unspecified. Run `python3 -B lease_demo.py` to inspect a fresh ledger. After reviewing a new ledger, `python3 -B lease_page.py` rebuilds the offline page from leases.json.

## Engineering choices

- Stop every old consumer before switching. Open LeasedOutbox on the existing database per worker. Creating the side table preserves pending events, capacity accounting and sequence counters. The old Outbox.ack can bypass leases without the [optional upgrade guard](#upgrade).
- Claim inside BEGIN IMMEDIATE. The oldest available ID wins. Claim returns None if the queue is empty or all rows are reserved. Pending includes reserved rows. Release the writer lock before contacting a receiver.
- Use a shared, nondecreasing integer clock. A lease is valid from its issue time up to, but excluding, its expiry. Choose a duration based on observed request latency and the cost of waiting for a failed worker. Five seconds is an example.
- Complete only on 200 or 201 with a matching stream, payload, owner, generation and deadline. Reassignment increments the generation even when the worker name is reused. Deleting the lease and pending event is one transaction. A test interrupts the second deletion and checks rollback.
- Retain a failed delivery until expiry. A 409 indicates an identity conflict and needs investigation before repeated retries. This example has no automatic quarantine or lease renewal.

An old worker may still finish a request after expiry. The receiver must deduplicate retries. Delivery can be out of order. This AI-assisted local experiment uses real Python processes, SQLite files and synthetic labels with a virtual clock. It tests one forced interleaving, with no multi-host coordination, power-loss test, sustained throughput estimate or exactly-once guarantee.

## 中文上手

直接打开同目录的 leases.html。先对比两张卡片，再点击下方第 14 秒和第 15 秒的选项。

两个程序都想发队首消息。旧方法让它们都拿到了第 1 条，接收端虽然能去重，第 2 条却要等下一轮。新方法让程序先在数据库里登记“这条消息暂时归我处理”，另一个程序就能去取第 2 条。

假设第 1 条已经入库，负责它的程序却突然退出。第 14 秒仍在保留期内，第 15 秒才允许别人接手。接手时换一个领取编号，防止旧程序的迟到回执删掉新任务。消息本身的编号保持不变，接收端就能识别重试。

面试时要区分两个问题。发送端减少了同时重复领取，接收端负责处理超时后的重复发送。本次只演示了特定先后顺序，不能据此声称系统吞吐量翻倍。

[Follow a post-commit failure across four clocks](handoff.html) · [Handoff guide](HANDOFF.md)

## Upgrade

[Inspect a delayed confirmation and four process exits](leases.html#upgrade) · [Raw migration evidence](guard.json) · [Guard](lease_guard.py)

An existing sender has already read an event when another process reserves it. A delayed successful reply reaches the old sender. Its original DELETE matches the event even though a new lease is in effect. Without protection, the event disappears, the current holder cannot complete and one orphan lease remains. This is a bookkeeping failure. The example supplies successful response codes and does not prove a lost delivery.

The optional database trigger rejects that DELETE with a SQLite integrity error. It matches device, session and sequence. A current worker first verifies the reservation, removes it and deletes the event in one transaction. A rollback restores both rows. The trigger never blocks deletion of unclaimed events. It cannot prevent duplicate requests or make running old consumers safe.

### Reproduction

Run in the project root. Python 3.9+ and SQLite 3.24+ suffice.

```sh
python3 -B guard_demo.py --check
python3 -B -m unittest -v test_lease_guard test_guard_demo
```

The demo uses disposable databases. Each row below comes from a different child process. Before commit, a SQLite authorizer terminates the child as it prepares COMMIT. After commit, the child exits immediately after the migration returns. The parent reopens the database, checks its integrity, examines the trigger, verifies event 1 and the next ID, then repeats the requested operation twice.

| Requested operation | Exit point | Guard on restart | First retry |
| --- | --- | --- | --- |
| Install | Before commit | Off | Installs |
| Install | After commit | On | No change |
| Remove | Before commit | On | Removes |
| Remove | After commit | Off | No change |

The trial uses real processes and synthetic messages with virtual seconds. It does not interrupt the storage device mid-write, simulate a power cut or validate a fleet deployment.

### Rollout and recovery

1. Stop legacy consumers. Keep a verified backup. Use a dedicated idle connection after LeasedOutbox has initialized its three tables. Check the target path and schema before using a real database.
2. Call `set_guard(db, True, dry_run=True)` from lease_guard. The preview takes a writer lock but commits no change. It reports the proposed state, whether a change is needed, pending events and leases across the entire database. An incompatible schema, an orphan lease or a conflicting trigger stops the operation. Investigate before proceeding.
3. Apply with `set_guard(db, True)`. The transaction rechecks the live state. A lock conflict is a reason to retry later. Treat a "leased event" integrity error from an old worker as a signal to stop that worker.
4. To remove protection, stop assigning new work. Finish existing claims. Reclaim expired work with the same event identity. Stop the remaining workers and preview removal with `set_guard(db, False, dry_run=True)`. Apply with `set_guard(db, False)` only after all streams have zero leases. Removal drops only this trigger. It preserves the side table and sequence counters. No automatic repair deletes an unresolved row.

This AI-assisted study models an accidental old acknowledgement. It assumes cooperative writers, the expected SQLite schema and the existing completion protocol. Anyone with unrestricted database write access could bypass the trigger. The concurrency tests also cover sqlite3.Row, so named-column reads no longer cause a valid confirmation to fail.

### 中文上手 · 升级失败怎么处理

打开演示页第 04 部分。旧程序先看到了第 1 条消息，随后新程序把它领走。这时旧程序收到迟到的确认，仍会尝试删除第 1 条。左侧显示待发消息已被删除，领取记录却还在。右侧显示开启保护后，旧程序删不掉这条消息，新程序能正常完成。

点开四个退出时刻。数据库提交前退出，重启后仍是原状态，重试会完成变更。提交后退出，重启后已经是目标状态，重试不会再改一遍。四种情况都保留了第 1 条，下一条仍从第 2 条开始。

这层保护只管已经被领取的消息。升级仍需先停旧程序。要撤销保护，先处理所有未结的领取记录，包括已经超时的记录。演示用的时间和回执由程序设定，数据库和退出的进程是真实的。
