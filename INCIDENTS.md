# How many incidents did the shift handle?

[Compare adjacent shifts](BRIEF.md) · [Open the shift journal](incidents.html) · [Replay evidence](incident_results.json) · [Progress monitor](PROGRESS.md)

A poll reports the current state. Counting each failed poll as a new incident overstates the workload. This local SQLite journal groups consecutive alerts for the same recording. It preserves the recovery and assigns a new episode number if the alert returns.

## Reproduce

Use Python 3.9+ on Linux or macOS with SQLite and loopback TCP. Run from this directory.

```sh
python3 -B -m unittest -v test_incident_store test_incidents
python3 -B incident_demo.py --check
```

The demo reruns the local HTTP experiment and feeds its seven five-second-threshold snapshots into a temporary journal. It compares JSON and HTML byte for byte. Run without `--check` to regenerate both. Open incidents.html offline and expand Evidence.

| Time | Receipt evidence | Durable transition |
| --- | --- | --- |
| +0 s | Event 1 committed, reply lost | None |
| +9 s | First observed stall | OPEN 1. The child exits with code 71 after commit and before printing. A fresh process replays the observation without another row. |
| +10 s | Retry succeeded without a new event | Same episode, still alerting |
| +13 s | Event 3 arrived, event 2 missing | RECOVER 1 to ACTIVE |
| +19 s | No progress for six seconds | Two processes submit the observation. Only one writes OPEN 2. |
| +20 s | Event 2 arrived | RECOVER 2 to COMPLETE |
| +60 s | Still complete | None |

Three alerting checkpoints produce two observed episodes. The observed spans of four and one seconds depend on the polling times. Actual onset could be earlier. A delayed replay of the first stall after the last checkpoint is rejected and cannot reopen it.

## Try a repeated alert

```sh
python3 -B - <<'PY'
import json, subprocess, sys
from contextlib import closing
from tempfile import TemporaryDirectory
from pathlib import Path
from receiver import Inbox
with TemporaryDirectory() as tmp:
    inbox, roster, journal = [Path(tmp)/n for n in ("receiver.db","local.json","incidents.db")]
    with closing(Inbox(inbox)):
        pass
    roster.write_text('[{"ref":"A01","device":"unit","session":"run","due":5}]')
    cli = [sys.executable, "-B", "incidents.py"]
    for tick, expected in [(5, 1), (5, 0), (6, 0)]:
        result = subprocess.run(cli+["check", inbox, roster, journal, "--timeout", "5",
                                     "--at", str(tick)], capture_output=True)
        assert result.returncode == 1
        assert len(json.loads(result.stdout)["changes"]) == expected
    subprocess.run(cli+["history", journal], check=True)
PY
```

## Operational contract

- Run `python3 -B incidents.py check receiver.db arrival_roster.json incidents.db --timeout 5` once per observation with a matching local [roster](ARRIVAL.md). Use a dedicated private journal outside the repository per receiver, roster and timeout. Never reuse the same journal with another receiver. The roster and timeout are checked automatically. Receiver identity is the operator's responsibility.
- Exit 1 means some alert is active, even if changes is empty. Exit 0 means no active alert. Exit 2 means the check failed. A failed observation cannot record a recovery. Use whole receiver Unix seconds. The optional test clock does not reconstruct historical snapshots.
- Read `python3 -B incidents.py history incidents.db` after a restart. It returns transitions plus observed episode spans. Open episodes have no recovery time. The last transition status is historical. Query the receiver for current coverage.
- SILENT, STALLED and CONFLICT open an incident. A change between alert reasons records CHANGE within that episode. ACTIVE or COMPLETE can clear the alert. A successful retry alone cannot advance the first receipt time. An unchanged alert yields no additional transition.
- A single immediate write transaction advances the observation time and records all transitions. Identical replay of the latest report is harmless. Older observations and conflicting reports in the same second fail. Recheck on a later second. A crash after commit may lose the command output. Read history to recover the record.

## Scope and privacy

AI-assisted engineering demo with synthetic motion, a simulated clock, real local HTTP, independent processes and SQLite. No hardware, patient data, external notifications or background service. The receiver is read-only during checks. Its snapshot and the journal commit are separate operations. The journal assumes a trusted local filesystem and a retained receiver history. It stores aliases, times, statuses and comparison digests. Treat it as private. Deduplication covers local rows only. Gaps between observations can hide short incidents.

## 中文上手

打开 incidents.html。第 9 秒和第 10 秒都显示停滞，属于同一次故障。第 13 秒恢复时还缺一条。第 19 秒停滞再次出现，算第二次。第 20 秒才收齐。展开“重启与并发证据”，可以看到重启没有重复建单，两个进程同时写也只新增一笔。页面展示模拟回放，命令每运行一次检查一次，不会向外发消息。
