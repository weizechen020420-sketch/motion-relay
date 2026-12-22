# Which recordings still need attention?

[Compare two shifts offline](fleet.html) · [Recorded snapshots](fleet_results.json) · [How final numbers travel](MARKER.md)

A device reports two events. The receiver holds two events. Can the next shift close the incident? Check S01. It contains **1 and 3**, so **2 is missing** and **3 exceeds the declared end**. The receiver leaves both rows intact and flags the conflict.

## Reproduce

Use Python 3.9+ with SQLite and the system IANA time zone database. No network or external service is needed. Run in the project directory.

```sh
python3 -B -m unittest -v test_fleet_audit test_fleet
python3 -B fleet_demo.py --check
```

Open fleet.html and switch between 05:30 UTC and 06:30 UTC. On 1 November 2026 both correspond to 01:30 in New York. The offset changes from −04:00 to −05:00. The incident is one hour older. London and Hong Kong clocks advance by an hour. Run the demo without the flag to regenerate HTML and JSON.

| Trial | First observation | Second observation | Follow-up |
| --- | --- | --- | --- |
| S01 | 2 rows, final 2, missing 2, one extra | Conflict persists | Check sender and receiver keys before any replay |
| S02 | Missing 2–3 and 6 | All 6 received | No receipt gap |
| S03 | 1 and 2 received, no declared end | End 2 received | Now complete |
| S04 | End 4 received, no events | Still missing 1–4 | Check pending uploads |
| S05 | 1 and 2 received out of order | Still complete | No receipt gap |

The demo deliberately keeps the same five keys in both snapshots. The refs are assigned in sorted device and session order before prioritizing incidents. They can change when the set of keys changes. Do not join separate reports by these aliases.

## Try a failure on a disposable inbox

```sh
python3 -B - <<'PY'
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess, sys
from fleet_demo import add
from receiver import Inbox
with TemporaryDirectory() as tmp:
    path = Path(tmp) / "receiver.db"
    with closing(Inbox(path)) as inbox:
        add(inbox, "lab", [1, 3], 2)
    result = subprocess.run([sys.executable, "-B", "fleet.py", str(path)])
    assert result.returncode == 1
PY
```

For an existing trusted lab receiver, run `python3 -B fleet.py receiver.db`. Use `--html` for a standalone page or `--limit 3` to show the first three missing ranges per session. Exit 0 requires a nonempty set of entirely complete sessions. Exit 1 indicates attention needed or no evidence. Exit 2 indicates an invalid request or failed scan. A report with exit 1 is usable. JSON consumers must preserve 64-bit sequence numbers, which can exceed JavaScript's safe integer range.

Default output omits keys and motion labels. Local operators can use `--local-keys` to see device and session IDs. Keep those reports private. Even an alias-only report can reveal counts and patterns.

[Check first-upload deadlines](ARRIVAL.md) with a separate roster to catch scheduled recordings missing from this report.

## Boundaries

AI-assisted demonstration with synthetic motion, injected gaps, a simulated clock change and real SQLite transactions. The tool opens one trusted receiver read-only and reads markers and event keys inside one transaction. A concurrent write can appear on the next scan. The observation time labels the scan, not a historical query. It scans stored rows and keeps bounded inclusive ranges per session. Truncating ranges never truncates counts.

A session without a final marker is UNKNOWN even when observed numbers are consecutive. Only gaps up to the largest seen number are measurable. A marker alone is visible. A completely silent device with neither events nor a marker needs an external inventory. Completion only checks sequence coverage. No automatic retry, deletion, clinical inference or payload check occurs.

## 中文上手

打开 fleet.html，切换两个时间点。先看 S01，两条记录里有一条编号越界，所以总数相同也不能销单。再看 S02 补齐了第 2、3、6 条，S03 只补了结束编号。S04 只收到总数，没有任何动作。清单只读，重新核对原始设备和会话后再决定是否补传。两次纽约时间都是凌晨一点半，交接时看 UTC 或时区偏移。
