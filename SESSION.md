# Did the last event arrive?

[Open the offline comparison](session.html) · [Replay evidence](session_results.json) · [Missing events inside a stream](GAP.md)

An idle receiver cannot distinguish a two-event recording from a three-event recording that lost its last upload. A trusted end marker gives the receiver the final allocated sequence without giving it access to the sender database. The marker contains a device key, a session key and the final sequence. No labels are needed.

This comparison passes a marker through local JSON. [Run the HTTP follow-up](MARKER.md) to test marker loss and retry with separate processes.

## Reproduce

Run from the project root on Linux or macOS with Python 3.9+ and SQLite 3.24+. No service, sensor, API key or third-party package is required.

```sh
python3 -B -m unittest -v test_session_seal test_session_audit
python3 -B session_demo.py --check
```

The second command creates two disposable pairs of databases. It compares the saved JSON and HTML byte for byte. Omit `--check` only when intentionally rebuilding both files.

| Snapshot | Receiver alone | Stored / expected | Sender pending | New timeline rows |
| --- | --- | --- | --- | --- |
| A ends after two records | IDLE | 2 / 2 | 0 | 2 |
| B ends after three, last delayed | IDLE | 2 / 3 | 1 | 2 |
| B commits #3, reply lost | IDLE | 3 / 3 | 1 | 1 |
| B reopens and retries #3 | IDLE | 3 / 3 | 0 | 0 |

An incomplete result means the snapshot lacks a key. It cannot prove permanent loss. In the third row all keys are present, even though the sender has not yet received confirmation.

## Try the read-only audit

This example creates and seals a disposable sender, receives two of three events, then checks a separate database using a JSON marker. The expected CLI exit code is 1. The example treats that outcome as a successful reproduction of the fault.

```sh
python3 -B - <<'PY'
from contextlib import closing
import json, subprocess, sys
from pathlib import Path
from tempfile import TemporaryDirectory
from outbox import Outbox
from receiver import Inbox
from session_seal import seal

with TemporaryDirectory() as tmp:
    base = Path(tmp)
    inbox, marker = base/"in.db", base/"end.json"
    with closing(Outbox(base/"out.db")) as sender, closing(Inbox(inbox)) as receiver:
        for n in range(1, 4):
            sender.enqueue("walk", n)
        marker.write_text(json.dumps(seal(sender.db, "unit", "run")), encoding="utf-8")
        for msg in sender.pending(2):
            sender.ack(msg, receiver.accept(msg, 10))
    run = subprocess.run([sys.executable, "-B", "session_audit.py", str(inbox),
                          "unit", "run", str(marker)], capture_output=True, text=True)
    assert run.returncode == 1 and json.loads(run.stdout)["first_missing"] == 3
    print(run.stdout)
PY
```

- Exit 0 means COMPLETE. Every expected key is present and none exceeds the final number.
- Exit 1 means INCOMPLETE or CONFLICT. Check the first missing key, gaps within the received range and trailing omissions separately. Any key beyond the stated end takes precedence as a conflict. Verify the marker before replaying anything.
- Exit 2 means no decision, including a missing file, malformed JSON or a marker for another stream.

## Guarantees and limits

Call `seal` once capture ends, on a dedicated idle sender connection. It takes a SQLite writer lock before reading the counter. A racing allocation either commits first and is included, or cannot advance the sealed stream. Sealing is permanent for that session. Start a different session to record new events. Already allocated messages remain retryable. Repeated calls can re-export the same marker after restart. The guards assume the standard trusted schema and exclude manual database modifications. Use disposable databases for the experiment.

The audit scans only stored sequence numbers in order, in one read snapshot and constant application memory. It needs complete receipt history, contiguous allocation from 1, unique session keys and an independently trusted marker. A missing marker leaves the tail unknown. Markers are not authenticated or delivered automatically in this lab. Keep real identifiers private. The CLI output omits identifiers and labels. The check does not verify payload correctness, display state or successful acknowledgement. Use [reconciliation](RECONCILE.md) when both databases are available.

AI-assisted implementation and testing. Activities, timing and marker handoff are simulated. SQLite commits, local HTTP socket pairs, a dropped response and a process exit in the seal tests are real. No clinical validation or public network test.

## 中文上手

打开 session.html。A 和 B 都收到了两条动作，A 的结束编号是 2，B 的结束编号是 3，所以只有 B 还差一条。点第 2 步，接收端已经有第 3 条，但发送端还在等确认。点第 3 步，重启后重发同一编号，接收端没有重复显示。

封存表示本次记录已经结束，之后只能补发已有记录。新动作要开新会话。结束编号需要通过可信渠道单独传给接收端，演示用本机 JSON 模拟这一步。如果这份记录也没到，就不能断言收齐。请只用临时数据库运行示例。
