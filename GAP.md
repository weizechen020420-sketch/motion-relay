# When later events arrive first

[Open the replay](gap.html) · [Inspect the evidence](gap_results.json) · [Ordering policy](ORDERED.md)

A missing first event can leave the motion timeline empty despite successful uploads. The on-call engineer needs to distinguish a gap from an idle receiver and a consumer that has work ready. This AI-assisted experiment uses synthetic labels and clock values, the project's HTTP handler over local socket pairs and real SQLite transactions.

## Reproduce

Run in the project root with Python 3.9+, SQLite 3.24+ and IANA time zone data on Linux or macOS. No account, remote service or wearable is required.

```sh
python3 -B -m unittest -v test_gap_watch test_gap_report
python3 -B gap_demo.py --check
```

The second command recreates a temporary inbox and compares the HTML and JSON with the saved bytes. Omit `--check` only to regenerate the reports. Open gap.html locally and expand the +4 and +5 second checkpoints.

| Elapsed seconds | Receipt or action | State | Oldest wait |
| --- | --- | --- | --- |
| 0 | #3 arrives before #1 | WAIT | 0 s |
| 4 | #2 arrives | WAIT | 4 s |
| 5 | Duplicate #3, HTTP 200 | ALERT | 5 s |
| 60 | Consumer attempts to advance | ALERT | 60 s |
| 61 | #1 arrives | READY | — |
| 62 | Consumer has committed #1, #2 and #3 | IDLE | — |

Two tempting shortcuts fail. Starting a fresh timer at #2 would report only one second at the threshold. Subtracting New York wall times would give a negative interval when the clock falls back on November 1, 2026. The receiver uses Unix seconds. Four local clock readings describe the same instant.

## Inspect a database

For a reproducible command-line example use a disposable database in a temporary directory.

```sh
python3 -B - <<'PY'
from tempfile import TemporaryDirectory
from contextlib import closing
from pathlib import Path
from receiver import Inbox
from relay import Message
from gap_report import report
with TemporaryDirectory() as temp:
    path = Path(temp)/"example.db"
    with closing(Inbox(path)) as inbox:
        inbox.accept(Message("unit", "run", 3, 1793512790, "walk"), 1793512795)
    print(report(path, "unit", "run", 1793512800)["state"])
PY
```

For an existing lab database with the same clock use `python3 -B gap_report.py inbox.db unit run --now 1793512800 --threshold 5`. Supply the actual receiver observation time in whole Unix seconds. The CLI opens the file read-only. Exit 1 means investigate, 2 means no decision, and 0 means read the status. The JSON omits the file path, stream identifiers and motion labels. Treat times and sequence numbers as operational data.

- **WAIT**. Recheck the oldest waiting receipt at the threshold.
- **ALERT**. Reconcile the missing number with the sender. Never synthesize a record or skip it. Repeat observations may return the same alert.
- **READY**. The next number is available. Run the ordered consumer and check again for a later gap.
- **IDLE**. No later receipt is waiting. A wrong stream name or an absent last event can also look idle. Use a [trusted final marker](SESSION.md) or [sender reconciliation](RECONCILE.md) to check completeness.

This reads one snapshot of a trusted append-only stream. The query scans pending rows for that device and session, irrespective of the numerical size of the gap. An existing read transaction may hold an older snapshot. The timer measures the oldest blocked receipt, not how long a particular missing number has been absent. Five seconds is a configurable example, independent of the classifier deadline. No notification is sent and no medical or emergency use is validated.

## 中文上手

打开 gap.html，展开第 4 秒和第 5 秒。纽约时间回拨了，但真实间隔仍是 1 秒。第 3 条从一开始就在等，不会因为第 2 条刚到或第 3 条重发而重新计时。第 5 秒提示核对第 1 条，第 61 秒第 1 条补到，第 62 秒三条按序显示。

程序只读接收端，输出交接结果。它不会发消息、删除数据或越过缺号。如果丢的是最后一条，接收端缺乏后续记录作证，需要再核对发送端。AI 辅助开发，时间和动作均为模拟。
