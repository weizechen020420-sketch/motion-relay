# Can a wrist tracker show walking before standing up?

[Compare both faults](ordered.html) · [Inspect measured events](ordered_results.json) · [Sender failures](WIRE.md)

A device records standing up at second 8 and walking at second 9. The uploader exits while holding the first record. A backup can send the second while the first is reserved. Sorting by first receipt would invert these two actions. Sorting all rows by sequence on every refresh also has a problem. At second 11 a user could already have seen the walk.

## Reproduce

Run with Python 3.9+, SQLite 3.24+ and permission to open a local IPv4 port and spawn child processes.

```sh
python3 -B -m unittest -v test_ordered_consumer test_ordered_replay
python3 -B ordered_demo.py --check
```

The check recreates disposable databases, runs ten sender processes across two scenarios and compares both JSON and standalone HTML byte for byte. Running without `--check` regenerates these two files. Inspect the diff before accepting new results.

| Fault | Initial outcome | Second 11 | Second 15 | Second 16 |
| --- | --- | --- | --- | --- |
| Refused connection | No record for #1 | Store #2, show nothing | Receive #1, show #1 then #2 | No additions |
| Reply lost | #1 committed and visible | Show #2 | Retry #1, HTTP 200, no additions | No additions |

The ordering cost for #2 in the first case is 15 − 11 = 4 simulated seconds after receipt. The total delay since capture is 15 − 9 = 6 seconds. In the second case there is no added wait. Receipt and visibility answer different questions. The demonstration polls at five instants, so it measures the combined effect of ordering and that polling schedule.

## Read the timeline

```python
from contextlib import closing
from receiver import Inbox
from ordered_consumer import drain

with closing(Inbox("receiver.db")) as inbox:
    added = drain(inbox.db, "unit", "run", batch=100)
    print("Newly committed", added)
    for row in inbox.db.execute(
        "SELECT seq, label, at, first_seen FROM ordered_events "
        "WHERE device=? AND session=? ORDER BY seq", ("unit", "run")
    ):
        print(row)
```

Use a disposable copy of a populated lab database. A new database has no events. Each device and session starts at sequence 1. Each call holds the SQLite writer lock from tail lookup through commit and adds at most 1–1000 rows according to the batch limit. The indexed query stops at the first gap. A later call resumes from the committed tail. Use separate idle connections for competing workers and retry lock errors according to the application's policy. Read the persistent table in sequence order. Return values from different workers may arrive out of order.

The tests cover all 24 permutations of four events, repeated receipts, reversed device times, independent streams, writer contention and transaction failures. One process exits after two inserts before commit. Another exits immediately after commit. The first batch can be retried in full. The second survives without being appended again.

## Boundaries

AI-assisted engineering demonstration. Actions and clock are synthetic. Local HTTP, SQLite and process exits are real. No sensor, patient record, clinical decision, external service or real network outage is involved. The local HTTP adapter exercises the inbox interface and uses its own test route and clock. This is a saved replay, not a live wearable feed.

Use a trusted append-only inbox and let the module create and own its derived table and triggers. No repair of edited history or old incompatible tables is attempted. The projection duplicates storage and shares the writer lock with ingestion. A permanent gap stops progress for that stream indefinitely. Empty output can indicate a gap or an idle stream. Do not silently skip a missing number or use this waiting policy for urgent alerts. Exactly-once external notifications are outside the experiment.

## 中文上手

打开 [离线演示](ordered.html)，先看“连接被拒”第 11 秒，第二条已经收到，但还没有显示。再看第 15 秒，第一条补到后，才一起显示“起身、走路”。切换到“回执丢失”，第一条其实早已保存，所以重发也不会多显示一次。

每个设备的每次记录单独编号。若某个编号永远丢失，这次记录的时间线会停在缺口前，其他设备仍能继续。这个策略用于核对历史动作，不适合紧急告警。实验由 AI 辅助开发，只使用模拟动作和时间。在项目根目录运行 `python3 -B verify.py` 可复验传输实验。
