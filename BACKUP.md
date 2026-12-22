# Can the sender move while messages are still queued?

[Try the four checkpoints](backup.html) · [Snapshot tool](backup.py) · [Process rehearsal](backup_demo.py) · [Restart experiment](RESTART.md)

A gateway needs replacement. The receiver has already committed event 1, but the sender has no acknowledgment. The replacement must preserve pending work, the next sequence number and any outstanding reservations.

## Reproduce offline

From the repository root, use Python 3.9+ with SQLite WAL support, a local filesystem with hard links and Node 20+ for the UI check. No service, API key or device is required.

~~~sh
python3 -B backup_demo.py --check
python3 -B -m unittest -v test_backup test_backup_demo
~~~

The first command creates temporary databases, performs the copies, runs a new sender process and compares the regenerated page byte for byte. Omit the flag to regenerate backup.html. The page itself replays the measurements offline.

| Checkpoint | Source pending | Copy pending | Next ID in copy | Reservations in copy | SQLite integrity | Content comparison |
|---|---:|---:|---:|---:|---|---|
| Main file alone | 2 | 0 | 1 | 0 | OK | Different |
| Live SQLite backup | 2 | 2 | 3 | 1 | OK | Equal |
| Event 3 arrives after backup | 3 | 2 | 3 | 1 | OK | Different |
| Fresh snapshot with writers stopped | 3 | 3 | 4 | 1 | OK | Equal |

The empty schema is checkpointed first. Automatic checkpoints are then disabled for the test writer. Two events and a reservation are committed to SQLite's write-ahead log (WAL). Deliberately omitting this log yields a readable but outdated file in this controlled case. Other timing can produce other outcomes. Do not copy the live main file by itself.

The verified backup pins a read transaction, includes committed changes and uses SQLite's backup API. It checks the queue and standalone copy before publishing the new file with a hard link. The standalone file uses DELETE journal mode. A subsequent write can make even this verified snapshot stale. Stop producers, senders and any other writers before making and comparing the final copy. Keep the original offline. The checker does not stop workers or transfer ownership.

The replacement sends events 2 and 3 first. At second 14 it still cannot take event 1. At second 15 it reclaims the expired reservation and gets 200 for the duplicate. The receiver keeps the original arrival at second 10. Three distinct rows remain, the queue is empty and the next ID is 4.

## Exercise the CLI with disposable data

Run the following in a checkout. It changes only temporary files.

~~~sh
python3 -B - <<'PY'
from contextlib import closing
from pathlib import Path
import subprocess, sys, tempfile
from outbox import Outbox

with tempfile.TemporaryDirectory() as folder:
    src, dst = [Path(folder) / name for name in ("sender.db", "copy.db")]
    def expect(command, status):
        result = subprocess.run([sys.executable, "-B", "backup.py", command, src, dst])
        assert result.returncode == status
    with closing(Outbox(src)) as queue:
        queue.enqueue("walk", 1)
        expect("snapshot", 0)
        expect("compare", 0)
        queue.enqueue("review", 2)
        expect("compare", 1)
        expect("snapshot", 2)  # existing target must survive
        expect("compare", 1)
PY
~~~

The CLI returns 0 for a saved or equal snapshot, 1 for different valid databases and 2 for invalid input, destination collisions or operational failure. Choose a new destination in a private directory. Do not delete journal files. The snapshot includes all tables and should remain private.

## Scope

AI-assisted implementation and tests. The databases, distinct process and retry logic are real. Readings, clock, omitted reply and machine change are simulated. The receiver stays in place and is called directly without HTTP. This requires a shared clock convention for lease expiration. It exercises neither a power cut nor a cross-host deployment.

Use trusted, small Motion Relay databases. Comparison reads two transactions separately and checks schema SQL, application ID, user version and table contents with duplicate counts. It ignores implicit row IDs and physical layout. It holds table contents in memory and prolonged reads can delay checkpointing. SQLite can create WAL side files on read-only access. The destination directory must remain under exclusive control. File publication prevents overwriting an existing destination but does not guarantee durability across power loss. A match cannot prevent future writes, prove delivery, or make simultaneous active copies safe.

## 中文上手

打开 [四步演示](backup.html)，点“中文”。第一步看主文件为什么能打开却少了两条。第二步看在线备份怎样读到已经提交的日志。第三步让原机多收一条消息，旧副本就过期了。第四步先停写再重做备份，新进程接手后，丢过回执的第 1 条会重发，但接收端只保存一次。

面试时可以这样讲。数据库能打开，只说明文件结构没坏。换机器还要核对待发消息、下一个编号和正在处理的任务。原机不停写，检查结果就可能马上失效。演示使用模拟数据，不能把真实设备数据库传到公开仓库。
