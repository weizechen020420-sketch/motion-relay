# Can a busy wrist tracker delay another device?

[Replay a shared receiver](fair.html) with two slots per round. A has 12 buffered events. B and C have two each. The worker commits the first round, then exits without returning its result. A fresh process resumes from SQLite.

| Policy | First C event visible | A completes | All complete |
|---|---:|---:|---:|
| Scan from A every round | Round 8 | Round 6 | Round 8 |
| Persist the last served stream | Round 2 | Round 8 | Round 8 |

The fixed scan uses both slots on A for six consecutive rounds. It then drains B before C. The rotating worker starts with A1 and B1, saves B as the last served stream and resumes at C1 after the restart. A finishes two rounds later. Neither policy increases the slot budget.

## Reproduce the failure and recovery

Use Python 3.9+, SQLite 3.24+, Node 20+ and a writable temporary directory. No account, running server or raw recordings are required.

```sh
python3 -B -m unittest -v test_fair_consumer test_fair_demo
python3 -B fair_demo.py --check
```

The check runs 12 local schedules with real process exits, then compares the generated page byte for byte. Run without --check to rebuild. Choose 24 for the backlog. In fixed order, C waits until round 14. Turn on the gap. B2 is present but B1 arrives only in round 3. Rotation now spends the first two rounds on A and C. B1 is shown in round 3 and B2 in round 4. Neither stream jumps a missing number.

The tests also terminate a worker **after** updating the cursor but **before** committing. Recovery must show only A1 and B1, with B as the previous cursor. The next batch must be C1 and A2. A second test races two independent SQLite connections. Disjoint batches must form the same serial prefix regardless of which writer acquires the lock.

## Use with a trusted receiver

```python
from fair_consumer import drain_fair

# db is an idle connection to a Motion Relay receiver created by receiver.Inbox.
keys = drain_fair(db, [("a", "demo"), ("b", "demo"), ("c", "demo")], batch=2)
```

Use an explicit roster of 1–128 unique device/session tuples. Choose a batch limit of 1–1,000 events per call. The batch limit is shared. A writer acquires BEGIN IMMEDIATE, rotates the sorted roster after the previous key, appends one contiguous event per ready stream and commits the cursor with the new rows. A stream with a missing next event sits out the rest of this transaction. A roster change resumes at the first remaining key greater than the saved key, wrapping when necessary. The original [single-stream consumer](ORDERED.md) shares the same ordered table but does not update the rotation cursor.

A fixed roster of N continuously ready streams gets a turn within N selections when every writer follows this policy. One cursor is shared across the database. Independently filtered rosters and other writers can invalidate this bound. Use one connection per worker. SQLite serializes writers and lock timeouts may need a later retry. Read durable rows after a crash. The returned list is neither a durable cross-device ordering log nor an acknowledgement of external work.

## 中文上手

打开演示点“中文”。先看第 2 轮，固定顺序只处理了 A，轮流处理已经让三台设备都有动作可见。点“看全部”，观察 A 完成得更晚，但总轮数没变。再勾选推迟 B1，确认 B2 不会抢先显示。测试通过只表示本地数据库里的事件和轮转位置能一起恢复。

AI-assisted implementation. Synthetic device events, simulated polling rounds and local SQLite. The fixed scan can use multiple transactions per round while rotation uses one. The comparison measures visibility by polling round only. It does not establish latency, throughput, hardware behavior or clinical performance.
