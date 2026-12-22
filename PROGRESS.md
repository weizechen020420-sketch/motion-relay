# Did a successful retry move the upload forward?

[Compare three timeouts](progress.html) · [Recorded evidence](progress_results.json) · [First upload](ARRIVAL.md) · [Missing ranges](FLEET.md)

A wearable gateway retries event 1 after losing its receipt. The receiver recognizes the event and responds with HTTP 200. No new event has reached storage for ten seconds. A monitor based on the last successful request would restart its timer here and hide the stall.

## Run the experiment

Use Python 3.9+ on Linux or macOS with SQLite and local TCP enabled. Run from this directory.

```sh
python3 -B -m unittest -v test_progress_audit test_progress
python3 -B progress_demo.py --check
```

The replay creates disposable sender and receiver databases, delivers an end marker declaring three events and uses a loopback HTTP server. It closes the connection after the first event commits. A second worker reserves event 2 without sending it, so event 3 arrives first. The replay compares the rebuilt JSON and HTML with the archived bytes. Omit `--check` only to regenerate those files.

| Elapsed | Observation | Stored | State with a 10 s threshold |
| --- | --- | --- | --- |
| 0 s | Event 1 commits, reply lost | 1/3 | ACTIVE |
| 9 s | No new key | 1/3 | ACTIVE |
| 10 s | Retry gets HTTP 200 | 1/3 | STALLED |
| 13 s | Event 3 arrives | 2/3 | ACTIVE with a gap |
| 19 s | Reservation still held | 2/3 | ACTIVE with a gap |
| 20 s | Reservation expires, event 2 arrives | 3/3 | COMPLETE |
| 60 s | No further traffic | 3/3 | COMPLETE |

Open progress.html offline and switch thresholds. On these **seven observations** the 5, 10 and 15 second settings flag 3, 1 and 0 checkpoints respectively. A single pause can span multiple checks. These counts do not measure incident frequency or establish an optimal threshold.

## Try the monitor

Run `python3 -B progress.py receiver.db arrival_roster.json --timeout 10` on a trusted lab inbox using a matching [roster](arrival_roster.json). Use distinct session keys and receiver Unix seconds. Choose a timeout longer than normal pauses for that workload. The command prints a single JSON report, including aliases, counts and times. Keep rosters and reports private.

Reproduce the misleading success with a disposable inbox, including the expected exit code 1.

```sh
python3 -B - <<'PY'
import json, subprocess, sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from receiver import Inbox
from relay import Message
with TemporaryDirectory() as tmp:
    db, config = Path(tmp)/"inbox.db", Path(tmp)/"roster.json"
    config.write_text('[{"ref":"T01","device":"unit","session":"run","due":50}]')
    with closing(Inbox(db)) as inbox:
        event = Message("unit", "run", 1, 45, "walk")
        assert inbox.accept(event, 50) == 201
        assert inbox.accept(event, 60) == 200
    result = subprocess.run([sys.executable, "-B", "progress.py", str(db), str(config),
                             "--at", "60", "--timeout", "10"], capture_output=True)
    assert result.returncode == 1
    row, = json.loads(result.stdout)["sessions"]
    assert row["status"] == "STALLED" and row["idle"] == 10
    print(row)
PY
```

The reader uses one read-only SQLite snapshot. The latest first receipt across all keys advances even when a lower missing sequence arrives. Duplicate keys retain their original time. Before the first event, the roster deadline separates WAITING and SILENT. Afterward a session becomes STALLED when idle time reaches the threshold. Only a matching final count with every required sequence present qualifies as COMPLETE. Extras beyond a marker take priority as CONFLICT. Without a marker, missing counts cover only known holes up to the largest received key.

Exit 1 means SILENT, STALLED or CONFLICT. Exit 0 means none of these conditions fired. An active stream may still have missing events. Exit 2 means no reliable decision. The optional `--at` sets a test clock for matching stored data. Future receipts invalidate the check. It cannot recreate an earlier database state.

Use the [incident journal](INCIDENTS.md) to count distinct episodes across checks and preserve recoveries.

## Limits

AI-assisted lab with synthetic motion and time, actual local HTTP and SQLite. It needs retained event history, trusted timestamps and an accurate roster. It scans each scheduled session's stored keys. This monitors receiver progress. A delayed first copy of an old event can advance the timer. A stalled upload alone cannot diagnose a broken link, device failure or lack of motion. No physical devices, patient data, background polling or external notifications are involved.

## 中文上手

打开 progress.html，先选择 10 秒，看第 10 秒那一行。旧记录重发成功，数据库仍只有一条，告警继续。第 13 秒来了第 3 条，告警解除，但还缺第 2 条。第 20 秒才收齐。再换成 5 秒和 15 秒，比较检查结果。示例时间由程序指定，命令每次只查一次。
