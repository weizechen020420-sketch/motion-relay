# Which scheduled recording has never uploaded?

[Compare four checkpoints](arrival.html) · [Expected sessions](arrival_roster.json) · [Recorded evidence](arrival_results.json) · [Check completeness separately](FLEET.md)

A receipt-only query cannot list a recording with no rows. Start with the expected device and session pairs, then look for each pair's first motion event. A previous session and an end marker alone both leave the new recording without an event.

## Reproduce the failure and recovery

Use Python 3.9+ and SQLite on Linux or macOS. Run from the project directory. No network, API token or hardware is required.

```sh
python3 -B -m unittest -v test_arrival_audit test_arrival
python3 -B arrival_demo.py --check
```

The second command builds a temporary inbox and compares the regenerated JSON and standalone page byte for byte. Omit `--check` to rebuild them. Open arrival.html offline. Select the four UTC checkpoints for 20 December 2026.

| UTC | First-upload alerts | Explanation |
| --- | --- | --- |
| 08:59:59 | None | A01 arrived early. The others still have time. |
| 09:00:00 | A02, A03 | A02 has only an earlier recording. A03 sent a total but no events. A04 is due later. |
| 09:00:12 | A03 | A02 sent sequence 2 before sequence 1. Contact resumed 12 seconds late. |
| 09:01:00 | None | A03 arrived 45 seconds late and A04 exactly on time. A02's retry did not change its first receipt. |

**Two gaps remain.** A02 still lacks sequence 1. A03 declared two events but sent only one. The first-upload alert ends on any first motion event. The existing fleet audit handles these remaining gaps.

## Use as a local check

Run `python3 -B arrival.py receiver.db arrival_roster.json` with a trusted Motion Relay receiver and a matching roster. It prints JSON once. Exit 1 means at least one expected recording is due without an event. Exit 0 means no active first-upload alert, including cases still waiting or previously late. Exit 2 means the check failed. Never interpret an error as silence or success.

To reproduce exit 1 with the supplied synthetic schedule, run this from the same directory.

```sh
python3 -B - <<'PY'
from contextlib import closing
import json, subprocess, sys
from pathlib import Path
from tempfile import TemporaryDirectory
from receiver import Inbox
with TemporaryDirectory() as tmp:
    path = Path(tmp) / "inbox.db"
    with closing(Inbox(path)):
        pass
    result = subprocess.run([sys.executable, "-B", "arrival.py", str(path),
                             "arrival_roster.json", "--at", "1797757200"],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 1
    assert json.loads(result.stdout)["alerts"] == ["A01", "A02", "A03"]
    print("Three due, one waiting")
PY
```

Use a nonempty UTF-8 JSON array up to 1 MiB. Each entry needs a unique reference (one uppercase ASCII letter and two to five digits), a unique device/session pair and a due time in whole Unix seconds. Use fresh session identifiers for each recording. Device and session keys follow Motion Relay's lowercase identifier rules. Keep local rosters private. Output includes aliases and timing, without raw device keys, session names or motion labels.

After the first event, use the [progress monitor](PROGRESS.md) to check for a stall or a completed session.

## Interpretation and limits

The reader opens one SQLite snapshot in read-only mode. It compares the earliest stored receiver time with the deadline. At the deadline, an absent event triggers SILENT and a present event timestamped at the deadline is ON_TIME. An event first seen later yields LATE. A known-late arrival retains its delay. A missing event before its deadline yields WAITING. The optional `--at` clock is for a matching test database. It cannot reconstruct the past. A matched timestamp later than the check time invalidates the result.

AI-assisted implementation with synthetic motion, controlled receiver times and a real SQLite database. Assume trusted timestamps and retained history. The loopback lab supplies a simulated receiver clock. No hardware or real telemetry was used. The check cannot diagnose device failure, detect an outage after first contact or detect unregistered sessions. No background process, external notification or automatic retry is installed.

## 中文上手

打开 arrival.html，切换上方四个时间。A02 之前传过一次，这次完全没传。A03 只发了总数。到点两者都要查，A04 还没到时间。之后 A02 虽然先发来了第 2 条，但第 1 条仍然缺失。首条告警解决“有没有传过”，收齐与否另看 fleet.html。命令每运行一次检查一次，只输出本机结果。清单和时间都是模拟的。
