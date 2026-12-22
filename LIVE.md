# When the queue stays at one but the owner changes

[Open the four trials](live.html) · [Inspect the recorded reads](live_results.json) · [Frozen export comparison](RECONCILE.md)

## 中文上手

打开 live.html，先看前两张卡片。核对过程中，另一个进程领走了唯一的任务。待发数仍为 1，因为领取后还得等接收方确认，任务才会出队。只比较数量会沿用过时的发送建议。新工具检查两端有没有新提交，发现变化就丢弃本次结果，重读后建议等待。

展开卡片可查看每轮读数。最后一组中，每次读取都有新消息入队。程序三次都没读到稳定结果，于是暂停交接，不展示旧建议。处理人应协调两端导出同一时间范围的数据，再核对。程序本身不发送或删除消息。

在项目根目录运行 `python3 -B verify.py` 可复现实验。使用合成数据、固定时间和本地 SQLite，AI 辅助开发与测试。没有接入生产服务或真实设备。

## Reproduce the race

Use Python 3.9+, SQLite 3.24+ and IANA time zone data. From the project root run the commands below.

```sh
python3 -B live_demo.py --check
python3 -B -m unittest -v test_live_review test_live_cli
```

The demo fixes the lease clock, creates disposable databases and places a deterministic barrier between the sender read and reconciliation. A separate process commits through LeasedOutbox before the reader continues. The barrier controls ordering. SQLite performs the actual writes. Without --check the demo rebuilds the JSON and self-contained HTML. No server or network traffic is involved.

| Trial | What changed between reads | Observed output |
| --- | --- | --- |
| Quiet | Nothing | SEND after one read |
| Frozen reader used on a changing queue | A worker reserved the message | Stale SEND despite one active owner |
| Guarded | The same reservation | First read discarded, WAIT on read two |
| Busy | One more message on every pass | No recommendation after three reads |

The stale advice is a failure of using a frozen-export reader on live inputs. No duplicate delivery was attempted. The guarded reader never acquires ownership. Only the sender's transactional claim can do that.

## Inspect a local pair

```sh
python3 -B live_review.py sender.db receiver.db --at 1793512798 --attempts 3 --json
```

Supply existing compatible files for the same streams and retention window. Replace the example epoch with a UTC Unix second from the sender's clock. Lease expiry is evaluated at this fixed instant throughout retries. It does not rewind the database. Omit --json for a bilingual note.

- Exit 0 returns the number of attempts and a report. Check report.decision first. INVESTIGATE overrides any nested queue action.
- Exit 2 indicates invalid input, unavailable data or a failed check. Correct the cause before retrying.
- Exit 3 means every pass encountered a change. Standard output stays empty. Pause and obtain coordinated backups. The demo calls this state HOLD.

## How the check works

Two read-only observer connections bracket the entire review. Each compares its own [SQLite data_version](https://www.sqlite.org/pragma.html#pragma_data_version) before and after the reads. The program never compares version numbers across connections. It checks file identity too. If either side changes, even a previously valid result is discarded. If the frozen reader rejects a count mismatch, a detected concurrent change permits a retry. Stable invalid inputs fail immediately. Choose one to five total attempts, including the initial read.

An independent test changes a receiver session under write-ahead logging while keeping both totals at three. The rerun finds a missing key and an unexpected key. Other tests cover rollback, restored contents after two commits, invalid data, file replacement and output redaction.

## Limits

AI-assisted implementation and tests. Synthetic events only. This optimistic check assumes trusted, local SQLite files with stable paths and ordinary SQLite writers. It cannot guarantee a distributed snapshot, detect every transient path swap, reconcile mismatched export windows or prevent a commit after validation. Unrelated commits can force retries. The attempt limit does not bound query time. Read-only SQLite connections may still use WAL sidecar files. Never replace a live database during normal operation. Recheck ownership and time before acting.
